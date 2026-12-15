"""Layout-aware financial PDF table parser for HKEX, UK RNS, Japan Tanshin, and Investor Day PDFs."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from functools import lru_cache
import hashlib
import importlib.util
from pathlib import Path
import re
import tempfile
from typing import Any

import requests

from ..blueprints import load_taxonomy_map
from ..io_utils import DiskCache, HttpClient, safe_float, utc_now_iso

_MONTHS = {"sept": 9, **{n.lower(): i for i in range(1, 13) for n in (calendar.month_name[i], calendar.month_abbr[i])}}
_MP = "|".join(sorted(_MONTHS, key=len, reverse=True))
_MDY_RE = re.compile(rf"\b({_MP})\.?\s+(\d{{1,2}}),?\s+(\d{{4}})\b", re.I)
_DMY_RE = re.compile(rf"\b(\d{{1,2}})\s+({_MP})\.?,?\s+(\d{{4}})\b", re.I)
_ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")

_CTOK = r"(?:usd|cny|rmb|hkd|gbp|eur|jpy|hk\$|us\$|\$|£|€|¥)"
_SCALE_PATS = (
    (re.compile(rf"(?:\bin\s+billions?\b|(?:^|[\s(]){_CTOK}\s*(?:in\s+)?b(?:illion)?s?\b|['’]000,000,000\b)", re.I), 1e9),
    (re.compile(rf"(?:\bin\s+millions?\b|(?:^|[\s(]){_CTOK}\s*(?:in\s+)?m(?:illion)?s?\b|['’]000,000\b)", re.I), 1e6),
    (re.compile(rf"(?:\bin\s+thousands?\b|{_CTOK}?\s*['’]000\b|\bin\s+000s?\b)", re.I), 1e3),
)
_CCY_PATS = (
    (re.compile(r"\b(?:rmb|cny|renminbi)\b", re.I), "CNY"), (re.compile(r"\bhkd\b|hk\$", re.I), "HKD"),
    (re.compile(r"\busd\b|us\$", re.I), "USD"), (re.compile(r"\b(?:gbp|sterling)\b|£", re.I), "GBP"),
    (re.compile(r"\beur(?:o|os)?\b|€", re.I), "EUR"), (re.compile(r"\b(?:jpy|yen)\b|¥", re.I), "JPY"),
    (re.compile(r"\bcad\b|c\$", re.I), "CAD"), (re.compile(r"(?<![A-Za-z])\$"), "USD"),
)
_ENDED_RULES = (
    (re.compile(r"\b(?:as\s+at|as\s+of|at)\b", re.I), "INSTANT", 0),
    (re.compile(r"\b(?:nine\s+months?|9\s*m)\s+ended\b", re.I), "9M", 9),
    (re.compile(r"\b(?:six\s+months?|6\s*m|half\s+year)\s+ended\b", re.I), "H1", 6),
    (re.compile(r"\b(?:three\s+months?|3\s*m|quarter)\s+ended\b", re.I), "Q", 3),
    (re.compile(r"\b(?:year|twelve\s+months?|12\s*m)\s+ended\b", re.I), "FY", 12),
)


@lru_cache(maxsize=1)
def _pdf_patterns() -> list[tuple[str, str, str, str, tuple[re.Pattern[str], ...]]]:
    return [(str(m), str(s.get("kind") or "additive_flow"), str(s.get("sign") or "raw"), str(s.get("unit_type") or "currency"), tuple(re.compile(p, re.I) for p in pats)) for m, s in (load_taxonomy_map().get("metrics") or {}).items() if isinstance(s, dict) and (pats := s.get("pdf_patterns"))]


def _shift_start(end_dt: date, months: int) -> date:
    y, m0 = divmod(end_dt.year * 12 + (end_dt.month - 1) - months, 12)
    m = m0 + 1
    eom = end_dt.day == calendar.monthrange(end_dt.year, end_dt.month)[1]
    return date(y, m, calendar.monthrange(y, m)[1] if eom else min(end_dt.day, calendar.monthrange(y, m)[1])) + timedelta(days=1)


def _extract_date(text: str) -> date | None:
    for rx, fn in ((_ISO_RE, lambda m: date(int(m[1]), int(m[2]), int(m[3]))), (_MDY_RE, lambda m: date(int(m[3]), _MONTHS[m[1].lower()], int(m[2]))), (_DMY_RE, lambda m: date(int(m[3]), _MONTHS[m[2].lower()], int(m[1])))):
        if m := rx.search(text):
            try: return fn(m)
            except ValueError: return None
    return None


_MD_NOYR_RE = re.compile(rf"\b(?:({_MP})\.?\s+(\d{{1,2}})|(\d{{1,2}})\s+({_MP})\.?)\b", re.I)
_BARE_YR_RE = re.compile(r"^(?:FY\s*['’\-/]?\s*)?(19\d{2}|20\d{2})$", re.I)


def _extract_period_template(text: str) -> tuple[str, int, int, int] | None:
    """Extract (period_type, months, end_month, end_day) from a banner like 'Six months ended 30 June'."""
    s = " ".join((text or "").replace("\n", " ").split()).strip()
    if not s: return None
    for rx, pt, months in _ENDED_RULES:
        if rx.search(s):
            if dt := _extract_date(s):
                return (pt, months, dt.month, dt.day)
            if m := _MD_NOYR_RE.search(s):
                mo = _MONTHS[(m[1] or m[4]).lower()]
                dy = int(m[2] or m[3])
                if 1 <= dy <= 31:
                    return (pt, months, mo, dy)
    return None


def parse_period_header(header: str, *, context_template: tuple[str, int, int, int] | None = None) -> tuple[str, str | None, str] | None:
    """Parse a financial column header into (period_type, period_start, period_end)."""
    s = " ".join((header or "").replace("\n", " ").split()).strip()
    if not s: return None
    y4 = lambda r: 2000 + int(r) if int(r) < 100 else int(r)
    if dt := _extract_date(s):
        for rx, pt, months in _ENDED_RULES:
            if rx.search(s):
                if pt == "INSTANT": return ("INSTANT", None, dt.isoformat())
                return (f"Q{(dt.month - 1) // 3 + 1}" if pt == "Q" else pt, _shift_start(dt, months).isoformat(), dt.isoformat())
    for rx in (r"\bQ([1-4])\s*['’\-/]?\s*(?:FY\s*)?(\d{2,4})\b", r"\b([1-4])Q\s*['’\-/]?\s*(?:FY\s*)?(\d{2,4})\b"):
        if m := re.search(rx, s, re.I):
            q, y = int(m[1]), y4(m[2])
            return (f"Q{q}", date(y, (q - 1) * 3 + 1, 1).isoformat(), date(y, q * 3, calendar.monthrange(y, q * 3)[1]).isoformat())
    for rx, pt, md in ((r"\b9M\s*['’\-/]?\s*(?:FY\s*)?(\d{2,4})\b", "9M", (9, 30)), (r"\b(?:H1|1H|6M)\s*['’\-/]?\s*(?:FY\s*)?(\d{2,4})\b", "H1", (6, 30)), (r"\bFY\s*['’\-/]?\s*(\d{2,4})\b", "FY", (12, 31))):
        if m := re.search(rx, s, re.I):
            y = y4(m[1])
            if pt == "FY" and context_template is not None:
                cpt, cm, emo, edy = context_template
                end_dt = date(y, emo, min(edy, calendar.monthrange(y, emo)[1]))
                if cpt == "INSTANT": return ("INSTANT", None, end_dt.isoformat())
                return (f"Q{(emo - 1) // 3 + 1}" if cpt == "Q" else cpt, _shift_start(end_dt, cm).isoformat(), end_dt.isoformat())
            return (pt, date(y, 1, 1).isoformat(), date(y, md[0], md[1]).isoformat())
    if dt: return ("FY", _shift_start(dt, 12).isoformat(), dt.isoformat())
    if m := _BARE_YR_RE.fullmatch(s):
        y = int(m[1])
        if context_template is not None:
            cpt, cm, emo, edy = context_template
            end_dt = date(y, emo, min(edy, calendar.monthrange(y, emo)[1]))
            if cpt == "INSTANT": return ("INSTANT", None, end_dt.isoformat())
            return (f"Q{(emo - 1) // 3 + 1}" if cpt == "Q" else cpt, _shift_start(end_dt, cm).isoformat(), end_dt.isoformat())
        return ("FY", date(y, 1, 1).isoformat(), date(y, 12, 31).isoformat())
    return None


def parse_accounting_number(cell: Any) -> float | None:
    """Parse accounting numbers including `(1,234.5)` -> `-1234.5`; reject percentages."""
    if cell is None: return None
    s = " ".join(str(cell).replace("\xa0", " ").split()).strip()
    if not s or "%" in s or s.lower() in {"-", "—", "–", "n/a", "nil"}: return None
    neg = s.startswith("(") and s.endswith(")")
    if neg: s = s[1:-1].strip()
    s = re.sub(r"^(?:US\$|HK\$|C\$|RMB|CNY|USD|HKD|GBP|EUR|JPY|\$|£|€|¥)\s*", "", s, flags=re.I)
    val = safe_float(s.replace(",", "").replace(" ", ""))
    return (-abs(val) if neg else val) if val is not None else None


def _match_metric(raw_label: str) -> tuple[str, str, str, str] | None:
    c = re.sub(r"^[•\-\*\u2022]+\s*", "", " ".join((raw_label or "").replace("\n", " ").split()).strip())
    c = re.sub(r"\s*\(note\s+\d+[a-z]?\)\s*$", "", c, flags=re.I).rstrip(":").strip()
    return next(((m, k, s, u) for m, k, s, u, pats in _pdf_patterns() if any(p.search(c) for p in pats)), None) if c else None


def _resolve_pdf(src_in: Path | str, cache: DiskCache | None, http: HttpClient | None) -> tuple[Path, str | None, tempfile.TemporaryDirectory[str] | None]:
    src = str(src_in)
    if not src.lower().startswith(("http://", "https://")): return Path(src_in), None, None
    digest = hashlib.sha256(src.encode()).hexdigest()[:16]
    if cache is not None:
        pdir = cache.cache_dir / "pdfs"; pdir.mkdir(parents=True, exist_ok=True)
        target, tmp_dir = pdir / f"{digest}.pdf", None
        if target.is_file() and target.stat().st_size > 0: return target, src, None
    else:
        tmp_dir = tempfile.TemporaryDirectory(); target = Path(tmp_dir.name) / f"{digest}.pdf"
    if http is not None and getattr(http, "_lim", None) is not None: http._lim.acquire()
    resp = requests.get(src, headers={"User-Agent": "CompanyDeepResearch/2.0 (PDF Parser)"}, timeout=30.0)
    resp.raise_for_status(); target.write_bytes(resp.content)
    return target, src, tmp_dir


def _extract_pdfplumber(local_path: Path, max_pages: int) -> tuple[int, list[dict[str, Any]]]:
    import pdfplumber

    out: list[dict[str, Any]] = []
    with pdfplumber.open(local_path) as pdf:
        pages = pdf.pages[:max_pages]
        for pno, page in enumerate(pages, start=1):
            ptext = page.extract_text() or ""
            found = page.find_tables() or page.find_tables({"vertical_strategy": "text", "horizontal_strategy": "lines"})
            for idx, tbl in enumerate(found, start=1):
                if len(rows := tbl.extract() or []) >= 2:
                    out.append({"page": pno, "table_id": f"p{pno}_t{idx}", "bbox": [round(float(x), 2) for x in tbl.bbox], "page_text": ptext, "rows": rows})
        return len(pages), out


def _extract_docling(local_path: Path, max_pages: int) -> tuple[int, list[dict[str, Any]]]:
    from docling.document_converter import DocumentConverter

    doc = DocumentConverter().convert(str(local_path)).document
    ftext = doc.export_to_markdown() if hasattr(doc, "export_to_markdown") else ""
    out, counts = [], {}
    for tbl in getattr(doc, "tables", ()) or ():
        plist = getattr(tbl, "prov", None) or []
        pno = int(getattr(plist[0], "page_no", 1)) if plist else 1
        if pno > max_pages: continue
        counts[pno] = counts.get(pno, 0) + 1
        bb = getattr(plist[0], "bbox", None) if plist else None
        bbox = [round(float(getattr(bb, k, 0.0)), 2) for k in ("l", "t", "r", "b")] if bb is not None else [0.0] * 4
        df = tbl.export_to_dataframe()
        out.append({"page": pno, "table_id": f"p{pno}_t{counts[pno]}", "bbox": bbox, "page_text": ftext[:2000], "rows": [list(df.columns)] + df.values.tolist()})
    return min(max_pages, max(counts, default=1)), out


def _parse_table(table: dict[str, Any], tk: str, source_id: str, source_url: str | None, default_ccy: str) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, Any]]:
    rows = table["rows"]
    if (ncols := max((len(r) for r in rows), default=0)) < 2: return [], {}, {}

    hrows, data_start, seen_per = [], 0, False
    for r_idx, row in enumerate(rows[:3]):
        cells = [" ".join(str(c or "").split()) for c in row]
        hnum = any(parse_accounting_number(c) is not None for c in cells[1:])
        hper = any(parse_period_header(c) is not None for c in cells[1:])
        halpha = any(re.search(r"[A-Za-z]", c) for c in cells[1:])
        if r_idx > 0 and (_match_metric(cells[0]) is not None or (hnum and (not hper or (seen_per and bool(cells[0]) and not halpha)))):
            break
        hrows.append(cells)
        seen_per = seen_per or hper
        data_start = r_idx + 1

    # Carry forward merged multi-row period banners across empty sibling cells (e.g., HKEX "Six months ended 30 June").
    expanded_hrows = [list(hr) for hr in hrows]
    for r_idx in range(max(0, len(expanded_hrows) - 1)):
        row = expanded_hrows[r_idx]
        active_banner = ""
        for c in range(1, ncols):
            cell = row[c] if c < len(row) else ""
            if cell:
                active_banner = cell if _extract_period_template(cell) is not None else ""
            elif active_banner:
                while len(row) <= c: row.append("")
                row[c] = active_banner
    headers = [" ".join(hr[c] for hr in expanded_hrows if c < len(hr) and hr[c]).strip() for c in range(ncols)]
    hdr_blob, ptext = " ".join(headers), table.get("page_text") or ""
    page_tmpl = _extract_period_template(hdr_blob) or _extract_period_template(ptext[:1200])
    col_periods: dict[int, tuple[str, str | None, str, str]] = {}
    last_tmpl = page_tmpl
    for c in range(1, ncols):
        tmpl = _extract_period_template(headers[c])
        if tmpl is not None:
            last_tmpl = tmpl
        if (p := parse_period_header(headers[c], context_template=last_tmpl)) is not None:
            col_periods[c] = (*p, headers[c])
    scale_of = lambda t: next((mult for rx, mult in _SCALE_PATS if rx.search(t)), 1.0)
    ccy_of = lambda t, d: next((c for rx, c in _CCY_PATS if rx.search(t)), d)
    scale = sc if (sc := scale_of(hdr_blob)) != 1.0 else scale_of(ptext)
    ccy = ccy_of(hdr_blob, "") or ccy_of(ptext, (default_ccy or "USD").strip().upper()) or "USD"

    facts, prov, matched = [], {}, []
    pno, tid, bbox = int(table["page"]), str(table["table_id"]), list(table["bbox"])
    for row in rows[data_start:]:
        if not row or not (m := _match_metric(lbl := " ".join(str(row[0] or "").split()))): continue
        metric, kind, sign, utype = m
        unit = "shares" if utype == "shares" else "raw"
        for c_idx, (col_pt, col_start, col_end, col_hdr) in col_periods.items():
            if c_idx >= len(row) or (num := parse_accounting_number(row[c_idx])) is None: continue
            mult = 1.0 if (utype == "shares" and abs(num) > 1e7) else scale
            val = abs(num * mult) if sign == "abs" else num * mult
            pt, ps = ("INSTANT", None) if kind == "instant" else (col_pt, col_start)
            pid = f"prov:pdf:{source_id}:{tid}:{metric}:{pt}:{col_end}"
            prov[pid] = {"prov_id": pid, "source_type": "pdf_table", "source_id": source_id, "source_url": source_url, "filing_form": "PDF", "page": pno, "table_id": tid, "bbox": bbox, "excerpt": f"{lbl} | {col_hdr} = {row[c_idx]} (scale={mult:g}, {ccy})"}
            facts.append({"fact_id": f"pdf:{tk}:{tid}:{metric}:{pt}:{col_end}", "ticker": tk, "metric": metric, "value": val, "currency": ccy, "unit": unit, "period_start": ps, "period_end": col_end, "period_type": pt, "filed_at": None, "taxonomy": "pdf_table", "filing_id": f"{source_id}:{tid}", "is_restated": False, "as_reported_value": val, "prov_id": pid})
            matched.append(metric)

    return facts, prov, {"page": pno, "table_id": tid, "bbox": bbox, "currency": ccy, "scale": scale, "headers": headers, "row_count": len(rows), "matched_metrics": sorted(set(matched))}


def parse_financial_pdf(
    pdf_source: Path | str, ticker: str, *, currency: str = "USD", max_pages: int = 40,
    cache: DiskCache | None = None, http: HttpClient | None = None, prefer_docling: bool = False,
) -> dict[str, Any]:
    """Parse financial statement tables from a local PDF path or HTTP(S) PDF URL."""
    tk, tmp_dir = (ticker or "").strip().upper(), None
    def _cov(sid: str, st: str, n: int, dt: str, u: str | None) -> list[dict[str, Any]]:
        return [{"source_id": sid, "label": f"PDF ({sid})", "tier": "A_zero_key", "state": st, "records_count": n, "detail": dt, "url": u, "fetched_at": utc_now_iso()}]
    try:
        lp, url, tmp_dir = _resolve_pdf(pdf_source, cache, http)
        sid = Path(url.split("?")[0]).name if url else lp.name
        if not lp.is_file(): raise FileNotFoundError(f"PDF not found: {lp}")

        use_doc = prefer_docling and importlib.util.find_spec("docling") is not None
        backend = "docling" if use_doc else "pdfplumber"
        if use_doc:
            try: pages, tables = _extract_docling(lp, max_pages)
            except Exception: backend, (pages, tables) = "pdfplumber", _extract_pdfplumber(lp, max_pages)
        else:
            pages, tables = _extract_pdfplumber(lp, max_pages)

        facts, prov, raw_tables = [], {}, []
        for tbl in tables:
            tf, tp, tm = _parse_table(tbl, tk, sid, url, currency)
            facts.extend(tf); prov.update(tp)
            if tm: raw_tables.append(tm)
        return {"backend": backend, "pages_scanned": pages, "tables_found": len(tables), "raw_tables": raw_tables, "facts": facts, "provenance": prov, "coverage": _cov(f"pdf_table:{sid}", "fetched" if facts else "partial", len(facts), f"backend={backend}, pages={pages}, tables={len(tables)}", url)}
    except Exception as exc:
        src_s = str(pdf_source)
        return {"backend": "none", "pages_scanned": 0, "tables_found": 0, "raw_tables": [], "facts": [], "provenance": {}, "coverage": _cov("pdf_table", "error", 0, f"{type(exc).__name__}: {exc}", src_s if src_s.startswith(("http://", "https://")) else None)}
    finally:
        if tmp_dir is not None: tmp_dir.cleanup()
