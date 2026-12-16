"""SEC EDGAR ingestion adapter for company-deep-research v2."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from functools import lru_cache
import os
from pathlib import Path
import re
import sys
from typing import Any
import warnings

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

from ..blueprints import load_taxonomy_map
from ..io_utils import DiskCache, HttpClient, RateLimiter, atomic_write_text, safe_float, today_iso, utc_now_iso, wrap_untrusted_slice

SEC_TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SEC_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_ARCHIVES_BASE = "https://www.sec.gov/Archives/edgar/data"

ALLOWED_XBRL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-Q", "10-Q/A"})
ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"})
QUARTERLY_FORMS = frozenset({"10-Q", "10-Q/A"})
_US_EXCHANGE_SUFFIXES = (".US", ".NYSE", ".NASDAQ", ".N", ".O", ".OQ", ".K")
_FOREIGN_EXCHANGE_SUFFIXES = (
    ".HK", ".L", ".T", ".TO", ".V", ".CN", ".NE", ".AS", ".DE", ".PA", ".CO",
    ".KS", ".KQ", ".TW", ".TWO", ".SI", ".AX", ".SW", ".SS", ".SZ", ".SA",
    ".NS", ".BO", ".ST", ".OL", ".HE", ".MI", ".MC", ".BR", ".F", ".VI",
    ".WA", ".JO", ".NZ", ".MX", ".SR", ".JK", ".BK", ".KL",
)
EXCHANGE_SUFFIXES = _US_EXCHANGE_SUFFIXES + _FOREIGN_EXCHANGE_SUFFIXES
HFIAA_EFFECTIVE_DATE = "2026-03-18"
_DEFAULT_SEC_UA = "CompanyDeepResearch/2.7 (unconfigured-placeholder-contact; set SEC_EDGAR_USER_AGENT)"
_PLACEHOLDER_UA_RE = re.compile(r"(?:example\.com|example\.org|placeholder|your@)", re.I)


def is_placeholder_sec_user_agent(ua: str | None) -> bool:
    s = (ua or "").strip()
    if not s:
        return True
    return bool(_PLACEHOLDER_UA_RE.search(s)) or "@" not in s

_BLOCKS = "p div tr li h1 h2 h3 h4 h5 h6 section table hr blockquote".split()
_STOP = frozenset("the and for that with this from are was were have has had not but you our their they its can may will shall could would should into about such any all other more than which when where while been being also these those".split())
_LM_NEG = frozenset("adverse adversely bankruptcy breach default deficit delay decline deteriorate disruption downturn failure fail fraud impair impairment inability insolvency loss losses negative penalty recession risk risks severe shortage suspend terminate threat unable uncertain uncertainty unfavorable volatile volatility weaken writedown".split())
_LM_LIT = frozenset("allege alleged allegation antitrust arbitration claim claims class complaint court damages defendant enforcement fine fines indictment injunction investigation judgment lawsuit legal liability litigation penalty plaintiff proceeding prosecution regulatory sanction settlement subpoena sue suit tribunal violation".split())

_sp = lambda w: r"\s*".join(w)
_P1 = r"(?:PART\s+I[\s\.,\-\u2013\u2014:]*(?:FINANCIAL\s+INFORMATION[\s\.,\-\u2013\u2014:]*)?)?"
_P2 = r"(?:PART\s+II[\s\.,\-\u2013\u2014:]*(?:OTHER\s+INFORMATION[\s\.,\-\u2013\u2014:]*)?)?"
_RW, _MW, _LW = rf"{_sp('RISK')}\s+{_sp('FACTORS')}", rf"{_sp('MANAGEMENT')}['\u2019]?S?\s+{_sp('DISCUSSION')}", rf"{_sp('LEGAL')}\s+{_sp('PROCEEDINGS')}"
_BOL = r"(?:^|\n)\s*"
_it = lambda num, title, pfx="": rf"{_BOL}{pfx}ITEM\s+{num}\.?\s*[\-\u2013\u2014:]?\s*{title}"
_sit = lambda nums, pfx="": rf"{_BOL}{pfx}ITEM\s+(?:{nums})\b"

_SLICE_SPECS: dict[str, list[tuple[str, tuple[str, ...], str, int]]] = {
    "10-K": [
        ("item_1_business", (_it("1", rf"{_sp('BUSINESS')}\b"),), _sit("1A|1B|1C|2"), 45000),
        ("item_1a_risk_factors", (_it("1A", rf"{_RW}\b"),), _sit("1B|1C|2|3"), 55000),
        ("item_1c_cybersecurity", (_it("1C", r"CYBERSECURITY\b"),), _sit("2|3"), 15000),
        ("item_3_legal", (_it("3", rf"{_LW}\b"),), _sit("4|5"), 20000),
        ("item_7_mda", (_it("7", _MW),), _sit("7A|8"), 55000),
        ("item_7a_market_risk", (_it("7A", r"QUANTITATIVE\s+AND\s+QUALITATIVE"),), _sit("8"), 20000),
        ("item_8_notes", (_it("8", r"FINANCIAL\s+STATEMENTS"),), _sit("9"), 45000),
    ],
    "10-Q": [
        ("part1_item2_mda", (_it("2", _MW, _P1),), rf"{_BOL}(?:ITEM\s+(?:3|4)\b|PART\s+II\b)", 45000),
        ("part2_item1_legal", (_it("1", rf"{_LW}\b", _P2),), _sit("1A|2|5|6", _P2), 20000),
        ("part2_item1a_risk_factors", (_it("1A", rf"{_RW}\b", _P2),), _sit("2|3|4|5|6", _P2), 45000),
    ],
    "20-F": [
        ("item_3d_risk_factors", (_it(r"3\.?\s*D", rf"{_RW}\b"), rf"{_BOL}D\.?\s+{_RW}\b"), _sit("4"), 55000),
        ("item_4_company_info", (_it("4", r"INFORMATION\s+ON\s+THE\s+COMPANY\b"),), _sit("4A|5"), 45000),
        ("item_5_operating_review", (_it("5", r"OPERATING\s+AND\s+FINANCIAL\s+REVIEW"),), _sit("6"), 55000),
        ("item_6_directors_mgmt", (_it("6", r"DIRECTORS"),), _sit("7"), 35000),
        ("item_7_major_shareholders", (_it("7", r"MAJOR\s+SHAREHOLDERS"),), _sit("8"), 30000),
    ],
    "40-F": [
        ("risk_factors", (rf"{_BOL}(?:ITEM\s+\d+[A-Z]?\.?\s*)?{_RW}\b",), rf"{_BOL}(?:DIVIDENDS|CAPITAL\s+STRUCTURE|DIRECTORS|LEGAL\s+PROCEEDINGS|CONTROLS)\b", 45000),
        ("mda", (rf"{_BOL}{_MW}",), rf"{_BOL}(?:CONSOLIDATED\s+FINANCIAL\s+STATEMENTS|CONTROLS\s+AND\s+PROCEDURES)\b", 45000),
    ],
    "DEF 14A": [
        ("executive_comp", (rf"{_BOL}(?:COMPENSATION\s+DISCUSSION\s+AND\s+ANALYSIS|EXECUTIVE\s+COMPENSATION)\b",), rf"{_BOL}(?:SECURITY\s+OWNERSHIP|EQUITY\s+COMPENSATION|CERTAIN\s+RELATIONSHIPS|PROPOSAL\s+\d)\b", 45000),
        ("beneficial_ownership", (rf"{_BOL}SECURITY\s+OWNERSHIP\s+OF\s+CERTAIN\s+BENEFICIAL\s+OWNERS",), rf"{_BOL}(?:CERTAIN\s+RELATIONSHIPS|DELINQUENT|EXECUTIVE\s+COMPENSATION|PROPOSAL\s+\d)\b", 30000),
        ("board_governance", (rf"{_BOL}(?:CORPORATE\s+GOVERNANCE|PROPOSAL\s+1[\s\.\-\u2013\u2014:]+ELECTION\s+OF\s+DIRECTORS)",), rf"{_BOL}(?:EXECUTIVE\s+COMPENSATION|COMPENSATION\s+DISCUSSION|PROPOSAL\s+2)\b", 35000),
        ("related_party", (rf"{_BOL}CERTAIN\s+RELATIONSHIPS\s+AND\s+RELATED",), rf"{_BOL}(?:PROPOSAL\s+\d|AUDIT\s+COMMITTEE|SECURITY\s+OWNERSHIP|OTHER\s+MATTERS)\b", 20000),
    ],
}


def _soup(markup: str) -> BeautifulSoup:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
        return BeautifulSoup(markup or "", "lxml")


def _cov(sid: str, label: str, state: str, count: int, detail: str, url: str | None = None) -> dict[str, Any]:
    return {"source_id": sid, "label": label, "tier": "A_zero_key", "state": state, "records_count": count, "detail": detail, "url": url, "fetched_at": utc_now_iso()}


def _edgar_result(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"cik": None, "sec_form_family": "NONE", "taxonomy": "unknown", "currency": "USD", "entity": {}, "facts": [], "provenance": {}, "slice_files": {}, "signals": {}, "coverage": []}
    return base | kw


@lru_cache(maxsize=1)
def _xbrl_tag_index() -> dict[str, dict[str, list[tuple[str, int, str, str, str]]]]:
    idx: dict[str, dict[str, list[tuple[str, int, str, str, str]]]] = {"us-gaap": defaultdict(list), "ifrs-full": defaultdict(list)}
    for metric, spec in (load_taxonomy_map().get("metrics") or {}).items():
        if not isinstance(spec, dict): continue
        k, s, u = str(spec.get("kind") or "additive_flow"), str(spec.get("sign") or "raw"), str(spec.get("unit_type") or "currency")
        for yk, sk in (("us_gaap", "us-gaap"), ("ifrs_full", "ifrs-full")):
            for rank, concept in enumerate(spec.get(yk) or ()):
                idx[sk][str(concept)].append((str(metric), rank, k, s, u))
    return idx


def _parse_iso(val: Any) -> date | None:
    try: return date.fromisoformat(str(val).strip()[:10]) if val else None
    except ValueError: return None


def _norm_cik(cik: str | int | None) -> str | None:
    d = re.sub(r"\D", "", str(cik)) if cik is not None else ""
    return d.zfill(10) if d else None


def _archives_url(cik10: str, accn: str | None, doc: str = "") -> str:
    if not accn: return SEC_FACTS_URL.format(cik=cik10)
    base = f"{SEC_ARCHIVES_BASE}/{int(cik10)}/{accn.replace('-', '')}"
    return f"{base}/{doc}" if doc else f"{base}/"


def _classify_period(start_dt: date | None, end_dt: date, kind: str) -> str | None:
    if kind == "instant": return "INSTANT"
    if start_dt is None: return "INSTANT" if kind == "non_additive_flow" else None
    days = (end_dt - start_dt).days
    if 320 <= days <= 390: return "FY"
    if 240 <= days <= 295: return "9M"
    if 150 <= days <= 205: return "H1"
    return f"Q{(end_dt.month - 1) // 3 + 1}" if 60 <= days <= 115 else None


def extract_bitemporal_facts(
    facts_json: dict[str, Any], ticker: str, cik: str | int
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], str, str]:
    """Extract canonical bitemporal facts + PROV records across us-gaap and ifrs-full."""
    root = facts_json.get("facts") if isinstance(facts_json, dict) else None
    if not isinstance(root, dict): return [], {}, "unknown", "USD"
    tk, cik10, tag_index = (ticker or "").strip().upper(), _norm_cik(cik) or "0000000000", _xbrl_tag_index()
    best: dict[tuple[str, str, str, str, str, str], tuple[tuple[int, int, str], dict[str, Any], dict[str, Any]]] = {}
    stats: dict[tuple[str, str], list[Any]] = {}

    for tax in ("us-gaap", "ifrs-full"):
        concepts = root.get(tax)
        if not isinstance(concepts, dict): continue
        for concept, mappings in tag_index[tax].items():
            units_map = c_obj.get("units") if isinstance(c_obj := concepts.get(concept), dict) else None
            if not isinstance(units_map, dict): continue
            for metric, rank, kind, sign, utype in mappings:
                for uname, entries in units_map.items():
                    if not isinstance(entries, list): continue
                    u = str(uname).strip()
                    ccy = "__SHARES__" if (utype == "shares" and u.lower() == "shares") else (u.upper() if utype != "shares" and len(u) == 3 and u.isalpha() else "")
                    if not ccy: continue
                    for row in entries:
                        if not isinstance(row, dict): continue
                        form, raw_val, end_dt = str(row.get("form") or "").strip().upper(), safe_float(row.get("val")), _parse_iso(row.get("end"))
                        if form not in ALLOWED_XBRL_FORMS or raw_val is None or end_dt is None: continue
                        start_dt = _parse_iso(row.get("start"))
                        if (pt := _classify_period(start_dt, end_dt, kind)) is None: continue
                        val, pe = abs(raw_val) if sign == "abs" else raw_val, end_dt.isoformat()
                        ps = None if pt == "INSTANT" else (start_dt.isoformat() if start_dt else None)
                        filed_at = fdt.isoformat() if (fdt := _parse_iso(row.get("filed"))) else None
                        accn = str(row.get("accn") or "").strip() or None
                        prio = (rank, 0 if form.endswith("/A") else 1, f"{0 if (pt == 'FY' and form in ANNUAL_FORMS) else 1}:{accn or ''}")
                        pid = f"sec_xbrl:{cik10}:{accn or filed_at or 'na'}:{tax}:{concept}"
                        prov = {"prov_id": pid, "source_type": "sec_xbrl", "source_id": accn or f"CIK{cik10}", "source_url": _archives_url(cik10, accn), "filing_form": form, "filing_date": filed_at, "excerpt": f"{tax}:{concept}"}
                        fact = {"fact_id": f"{tk}:{metric}:{pt}:{pe}:{filed_at or 'na'}:{tax}:{ccy}", "ticker": tk, "metric": metric, "value": val, "currency": "USD" if ccy == "__SHARES__" else ccy, "unit": "shares" if utype == "shares" else "raw", "period_start": ps, "period_end": pe, "period_type": pt, "filed_at": filed_at, "taxonomy": tax, "filing_id": accn, "is_restated": False, "as_reported_value": val, "prov_id": pid}
                        key = (tax, metric, ccy, pt, pe, filed_at or "")
                        if key not in best or prio < best[key][0]: best[key] = (prio, fact, prov)
                        if ccy != "__SHARES__":
                            st = stats.setdefault((tax, ccy), ["", "", "", 0])
                            if pt == "FY" and metric == "revenue" and pe > st[0]: st[0] = pe
                            if pt == "FY" and pe > st[1]: st[1] = pe
                            if pe > st[2]: st[2] = pe
                            st[3] += 1

    if stats:
        primary_tax, primary_ccy = max(stats.items(), key=lambda kv: tuple(kv[1]))[0]
    else:
        primary_tax, primary_ccy = "unknown", "USD"
    facts_out, prov_out = [], {}
    for _, fact, prov in best.values():
        if fact["unit"] == "shares":
            fact["currency"] = primary_ccy
            fact["fact_id"] = fact["fact_id"].replace(":__SHARES__", f":{primary_ccy}")
        facts_out.append(fact)
        prov_out[prov["prov_id"]] = prov
    facts_out.sort(key=lambda f: (f["period_end"], f["metric"], f["period_type"], f["filed_at"] or ""))
    return facts_out, prov_out, primary_tax, primary_ccy


def _html_to_clean_text(html: str) -> str:
    sp = _soup(html)
    for t in sp.find_all(["script", "style", "noscript", "title", "ix:header", "ix:hidden"]): t.decompose()
    for br in sp.find_all("br"): br.replace_with("\n")
    for c in sp.find_all(["td", "th"]): c.append(" ")
    for b in sp.find_all(_BLOCKS): b.insert_before("\n"); b.append("\n")
    raw = sp.get_text("").replace("\xa0", " ").replace("\u200b", "").replace("\r\n", "\n").replace("\r", "\n")
    out, bl = [], 0
    for ln in (re.sub(r"[ \t]+", " ", x).strip() for x in raw.split("\n")):
        if not ln:
            bl += 1
            if bl <= 1 and out: out.append("")
        else:
            bl = 0; out.append(ln)
    return "\n".join(out).strip()


def _extract_best_section(text: str, start_pats: tuple[str, ...], stop_pat: str, max_chars: int) -> str | None:
    stop_re = re.compile(stop_pat, re.I)
    matches = sorted((m for pat in start_pats for m in re.finditer(pat, text, re.I)), key=lambda m: m.start())
    cands: list[tuple[bool, int, int, str]] = []
    for i, m in enumerate(matches):
        ls = text.rfind("\n", 0, m.end()) + 1
        le = text.find("\n", m.end())
        is_toc = bool(re.search(r"(?:\.{2,}|\s)\d{1,4}$", text[ls : (le if le != -1 else len(text))].strip()))
        nxt = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sm = stop_re.search(text, pos=m.end() + 20)
        if chunk := text[ls : min(nxt, sm.start() if sm else len(text))].strip():
            cands.append((is_toc, min(len(chunk), max_chars), ls, chunk[:max_chars]))
    if not cands: return None
    non_toc = [c for c in cands if not c[0]] or cands
    substantial = [c for c in non_toc if c[1] >= 250] or non_toc
    return max(substantial, key=lambda c: (c[1], c[2]))[3].strip()


def slice_html_filing(html: str, form_family: str) -> dict[str, str]:
    """Slice an SEC HTML filing into named text sections."""
    if not (text := _html_to_clean_text(html)): return {}
    fam = (form_family or "").strip().upper()
    if fam in {"10-K/A", "20-F/A", "40-F/A", "10-Q/A"}: fam = fam[:-2]
    if fam in {"8-K", "6-K"}: return {"release_text": text[:45000]}
    if not (specs := _SLICE_SPECS.get(fam)): return {"full_text": text[:45000]}
    slices = {k: s for k, st, sp, cap in specs if (s := _extract_best_section(text, st, sp, cap))}
    if not slices and fam == "40-F": slices["full_text"] = text[:45000]
    return slices


def compute_risk_diff(current_text: str, prior_text: str) -> dict[str, Any]:
    """Paragraph Jaccard similarity diff + Loughran-McDonald negative/litigious tone delta."""
    paras = lambda txt: ps if len(ps := [p.strip() for p in re.split(r"\n{2,}", txt or "") if len(p.strip()) >= 40]) >= 2 else [ln.strip() for ln in (txt or "").split("\n") if len(ln.strip()) >= 40]
    rates = lambda txt: (round(sum(w in _LM_NEG for w in ws) * 1000.0 / len(ws), 2), round(sum(w in _LM_LIT for w in ws) * 1000.0 / len(ws), 2)) if (ws := re.findall(r"[a-z]+", (txt or "").lower())) else (0.0, 0.0)
    cur_p, pri_p = paras(current_text), paras(prior_text)
    tok = lambda p: {w for w in re.findall(r"[a-z]{3,}", p.lower()) if w not in _STOP}
    cur_s, pri_s = [tok(p) for p in cur_p], [tok(p) for p in pri_p]
    sim_of = lambda t, pool: max((len(t & o) / len(t | o) for o in pool if o and (t & o)), default=0.0) if t and pool else 0.0

    added, modified = [], 0
    for para, pset in zip(cur_p, cur_s):
        sim = sim_of(pset, pri_s)
        if sim < 0.45: added.append(para[:260])
        elif sim < 0.85: modified += 1
    removed = [p[:260] for p, s in zip(pri_p, pri_s) if sim_of(s, cur_s) < 0.45]
    nc, lc = rates(current_text); np_, lp = rates(prior_text)
    return {"current_paragraphs": len(cur_p), "prior_paragraphs": len(pri_p), "added_count": len(added), "removed_count": len(removed), "modified_count": modified, "added_samples": added[:8], "removed_samples": removed[:8], "negative_rate_current": nc, "negative_rate_prior": np_, "negative_delta": round(nc - np_, 2), "litigious_rate_current": lc, "litigious_rate_prior": lp, "litigious_delta": round(lc - lp, 2)}


class EdgarAdapter:
    """Thin SEC EDGAR client wrapping DiskCache, RateLimiter(0.15), and pure extractors."""

    extract_bitemporal_facts = staticmethod(extract_bitemporal_facts)
    slice_html_filing = staticmethod(slice_html_filing)
    compute_risk_diff = staticmethod(compute_risk_diff)

    def __init__(self, cache: DiskCache, http: HttpClient | None = None, user_agent: str | None = None) -> None:
        self.cache = cache
        self.user_agent = user_agent or os.environ.get("SEC_EDGAR_USER_AGENT") or os.environ.get("SEC_USER_AGENT") or _DEFAULT_SEC_UA
        self.has_placeholder_ua = is_placeholder_sec_user_agent(self.user_agent)
        self._warned_placeholder_ua = False
        self.http = http or HttpClient(self.user_agent, rate_limiter=RateLimiter(0.15))

    def _warn_placeholder_ua_once(self) -> None:
        if self.has_placeholder_ua and not self._warned_placeholder_ua:
            self._warned_placeholder_ua = True
            print(
                "WARNING: SEC_EDGAR_USER_AGENT is unset or uses a placeholder contact; "
                "set SEC_EDGAR_USER_AGENT='AppName/2.7 (real-contact@domain.tld)' for SEC EDGAR requests.",
                file=sys.stderr,
            )

    def _cached(self, key: str, url: str, *, ttl: float = 86400.0, as_text: bool = False) -> tuple[Any | None, str | None]:
        hit = self.cache.get_json(key, ttl_seconds=ttl)
        if as_text:
            if isinstance(hit, dict) and isinstance(hit.get("text"), str): return hit["text"], None
            self._warn_placeholder_ua_once()
            data, err = self.http.get_text(url)
            if data is not None and err is None: self.cache.set_json(key, {"text": data})
            return data, err
        if hit is not None: return hit, None
        self._warn_placeholder_ua_once()
        data, err = self.http.get_json(url)
        if data is not None and err is None: self.cache.set_json(key, data)
        return data, err

    def lookup_cik(self, ticker: str) -> tuple[str | None, str | None]:
        """Resolve US-listed ticker to (10-digit CIK, company title) via cached company_tickers.json."""
        norm = (ticker or "").strip().upper()
        if not norm: return None, None
        if any(norm.endswith(sfx) for sfx in _FOREIGN_EXCHANGE_SUFFIXES):
            return None, None
        if not isinstance((data := self._cached("sec:company_tickers", SEC_TICKERS_URL, ttl=604800.0)[0]), dict): return None, None
        by_tk = {str(r["ticker"]).strip().upper(): (cik, str(r.get("title") or "").strip()) for r in data.values() if isinstance(r, dict) and r.get("ticker") and (cik := _norm_cik(r.get("cik_str")))}
        base = next((norm[: -len(sfx)] for sfx in _US_EXCHANGE_SUFFIXES if norm.endswith(sfx)), norm)
        cands = [base, base.replace(".", "-")]
        return next((by_tk[c] for c in cands if c in by_tk), (None, None))

    def _find_exhibit(self, cik10: str, accn: str, pats: tuple[str, ...]) -> str | None:
        idx = self._cached(f"sec:idx:{cik10}:{accn}", _archives_url(cik10, accn, "index.json"), ttl=604800.0)[0]
        items = ((idx or {}).get("directory") or {}).get("item") if isinstance(idx, dict) else None
        if not isinstance(items, list): return None
        for pat in pats:
            rx = re.compile(pat, re.I)
            for it in items:
                name = str((it or {}).get("name") or "")
                if rx.search(name) and name.lower().endswith((".htm", ".html", ".txt", ".xml")): return name
        return None

    def _fetch_doc(self, cik10: str, filing: dict[str, Any], override: str | None = None) -> str | None:
        accn, doc = str(filing.get("accessionNumber") or "").strip(), override or str(filing.get("primaryDocument") or "").strip()
        return self._cached(f"sec:doc:{cik10}:{accn}:{doc}", _archives_url(cik10, accn, doc), ttl=604800.0, as_text=True)[0] if accn and doc else None

    def _summarize_form4(self, cik10: str, filings: list[dict[str, Any]], fam: str) -> dict[str, Any]:
        f4 = [f for f in filings if f["form"] in {"4", "4/A"}]
        is_fpi, in_effect = fam in {"20-F", "40-F"}, today_iso() >= HFIAA_EFFECTIVE_DATE
        note = (f"FPI insiders subject to Sec.16(a) Form 4 since {HFIAA_EFFECTIVE_DATE} (HFIAA); prior absence reflects exemption." if in_effect else f"FPI insiders exempt from Form 4 prior to HFIAA ({HFIAA_EFFECTIVE_DATE}).") if is_fpi else "Domestic Sec.16(a) Form 4 active."
        buys, sells, samples = 0, 0, []
        for row in f4[:8]:
            doc = str(row.get("primaryDocument") or "").strip().split("/")[-1]
            if not doc or not (xml := self._fetch_doc(cik10, row, override=doc)) or "<" not in xml: continue
            sp = _soup(xml)
            owner = el.get_text(strip=True) if (el := sp.find("rptownername")) else "Unknown"
            for tx in sp.find_all("nonderivativetransaction")[:3]:
                code = c.get_text(strip=True).upper() if (c := tx.find("transactioncode")) else ""
                buys += code == "P"; sells += code == "S"
                if len(samples) < 12 and code:
                    vo = lambda t: safe_float((nd.find("value") or nd).get_text(strip=True)) if (nd := tx.find(t)) else None
                    samples.append({"filing_date": row.get("filingDate"), "insider": owner, "code": code, "shares": vo("transactionshares"), "price": vo("transactionpricepershare")})
        return {"total_filings_recent": len(f4), "latest_filing_date": f4[0].get("filingDate") if f4 else None, "is_fpi": is_fpi, "hfiaa_effective_date": HFIAA_EFFECTIVE_DATE, "hfiaa_in_effect": in_effect, "hfiaa_note": note, "open_market_buys_sampled": buys, "open_market_sells_sampled": sells, "sample_transactions": samples}

    def _extract_subsidiaries(self, cik10: str, annual: dict[str, Any] | None, fam: str) -> list[dict[str, str]]:
        accn = str((annual or {}).get("accessionNumber") or "").strip()
        ex = self._find_exhibit(cik10, accn, (r"ex[-_]?8\b|exhibit[-_]?8|subsidiar",) if fam == "20-F" else (r"ex[-_]?21|exhibit[-_]?21|subsidiar",)) if accn and annual else None
        if not (html := self._fetch_doc(cik10, annual, override=ex) if ex and annual else None): return []
        subs, seen = [], set()
        for tr in _soup(html).find_all("tr"):
            cells = [c for td in tr.find_all(["td", "th"]) if (c := " ".join(td.get_text(" ", strip=True).split()))]
            if not cells or len(cells[0]) < 3 or (low := cells[0].lower()) in seen or low in {"name", "subsidiary", "subsidiaries", "name of subsidiary", "entity"}: continue
            seen.add(low); subs.append({"name": cells[0][:160], "jurisdiction": cells[1][:80] if len(cells) > 1 else ""})
            if len(subs) >= 100: break
        return subs

    def fetch_company_edgar(self, ticker: str, cik: str | None, slices_dir: str | Path, *, light_peer_mode: bool = False) -> dict[str, Any]:
        """Fetch SEC XBRL bitemporal facts and (unless light_peer_mode) slice filings + signals."""
        ua_warn = "; placeholder_ua_warning=set SEC_EDGAR_USER_AGENT with real contact email" if self.has_placeholder_ua else ""
        tk, cik10, title = (ticker or "").strip().upper(), _norm_cik(cik), ""
        if not cik10:
            cik10, found = self.lookup_cik(tk)
            title = found or ""
        if not cik10:
            return _edgar_result(coverage=[_cov("sec_edgar", "SEC EDGAR", "skipped_not_applicable", 0, f"No SEC CIK for {tk}{ua_warn}")])

        furl = SEC_FACTS_URL.format(cik=cik10)
        fjson, ferr = self._cached(f"sec:facts:{cik10}", furl, ttl=86400.0)
        facts, prov, tax, ccy = extract_bitemporal_facts(fjson, tk, cik10) if isinstance(fjson, dict) else ([], {}, "unknown", "USD")
        obs_forms = {p.get("filing_form", "") for p in prov.values()}
        infer_fam = lambda fs: next((b for b in ("10-K", "20-F", "40-F") if b in fs or f"{b}/A" in fs), "NONE")

        if light_peer_mode:
            st = "fetched" if facts else ("error" if ferr else "partial")
            return _edgar_result(cik=cik10, sec_form_family=infer_fam(obs_forms), taxonomy=tax, currency=ccy, entity={"name": (fjson or {}).get("entityName") or title}, facts=facts, provenance=prov, coverage=[_cov("sec_edgar_xbrl", "SEC XBRL (Peer)", st, len(facts), f"{ferr or f'tax={tax}, ccy={ccy}'}{ua_warn}", furl)])

        surl = SEC_SUBMISSIONS_URL.format(cik=cik10)
        sub, serr = self._cached(f"sec:sub:{cik10}", surl, ttl=43200.0)
        sd = sub if isinstance(sub, dict) else {}
        rec = (sd.get("filings") or {}).get("recent")
        cols = ("form", "filingDate", "reportDate", "accessionNumber", "primaryDocument", "items")
        filings = [{c: (str(rec[c][i] or "").strip().upper() if c == "form" else rec[c][i]) if c in rec and i < len(rec[c]) else None for c in cols} for i in range(len(rec.get("form") or []))] if isinstance(rec, dict) else []
        entity = {k: sd.get(sk) for k, sk in (("sic", "sic"), ("sic_description", "sicDescription"), ("state_of_incorporation", "stateOfIncorporation"), ("fiscal_year_end", "fiscalYearEnd"), ("ein", "ein"))}
        entity |= {"name": sd.get("name") or (fjson or {}).get("entityName") or title, "exchanges": sd.get("exchanges") or [], "tickers": sd.get("tickers") or []}

        annuals = [f for f in filings if f["form"] in ANNUAL_FORMS]
        quarterlies = [f for f in filings if f["form"] in QUARTERLY_FORMS]
        recent_6k = [f for f in filings if f["form"] in {"6-K", "6-K/A"}][:20]
        sc13 = [f for f in filings if f["form"].startswith(("SC 13D", "SC 13G"))][:25]
        f8ks = [f for f in filings if f["form"] in {"8-K", "8-K/A"}][:40]
        events_8k: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for f8 in f8ks:
            ri = f8.get("items") or []
            for code in (ri if isinstance(ri, list) else str(ri).split(",")):
                if c := str(code).strip():
                    events_8k[c].append({"filingDate": f8.get("filingDate"), "accessionNumber": f8.get("accessionNumber")})

        fam, sdir, slice_files = infer_fam({f["form"] for f in annuals} | obs_forms), Path(slices_dir), {}
        prompt_injection_flags: dict[str, list[str]] = {}

        def _slice_save(prefix: str, form_kind: str, filing: dict[str, Any] | None, ex_pats: tuple[str, ...] = ()) -> dict[str, str]:
            if not filing:
                return {}
            accn = str(filing.get("accessionNumber") or "")
            ex = self._find_exhibit(cik10, accn, ex_pats) if ex_pats else None
            if not (html := self._fetch_doc(cik10, filing, override=ex)):
                return {}
            sections = slice_html_filing(html, form_kind)
            for k, body in sections.items():
                slice_key = f"{prefix}_{k}"
                wrapped, flags = wrap_untrusted_slice(body, f"sec_edgar:{cik10}:{accn or 'unknown'}:{slice_key}")
                if flags:
                    prompt_injection_flags[slice_key] = flags
                p = sdir / f"{slice_key}.txt"
                atomic_write_text(p, wrapped + "\n")
                slice_files[slice_key] = str(p)
            return sections

        prim_ann = [f for f in annuals if not f["form"].endswith("/A")] or annuals
        latest_ann, prior_ann = (prim_ann[0] if prim_ann else None), (prim_ann[1] if len(prim_ann) > 1 else None)
        latest_dt, risk_diff = str((latest_ann or {}).get("filingDate") or ""), {}
        rf_of = lambda sl: sl.get("item_1a_risk_factors") or sl.get("item_3d_risk_factors") or sl.get("risk_factors") or ""

        if latest_ann and fam != "NONE":
            cur_rf = rf_of(_slice_save(fam.lower().replace("-", ""), fam, latest_ann))
            if cur_rf and prior_ann and (phtml := self._fetch_doc(cik10, prior_ann)):
                if pri_rf := rf_of(slice_html_filing(phtml, fam)):
                    risk_diff = compute_risk_diff(cur_rf, pri_rf)

        if (pq := [f for f in quarterlies if f["form"] == "10-Q"] or quarterlies) and str(pq[0].get("filingDate") or "") > latest_dt:
            _slice_save("10q", "10-Q", pq[0])
        if fam == "10-K" and (px := [f for f in filings if f["form"] == "DEF 14A"]):
            _slice_save("def14a", "DEF 14A", px[0])
        if e8k := [f for f in f8ks if "2.02" in (f.get("items") or [])]:
            _slice_save("8k_202", "8-K", e8k[0], (r"ex[-_]?99[-_.]?1", r"99[-_.]?1", r"earn|press|release"))
        if fam in {"20-F", "40-F"} and (n6k := [f for f in recent_6k if str(f.get("filingDate") or "") > latest_dt]):
            _slice_save("6k_interim", "6-K", n6k[0], (r"ex[-_]?99[-_.]?1", r"99[-_.]?1"))

        signals = {
            "annual_filings": annuals[:10],
            "quarterly_filings": quarterlies[:12],
            "events_8k_by_item": dict(events_8k),
            "recent_6k_filings": recent_6k[:10],
            "sc13_filings": sc13[:15],
            "form4_summary": self._summarize_form4(cik10, filings, fam),
            "subsidiaries": self._extract_subsidiaries(cik10, latest_ann, fam),
            "risk_diff": risk_diff,
            "prompt_injection_flags": prompt_injection_flags,
        }
        coverage = [
            _cov("sec_edgar_xbrl", "SEC XBRL", "fetched" if facts else ("error" if ferr else "partial"), len(facts), f"{ferr or f'tax={tax}, ccy={ccy}'}{ua_warn}", furl),
            _cov("sec_edgar_filings", "SEC Filings", "fetched" if filings else ("error" if serr else "partial"), len(slice_files), f"{serr or f'form={fam}, slices={len(slice_files)}'}{ua_warn}", surl),
        ]
        return _edgar_result(cik=cik10, sec_form_family=fam, taxonomy=tax, currency=ccy, entity=entity, facts=facts, provenance=prov, slice_files=slice_files, signals=signals, coverage=coverage)
