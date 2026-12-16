#!/usr/bin/env python3
"""Main v2 company-deep-research dossier compiler CLI and library entrypoint."""
from __future__ import annotations

import argparse
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from datetime import date
import inspect
import json
from pathlib import Path
import re, sys
from typing import Any

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path: sys.path.insert(0, str(_DIR))

from cdr.adapters.fx_rates import fetch_annual_average_fx_rates, fetch_rolling_average_fx_rate
from cdr.adapters.registries import build_static_tier_bc_coverage, run_registries
from cdr.blueprints import classify_company_blueprint
from cdr.brief_renderer import render_collection_brief, render_financial_tables_markdown
from cdr.io_utils import DiskCache, assert_no_zone_d, atomic_write_json, atomic_write_text, infer_jurisdiction_from_country, infer_jurisdiction_from_ticker, load_dotenv_if_present, redact_secrets, safe_float, sanitize_yfinance_info, today_iso, to_serializable, utc_now_iso
from cdr.metrics import (
    calendarize_peer_series,
    compute_annual_anatomy,
    compute_asset_anatomy,
    compute_financial_ratios,
    compute_peer_ratio_benchmarks,
    compute_quarterly_and_ltm,
    compute_trend_diagnostics,
    dedupe_bitemporal_facts,
    derive_standalone_quarters,
    detect_ebit_basis_divergence,
    extract_peer_latest_ratios,
)
from cdr.model import CompanyAnatomy, CompanyIdentity, SectorBlueprint

D = dict[str, Any]
_SAFE, _SRCS = re.compile(r"[^A-Za-z0-9._-]+"), frozenset("sec_xbrl sec_filing yfinance pdf_table registry_api curated_overlay derived".split())
_OV_DIR = ("operating_kpi", "geography", "capital_structure", "operating_org", "governance")
_DEMO_OVERLAY_KINDS = frozenset({"demo", "demo_template", "sample", "example", "illustrative", "template"})
_DEMO_BOOL_KEYS = ("is_demo", "demo", "is_sample", "is_illustrative")
_m = lambda x: x if isinstance(x, Mapping) else {}
_rows = lambda x: [dict(r) for r in (x or []) if isinstance(r, Mapping)]
_slug = lambda s: _SAFE.sub("_", (s or "item").strip()).strip("_") or "item"
_dmp = lambda m: m.model_dump(mode="python")


def _cov(sid, lbl, st, n=0, det="", tier="A_zero_key"): return {"source_id": sid, "label": lbl, "tier": tier, "state": st, "records_count": n, "env_var": None, "detail": redact_secrets(det), "fetched_at": utc_now_iso()}
def _ecov(sid, lbl, ex): return _cov(sid, lbl, "error", 0, redact_secrets(f"{type(ex).__name__}: {ex}"))
def _ucik(r): return ((str(r[0]) if r and r[0] else None), (str(r[1]) if len(r) > 1 and r[1] else None)) if isinstance(r, tuple) else ((str(r) if r else None), None)
def _seq(x): return [x] if isinstance(x, Mapping) else (x if isinstance(x, Sequence) and not isinstance(x, (str, bytes)) else ())
def _mprov(dst, src):
    for k, v in (src.items() if isinstance(src, Mapping) else ((v.get("prov_id"), v) for v in _seq(src) if isinstance(v, Mapping))):
        if isinstance(v, Mapping) and (pid := str(v.get("prov_id") or k or "")): dst[pid] = dict(v) | {"prov_id": pid}
def _ecovs(dst, src): dst.extend(dict(x) for x in _seq(src) if isinstance(x, Mapping) and x.get("source_id"))
def _dcov(its): return list({str(r["source_id"]).strip(): dict(r) for r in its if str(r.get("source_id") or "").strip()}.values())


def _rd_ebit(facts, snap):
    fy = {}
    for f in facts:
        if str(f.get("period_type") or "").upper() == "FY" and (m := str(f.get("metric") or "")) in ("revenue", "rd", "ebit") and (v := safe_float(f.get("value"))) is not None and (m not in fy or str(f.get("period_end") or "") >= fy[m][0]): fy[m] = (str(f.get("period_end") or ""), v)
    rev, rd = (fy["revenue"][1] if "revenue" in fy else safe_float(snap.get("totalRevenue"))), (abs(fy["rd"][1]) if "rd" in fy else None)
    return (rd / rev if rd is not None and rev and rev > 0 else None), (fy["ebit"][1] if "ebit" in fy else safe_float(snap.get("operatingIncome")))

def _dom(facts, prov, pts):
    cnt = Counter(st for f in facts if str(f.get("period_type") or "").upper() in pts and (st := str(_m(prov.get(str(f.get("prov_id") or ""))).get("source_type") or "")) not in ("", "derived"))
    return "none" if not cnt else (cnt.most_common(1)[0][0] if len(cnt) == 1 or cnt.most_common(1)[0][1] >= 0.7 * sum(cnt.values()) else "mixed")

def _eprov(facts, prov, dt):
    st = dt if dt in _SRCS else "curated_overlay"
    for f in facts:
        pid = f.setdefault("prov_id", f"prov:{f.get('metric')}:{f.get('period_type')}:{f.get('period_end')}")
        prov.setdefault(pid, {"prov_id": pid, "source_type": st, "source_id": str(f.get("taxonomy") or st)})

def _fetch_fin(tk, yf_fn, edgar, sdir, light=False):
    facts, prov, cov, sl, sg, sn, en, cik, tit, fam, ccy = [], {}, [], {}, {}, {}, {}, None, None, "NONE", "USD"
    def add(res): facts.extend(_rows(res.get("facts"))); _mprov(prov, res.get("provenance")); _ecovs(cov, res.get("coverage"))
    try:
        yr = _m(yf_fn(tk, include_quarterly=True)); sn = sanitize_yfinance_info(yr.get("snapshot"))
        ccy = str(yr.get("currency") or sn.get("financialCurrency") or sn.get("currency") or "USD").upper(); add(yr)
    except Exception as ex:
        cov.append(_ecov(f"peer:{tk}" if light else "yfinance", "Yahoo Finance", ex))
    if edgar is not None:
        try:
            cik, tit = _ucik(edgar.lookup_cik(tk))
            if cik:
                er = _m(edgar.fetch_company_edgar(tk, cik, sdir, light_peer_mode=light))
                cik, fam, ccy, en = er.get("cik") or cik, str(er.get("sec_form_family") or "NONE"), str(er.get("currency") or ccy).upper(), dict(_m(er.get("entity")))
                add(er); sl.update({str(k): str(v) for k, v in _m(er.get("slice_files")).items()}); sg.update(dict(_m(er.get("signals"))))
        except Exception as ex:
            if not light: cov.append(_ecov("sec_edgar", "SEC EDGAR", ex))
    return facts, prov, cov, sl, sg, sn, en, cik, tit, fam, ccy


def _call_fx_fetcher(
    fx_fn: Callable[..., tuple[dict[str, dict[str, float]], dict[str, Any]]],
    currencies: Sequence[str],
    years: Sequence[str],
    target_currency: str,
    cache: DiskCache,
) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    sig = inspect.signature(fx_fn)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {}
    if "target_currency" in params or has_var_kw:
        kwargs["target_currency"] = target_currency
    if "cache" in params or has_var_kw:
        kwargs["cache"] = cache
    return fx_fn(currencies, years, **kwargs)


def _is_truthy_flag(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes", "y"}
    return False


def _extract_prov_ids(prov_raw: Any) -> set[str]:
    ids: set[str] = set()
    if isinstance(prov_raw, Mapping):
        for k, v in prov_raw.items():
            if isinstance(v, Mapping):
                if pid := str(v.get("prov_id") or k or "").strip():
                    ids.add(pid)
            elif str(k).strip():
                ids.add(str(k).strip())
    elif isinstance(prov_raw, Sequence) and not isinstance(prov_raw, (str, bytes)):
        for v in prov_raw:
            if isinstance(v, Mapping) and (pid := str(v.get("prov_id") or "").strip()):
                ids.add(pid)
    return ids


def _filter_facts_by_cutoff(facts: Sequence[D], cutoff_date: str | None) -> tuple[list[D], int]:
    if not cutoff_date:
        return list(facts), 0
    kept: list[D] = []
    excluded = 0
    for f in facts:
        filed_at = str(f.get("filed_at") or "").strip()
        period_end = str(f.get("period_end") or "").strip()
        filed_ok = (not filed_at) or (filed_at[:10] <= cutoff_date)
        period_ok = (not period_end) or (period_end[:10] <= cutoff_date)
        if filed_ok and period_ok:
            kept.append(f)
        else:
            excluded += 1
    return kept, excluded


def _load_and_validate_overlay(overlay: str | Path | Mapping[str, Any] | None, target_ticker: str) -> D:
    if overlay is None:
        return {}
    raw = dict(overlay) if isinstance(overlay, Mapping) else json.loads(Path(overlay).read_text("utf-8"))
    if not isinstance(raw, Mapping):
        raise ValueError("Overlay must be a JSON object.")
    ov = dict(raw)
    req_tk = target_ticker.strip().upper()
    meta = _m(ov.get("_meta"))
    if any(_is_truthy_flag(ov.get(k)) or _is_truthy_flag(meta.get(k)) for k in _DEMO_BOOL_KEYS):
        raise ValueError(
            f"Refusing demo or illustrative overlay for live ticker {req_tk}. "
            "Copy the template, replace all values with verified filings, and remove demo flags before compiling."
        )
    kind = str(ov.get("overlay_kind") or meta.get("overlay_kind") or "").strip().lower()
    if kind in _DEMO_OVERLAY_KINDS:
        raise ValueError(
            f"Refusing overlay_kind='{kind}' template for live ticker {req_tk}. "
            "Copy the template, populate verified filings, and remove overlay_kind before compiling."
        )

    top_tk = str(ov.get("target_ticker") or "").strip().upper()
    ov_id_map = _m(ov.get("identity"))
    id_tk = str(ov_id_map.get("ticker") or "").strip().upper()
    if not top_tk and not id_tk:
        raise ValueError(
            f"Overlay must declare target_ticker matching requested ticker '{req_tk}'."
        )
    if top_tk and top_tk != req_tk:
        raise ValueError(
            f"Overlay target_ticker '{top_tk}' does not match requested ticker '{req_tk}'."
        )
    if id_tk and id_tk != req_tk:
        raise ValueError(
            f"Overlay identity.ticker '{id_tk}' does not match requested ticker '{req_tk}'."
        )

    if raw_cutoff := str(ov.get("data_cutoff_date") or "").strip():
        try:
            date.fromisoformat(raw_cutoff)
        except ValueError as exc:
            raise ValueError(
                f"Overlay data_cutoff_date '{raw_cutoff}' must be valid ISO YYYY-MM-DD."
            ) from exc

    top_src = str(ov.get("source") or "").strip()
    prov_ids = _extract_prov_ids(ov.get("provenance"))

    if ov.get("facts") is not None:
        raw_facts = ov.get("facts")
        if not isinstance(raw_facts, Sequence) or isinstance(raw_facts, (str, bytes)):
            raise ValueError("Overlay 'facts' must be a list of fact objects.")
        id_ccy = str(ov_id_map.get("financial_currency") or "").strip().upper()
        fact_ccys: set[str] = {id_ccy} if id_ccy else set()
        for idx, item in enumerate(raw_facts):
            if not isinstance(item, Mapping):
                raise ValueError(f"Overlay facts[{idx}] must be an object.")
            f_tk = str(item.get("ticker") or "").strip().upper()
            if f_tk and f_tk != req_tk:
                raise ValueError(
                    f"Overlay facts[{idx}].ticker '{f_tk}' does not match requested ticker '{req_tk}'."
                )
            if f_ccy := str(item.get("currency") or "").strip().upper():
                fact_ccys.add(f_ccy)
                if len(fact_ccys) > 1:
                    raise ValueError(
                        f"Overlay facts[] contain conflicting currencies for {req_tk}: {sorted(fact_ccys)}."
                    )
            f_src = str(item.get("source") or "").strip()
            f_pid = str(item.get("prov_id") or "").strip()
            if not (f_src or top_src or (f_pid and f_pid in prov_ids)):
                raise ValueError(
                    f"Overlay facts[{idx}] ({item.get('metric') or 'unknown'}) for {req_tk} "
                    "must include a non-empty 'source', a 'prov_id' defined in overlay.provenance, or top-level 'source'."
                )

    if ov_aa := _m(ov.get("asset_anatomy")):
        has_breakdowns = any(
            bool(ov_aa.get(k))
            for k in (
                "current_assets_breakdown",
                "inventory_breakdown",
                "ppe_breakdown",
                "non_current_breakdown",
            )
        )
        has_facilities = bool(ov_aa.get("facilities"))
        if has_facilities or has_breakdowns:
            aa_src = str(ov_aa.get("source") or "").strip()
            fac_srcs_ok = (
                has_facilities
                and not has_breakdowns
                and all(
                    isinstance(f, Mapping) and str(f.get("source") or "").strip()
                    for f in ov_aa.get("facilities") or []
                )
            )
            if not (aa_src or fac_srcs_ok):
                raise ValueError(
                    f"Overlay asset_anatomy for {req_tk} must include a non-empty explicit 'source' citation."
                )

    for sec_name in ("capital_plan", "governance", "operating_kpi", "geography", "ownership_graph", "operating_org", "capital_structure"):
        if sec_val := _m(ov.get(sec_name)):
            if not str(sec_val.get("source") or "").strip():
                raise ValueError(
                    f"Overlay {sec_name} for {req_tk} must include a non-empty 'source' citation."
                )

    if ov_segs := ov.get("segments"):
        if not isinstance(ov_segs, Sequence) or isinstance(ov_segs, (str, bytes)):
            raise ValueError("Overlay 'segments' must be a list of segment objects.")
        seg_top_src = str(ov.get("segments_source") or top_src).strip()
        per_seg_src = all(isinstance(s, Mapping) and str(s.get("source") or "").strip() for s in ov_segs)
        if not (seg_top_src or per_seg_src):
            raise ValueError(
                f"Overlay segments for {req_tk} must include per-segment 'source' or top-level 'segments_source'/'source'."
            )

    if ov_comp := _m(ov.get("competition")):
        if not str(ov_comp.get("source") or ov_comp.get("arenas_source") or ov_comp.get("peers_source") or "").strip():
            raise ValueError(
                f"Overlay competition for {req_tk} must include a non-empty 'source' citation."
            )

    assert_no_zone_d(ov, path="overlay")
    return ov


def _merge_asset_anatomy(auto_aa: D | None, ov_aa: Mapping[str, Any] | None) -> D | None:
    if not auto_aa and not ov_aa:
        return None
    merged: D = dict(auto_aa or {})
    if not ov_aa:
        return merged

    list_keys = {
        "current_assets_breakdown",
        "inventory_breakdown",
        "ppe_breakdown",
        "non_current_breakdown",
        "facilities",
    }
    str_keys = {"as_of", "currency", "source"}
    for key, val in ov_aa.items():
        if val is None:
            continue
        if key in list_keys:
            if isinstance(val, list) and val:
                merged[key] = list(val)
        elif key in str_keys:
            if str(val).strip():
                merged[key] = str(val).strip()
        else:
            merged[key] = val
    return merged


def _format_peer_source(ps: Mapping[str, Any], comp_ccy: str) -> str:
    mode = str(ps.get("calendarization_mode") or "direct_fy")
    fx_method = str(ps.get("fx_translation_method") or "")
    if fx_method == "ias21_period_avg":
        return f"calendarized ({mode}, IAS 21->{comp_ccy})"
    if fx_method == "native_unadjusted_fx_unavailable":
        return f"calendarized ({mode}, native FX unavailable)"
    return f"calendarized ({mode})"


def compile_company_anatomy(
    ticker: str,
    *,
    peers: str | Sequence[str] | None = None,
    pdfs: Sequence[str] | None = None,
    overlay: str | Path | Mapping[str, Any] | None = None,
    output_dir: str | Path | None = None,
    cache_dir: str | Path | None = None,
    company_name: str | None = None,
    lei: str | None = None,
    uk_company_number: str | None = None,
    jp_edinet_code: str | None = None,
    jp_sec_code: str | None = None,
    ats_hint: str | None = None,
    github_org: str | None = None,
    status_url: str | None = None,
    comp_currency: str | None = None,
    skip_enrichers: bool = False,
    skip_charts: bool = False,
    no_cache: bool = False,
    prefer_docling: bool = False,
    yf_fetcher: Callable[..., D] | None = None,
    edgar_adapter: Any | None = None,
    pdf_parser_fn: Callable[..., D] | None = None,
    fx_fetcher: Callable[..., tuple[dict[str, dict[str, float]], dict[str, Any]]] | None = None,
    registries_runner: Callable[..., tuple[dict[str, D], list[D], dict[str, D], D | None]] | None = None,
    chart_renderer: Callable[[CompanyAnatomy, Path | str], list[D]] | None = None,
) -> CompanyAnatomy:
    """Compile a validated CompanyAnatomy dossier and write canonical JSON/Markdown outputs."""
    tk = ticker.strip().upper()
    ov: D = _load_and_validate_overlay(overlay, tk)
    cutoff_date = str(ov.get("data_cutoff_date") or "").strip() or None
    retrieval_date = today_iso()
    out = Path(output_dir) if output_dir else Path("research_output") / _slug(tk); out.mkdir(parents=True, exist_ok=True)
    cache = DiskCache(Path(cache_dir) if cache_dir else out / ".cache", read_enabled=not no_cache)
    if yf_fetcher is None: from cdr.adapters.yfinance_adapter import fetch_yfinance_data as yf_fetcher
    if edgar_adapter is None: from cdr.adapters.sec_edgar import EdgarAdapter; edgar_adapter = EdgarAdapter(cache)
    reg_fn = registries_runner or run_registries

    raw_f, prov, cov, slices, ed_sig, snap, ed_ent, cik, title, fam, ccy = _fetch_fin(tk, yf_fetcher, edgar_adapter, out / "evidence" / "slices")
    for idx, src in enumerate(pdfs or (), 1):
        lbl = Path(src).name if "://" not in src else f"pdf_{idx}"; sid = f"pdf:{_slug(lbl)}"
        try:
            pfn = pdf_parser_fn
            if pfn is None: from cdr.adapters.pdf_parser import parse_financial_pdf as pfn
            b4 = len(cov); pr = _m(pfn(src, tk, currency=ccy, max_pages=40, cache=cache, prefer_docling=prefer_docling))
            raw_f.extend(_rows(pr.get("facts"))); _mprov(prov, pr.get("provenance")); _ecovs(cov, pr.get("coverage"))
            if len(cov) == b4: cov.append(_cov(sid, f"PDF ({lbl})", "fetched" if pr.get("facts") else "partial", len(pr.get("facts") or []), f"backend={pr.get('backend', '?')}, p={pr.get('pages_scanned', 0)}, t={pr.get('tables_found', 0)}"))
        except Exception as ex: cov.append(_ecov(sid, f"PDF ({lbl})", ex))

    lreg = infer_jurisdiction_from_ticker(tk); sg, eg = snap.get, ed_ent.get; ctry = sg("country") or eg("country")
    hreg = (infer_jurisdiction_from_country(str(ctry)) if ctry else None) or lreg
    exch = sg("exchange") or eg("exchange") or ((eg("exchanges") or [""])[0] if isinstance(eg("exchanges"), list) else "")
    ids = {"lei": lei, "uk_company_number": uk_company_number, "jp_edinet_code": jp_edinet_code, "jp_sec_code": jp_sec_code}
    ident = CompanyIdentity.model_validate({"ticker": tk, "company_name": str(company_name or eg("name") or sg("longName") or sg("shortName") or title or tk), "exchange": str(exch or ""), "listing_region": lreg, "home_jurisdiction": hreg, "is_adr_or_fpi": bool(fam in ("20-F", "40-F") or (lreg == "US" and hreg not in ("US", "OTHER"))), "sec_cik": cik, "sec_form_family": fam if fam in ("10-K", "20-F", "40-F", "NONE") else "NONE", **ids, "trade_currency": str(sg("currency") or ccy).upper(), "financial_currency": ccy, "sector_raw": sg("sector"), "industry_raw": sg("industry"), "website": sg("website"), "country_raw": ctry, "hq_city": sg("city") or eg("city")})
    rd_r, p_ebit = _rd_ebit(raw_f, snap); cls = lambda r, e: SectorBlueprint.model_validate(classify_company_blueprint(ident.ticker, ident.sector_raw, ident.industry_raw, rd_to_sales=r, operating_income=e)); bp = cls(rd_r, p_ebit)

    regs, og = {}, None
    if not skip_enrichers:
        try:
            rs, rc, rp, gs = reg_fn(ident, bp, cache, **(ids | {"lei": ident.lei, "ats_hint": ats_hint, "github_org": github_org, "status_url": status_url}))
            regs.update(rs or {}); _ecovs(cov, rc); _mprov(prov, rp); og = dict(gs) if gs else None
            if not ident.lei and (gr := _m(regs.get("gleif")).get("records")) and gr[0].get("lei"): ident = ident.model_copy(update={"lei": str(gr[0]["lei"]).strip().upper()})
        except Exception as ex: cov.append(_ecov("registries", "Registries", ex))
    cov.extend(build_static_tier_bc_coverage(ident, bp))

    if overlay is not None:
        if ov_id := _m(ov.get("identity")):
            ident = CompanyIdentity.model_validate(_dmp(ident) | {k: v for k, v in ov_id.items() if v is not None} | {"ticker": ident.ticker})
        _mprov(prov, ov.get("provenance"))
        if ov_f := _rows(ov.get("facts")):
            default_filed_at = cutoff_date or retrieval_date
            ov_n: list[D] = []
            for idx, r in enumerate(ov_f):
                pid = str(r.get("prov_id") or "").strip() or f"prov:overlay:{r.get('metric', 'm')}:{r.get('period_type', 'Q')}:{r.get('period_end', 'na')}:{idx}"
                rec = {
                    "fact_id": f"overlay:{r.get('metric', 'm')}:{r.get('period_type', 'Q')}:{r.get('period_end', 'na')}:{idx}",
                    "currency": ident.financial_currency,
                    "filed_at": default_filed_at,
                } | r | {
                    "ticker": ident.ticker,
                    "taxonomy": "curated_overlay",
                    "prov_id": pid,
                }
                ov_n.append(rec)
                if pid not in prov:
                    prov[pid] = {
                        "prov_id": pid,
                        "source_type": "curated_overlay",
                        "source_id": str(r.get("source") or ov.get("source") or "curated_overlay").strip(),
                    }
            raw_f.extend(ov_n)
        if ov_og := _m(ov.get("ownership_graph")): og = (dict(ov_og) | {"source": ov_og.get("source") or _m(og).get("source", "")}) if ov_og.get("nodes") else (_m(og) | {k: v for k, v in ov_og.items() if v is not None})
        _ecovs(cov, ov.get("coverage"))

    raw_f, facts_excluded_after_cutoff = _filter_facts_by_cutoff(raw_f, cutoff_date)
    if overlay is not None:
        ov_det = "dict" if isinstance(overlay, Mapping) else str(overlay)
        if cutoff_date:
            ov_det += f"; cutoff={cutoff_date}; facts_excluded_after_cutoff={facts_excluded_after_cutoff}"
        cov.append(
            _cov(
                "curated_overlay",
                "Overlay",
                "fetched",
                len(ov.get("facts") or [])
                + sum(
                    1
                    for k in (*_OV_DIR, "segments", "competition", "ownership_graph", "asset_anatomy", "capital_plan")
                    if ov.get(k)
                ),
                ov_det,
                "B_web_fallback",
            )
        )
    if cutoff_date:
        cov.append(
            _cov(
                "cutoff_filter",
                "Point-in-Time Cutoff Filter",
                "fetched",
                len(raw_f),
                f"cutoff={cutoff_date}, facts_excluded_after_cutoff={facts_excluded_after_cutoff}",
                "A_zero_key",
            )
        )

    _eprov(raw_f, prov, "yfinance"); ded, drift = dedupe_bitemporal_facts(raw_f); all_f, dprov = derive_standalone_quarters(ded); _mprov(prov, dprov); drift.extend(_rows(ov.get("drift_events")))
    ann = compute_annual_anatomy(all_f, currency=ident.financial_currency); eff = ann["currency"] if ann["years_count"] > 0 else ident.financial_currency
    if eff != ident.financial_currency: ident = ident.model_copy(update={"financial_currency": eff})
    qtrs, ltm = compute_quarterly_and_ltm(all_f, annual_rows=ann["years"], currency=eff)
    if ebit_drifts := detect_ebit_basis_divergence(ann["years"], qtrs):
        drift.extend(ebit_drifts)
    if ann["years"]: lt = ann["years"][0]; bp = cls(abs(lt["rd"]) / lt["revenue"] if lt.get("rd") is not None and lt.get("revenue") and lt["revenue"] > 0 else rd_r, lt.get("ebit") if lt.get("ebit") is not None else p_ebit)

    auto_aa = (
        compute_asset_anatomy(
            ann["years"],
            currency=eff,
            source=_dom(all_f, prov, {"Q1", "Q2", "Q3", "Q4", "H1", "9M", "INSTANT"}) or _dom(all_f, prov, {"FY", "INSTANT"}),
            quarterly_rows=qtrs,
            facts=all_f,
        )
        if (ann["years"] or qtrs or all_f)
        else None
    )
    asset_anatomy = _merge_asset_anatomy(auto_aa, _m(ov.get("asset_anatomy")) or None)
    financial_ratios = (
        compute_financial_ratios(ann["years"], currency=eff, ltm_summary=ltm, quarterly_rows=qtrs, facts=all_f)
        if (ann["years"] or ltm or qtrs)
        else {}
    )

    comp: D | None = dict(ov["competition"]) if isinstance(ov.get("competition"), Mapping) else None
    raw_p = peers.split(",") if isinstance(peers, str) else list(peers or ())
    if ptks := list(dict.fromkeys(t for x in raw_p if (t := str(x).strip().upper()) and t != ident.ticker)):
        tyrs = [
            str(y)
            for y in (
                sorted({int(str(r["fy_end"])[:4]) for r in ann["years"] if r.get("fy_end")})[-4:]
                or range(date.today().year - 4, date.today().year)
            )
        ]

        fetched_peers: list[D] = []
        for pt in ptks:
            pf, _, pcov, _, _, psn, pen, _, pti, _, pccy = _fetch_fin(
                pt, yf_fetcher, edgar_adapter, out / "evidence" / "peers" / _slug(pt), True
            )
            if not pf:
                det = str(pcov[0].get("detail") or "No facts") if pcov else "No facts"
                st = str(pcov[0].get("state") or "partial") if pcov else "partial"
                cov.append(_cov(f"peer:{pt}", f"Peer ({pt})", st, 0, det))
                continue
            pf, _ = _filter_facts_by_cutoff(pf, cutoff_date)
            pwq, _ = derive_standalone_quarters(dedupe_bitemporal_facts(pf)[0])
            pa = compute_annual_anatomy(pwq, currency=pccy, max_years=8)
            pq, pltm = compute_quarterly_and_ltm(pwq, annual_rows=pa["years"], currency=pa["currency"], max_quarters=12)
            pfr = (
                compute_financial_ratios(pa["years"], currency=pa["currency"], ltm_summary=pltm, quarterly_rows=pq, facts=pwq)
                if (pa["years"] or pltm or pq)
                else {}
            )
            p_ratio_period, p_latest_ratios = extract_peer_latest_ratios(pfr)
            fetched_peers.append(
                {
                    "ticker": pt,
                    "name": str(pen.get("name") or psn.get("longName") or psn.get("shortName") or pti or pt),
                    "currency": pa["currency"],
                    "annual_rows": pa["years"],
                    "quarterly_rows": pq,
                    "years_count": pa["years_count"],
                    "latest_ratio_period": p_ratio_period,
                    "latest_ratios": p_latest_ratios,
                }
            )

        unique_ccys = list(dict.fromkeys([eff, *(p["currency"] for p in fetched_peers)]))
        if comp_currency and str(comp_currency).strip():
            resolved_comp_ccy = str(comp_currency).strip().upper()
        elif len(unique_ccys) > 1:
            resolved_comp_ccy = "USD"
        else:
            resolved_comp_ccy = eff

        rates_by_ccy: dict[str, dict[str, float]] = {}
        ltm_fx_map: dict[str, float | None] = {}
        ltm_fx_as_of = str((ltm or {}).get("as_of") or (qtrs[0].get("period_end") if qtrs else "") or "")
        fx_fn = fx_fetcher or fetch_annual_average_fx_rates
        try:
            rates_by_ccy, fx_meta = _call_fx_fetcher(fx_fn, unique_ccys, tyrs, resolved_comp_ccy, cache)
            fx_count = sum(len(yr_map) for yr_map in rates_by_ccy.values())
            fx_src = str(fx_meta.get("source") or "unknown")
            fx_state = "partial" if fx_src == "unavailable" else "fetched"
            fx_det = (
                f"target={resolved_comp_ccy}, source={fx_src}, "
                f"covered={','.join(fx_meta.get('currencies_covered') or []) or 'none'}"
            )
            if fx_meta.get("missing"):
                fx_det += f", missing={','.join(fx_meta['missing'])}"
            cov.append(_cov("fx_rates", "FX Rates (IAS 21)", fx_state, fx_count, fx_det))
            if fx_fetcher is None:
                for c_code in unique_ccys:
                    if c_code != resolved_comp_ccy and rates_by_ccy.get(c_code):
                        try:
                            ltm_fx_map[c_code] = fetch_rolling_average_fx_rate(
                                c_code,
                                resolved_comp_ccy,
                                as_of_date=ltm_fx_as_of or None,
                                window_days=365,
                                cache=cache,
                            )
                        except Exception:
                            ltm_fx_map[c_code] = None
        except Exception as ex:
            cov.append(_ecov("fx_rates", "FX Rates (IAS 21)", ex))

        ts = calendarize_peer_series(
            ident.ticker,
            ident.company_name,
            True,
            eff,
            ann["years"],
            qtrs,
            tyrs,
            comp_currency=resolved_comp_ccy,
            fx_to_comp=rates_by_ccy.get(eff),
            ltm_fx_to_comp=ltm_fx_map.get(eff),
            ltm_fx_method="ias21_rolling_12m_avg" if ltm_fx_map.get(eff) else "",
        )
        ts["source"] = _format_peer_source(ts, resolved_comp_ccy)
        t_ratio_period, t_latest_ratios = extract_peer_latest_ratios(financial_ratios)
        ts["latest_ratio_period"] = t_ratio_period
        ts["latest_ratios"] = t_latest_ratios
        if t_latest_ratios.get("ccc") is not None:
            ts["ltm_ccc_days"] = round(float(t_latest_ratios["ccc"]), 1)
        if t_latest_ratios.get("capex_pct_revenue") is not None:
            ts["ltm_capex_pct_revenue"] = round(float(t_latest_ratios["capex_pct_revenue"]), 1)
        cp = [ts]

        for fp in fetched_peers:
            p_ccy = fp["currency"]
            ps = calendarize_peer_series(
                fp["ticker"],
                fp["name"],
                False,
                p_ccy,
                fp["annual_rows"],
                fp["quarterly_rows"],
                tyrs,
                comp_currency=resolved_comp_ccy,
                fx_to_comp=rates_by_ccy.get(p_ccy),
                ltm_fx_to_comp=ltm_fx_map.get(p_ccy),
                ltm_fx_method="ias21_rolling_12m_avg" if ltm_fx_map.get(p_ccy) else "",
            )
            md = ps.get("calendarization_mode", "calendarized")
            ps["source"] = _format_peer_source(ps, resolved_comp_ccy)
            ps["latest_ratio_period"] = fp.get("latest_ratio_period", "")
            p_lr = fp.get("latest_ratios") or {}
            ps["latest_ratios"] = p_lr
            if p_lr.get("ccc") is not None:
                ps["ltm_ccc_days"] = round(float(p_lr["ccc"]), 1)
            if p_lr.get("capex_pct_revenue") is not None:
                ps["ltm_capex_pct_revenue"] = round(float(p_lr["capex_pct_revenue"]), 1)
            cp.append(ps)
            fy0_rev = safe_float(fp["annual_rows"][0].get("revenue")) if fp["annual_rows"] else None
            ltm_r = safe_float(ps.get("ltm_revenue"))
            if ps.get("ltm_method") == "four_quarter_sum" and fy0_rev and fy0_rev > 0 and ltm_r and (ltm_r / fy0_rev > 1.5 or ltm_r / fy0_rev < 0.6):
                drift.append(
                    {
                        "drift_type": "ltm_outlier_notice",
                        "period": ps.get("ltm_as_of") or today_iso(),
                        "subject": f"peer:{fp['ticker']}",
                        "detail": (
                            f"{fp['name']} LTM revenue ({ltm_r:,.0f} {p_ccy}) is {ltm_r / fy0_rev:.2f}x latest FY "
                            f"({fy0_rev:,.0f} {p_ccy}); verify whether cyclical surge/trough or cadence shift"
                        ),
                        "prov_id": None,
                    }
                )
            cov.append(
                _cov(
                    f"peer:{fp['ticker']}",
                    f"Peer ({fp['ticker']})",
                    "fetched",
                    len(fp["annual_rows"]) + len(fp["quarterly_rows"]),
                    f"{fp['years_count']}FY+{len(fp['quarterly_rows'])}Q ({md}, {ps['fx_translation_method']})",
                )
            )

        seen = {p["ticker"] for p in cp}
        comp = (comp or {"source": "Symmetric calendarization (IAS 21 FX-normalized)", "arenas": []}) | {
            "peers": cp + [p for p in _rows(_m(comp).get("peers")) if str(p.get("ticker", "")).upper() not in seen]
        }
        comp["source"] = comp.get("source") or "Symmetric calendarization (IAS 21 FX-normalized)"
        comp["peers_source"] = comp.get("peers_source") or f"Calendarized peer filings & IAS 21 ECB/Frankfurter FX ({resolved_comp_ccy} basis)"

    if financial_ratios:
        if comp and comp.get("peers"):
            pb = compute_peer_ratio_benchmarks(
                financial_ratios,
                comp["peers"],
                target_name=ident.company_name,
                sector_family=bp.sector_family,
                drift_events=drift,
            )
            if pb:
                financial_ratios["peer_benchmarks"] = pb
        td = compute_trend_diagnostics(ann["years"], qtrs, ltm, financial_ratios, drift_events=drift)
        if td and (td.get("operating_trends") or td.get("ratio_trends")):
            financial_ratios["trend_diagnostics"] = td

    an = CompanyAnatomy.model_validate(
        to_serializable(
            {
                "schema_version": "2.0",
                "generated_at": utc_now_iso(),
                "data_cutoff_date": cutoff_date or retrieval_date,
                "retrieval_date": retrieval_date,
                "identity": _dmp(ident),
                "blueprint": _dmp(bp),
                "yfinance_snapshot": snap,
                "facts": all_f,
                "provenance": prov,
                "financial_anatomy_source": _dom(all_f, prov, {"FY"}),
                "quarterly_anatomy_source": _dom(all_f, prov, {"Q1", "Q2", "Q3", "Q4", "H1", "9M"}),
                "annual_summary": ann["years"],
                "quarterly_summary": qtrs,
                "ltm_summary": ltm,
                "roic_tree": ann["roic_tree"],
                "qoe": ann["qoe_cash_conversion"],
                "capital_allocation": ann["capital_allocation"],
                "asset_anatomy": asset_anatomy,
                "financial_ratios": financial_ratios,
                "capital_plan": ov.get("capital_plan"),
                "drift_events": drift,
                "segments": ov.get("segments") or [],
                "competition": comp,
                "ownership_graph": og,
                **{k: ov.get(k) for k in _OV_DIR},
                "registries": regs,
                "filing_slices": slices,
                "edgar_signals": ed_sig,
                "charts": [],
                "coverage": _dcov(cov),
            }
        )
    )

    if not skip_charts:
        rnd: list[D] = []
        try:
            rfn = chart_renderer
            if rfn is None: from cdr.charts import render_all_charts as rfn
            rnd = to_serializable(rfn(an, out / "charts") or [])
            ccov = _cov("charts", "Charts", "fetched" if rnd else "partial", len(rnd), f"{len(rnd)} charts")
        except Exception as ex: ccov = _ecov("charts", "Charts", ex)
        an = CompanyAnatomy.model_validate(_dmp(an) | {"charts": rnd, "coverage": _dcov([_dmp(c) for c in an.coverage] + [ccov])})

    cs, i = an.coverage, an.identity
    man = {"schema_version": an.schema_version, "ticker": i.ticker, "company_name": i.company_name, "generated_at": an.generated_at, "data_cutoff_date": an.data_cutoff_date, "retrieval_date": an.retrieval_date, "summary": {"total": len(cs), "by_state": dict(Counter(c.state for c in cs)), "by_tier": dict(Counter(c.tier for c in cs))}, "sources": [c.model_dump(mode="json") for c in cs]}
    atomic_write_json(out / "company_anatomy.json", an.model_dump(mode="json")); atomic_write_json(out / "coverage_manifest.json", man)
    atomic_write_text(out / "financial_anatomy_tables.md", render_financial_tables_markdown(an)); atomic_write_text(out / "collection_brief.md", render_collection_brief(an, out))
    return an


def main(argv: Sequence[str] | None = None) -> int:
    load_dotenv_if_present()
    p = argparse.ArgumentParser(description="Compile v2 company_anatomy.json dossier.")
    p.add_argument("--ticker", required=True); p.add_argument("--peers", default=""); p.add_argument("--pdf", action="append", default=None)
    for f in (
        "--overlay --output-dir --cache-dir --company-name --lei --uk-company-number "
        "--jp-edinet-code --jp-sec-code --ats-hint --github-org --status-url --comp-currency"
    ).split():
        p.add_argument(f, default=None)
    for f in "--skip-enrichers --skip-charts --no-cache --prefer-docling".split(): p.add_argument(f, action="store_true")
    a = p.parse_args(argv); kw = vars(a); tk, pdfs = kw.pop("ticker"), kw.pop("pdf")
    try:
        an = compile_company_anatomy(tk, pdfs=pdfs, **kw)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(f"Compiled {an.identity.ticker} [{len(an.annual_summary)}FY,{len(an.quarterly_summary)}Q,{len(an.facts)}f,{len(an.charts)}c]")
    if not an.annual_summary and not an.quarterly_summary:
        print(f"ERROR: No annual or quarterly financial facts compiled for {an.identity.ticker}.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__": raise SystemExit(main())
