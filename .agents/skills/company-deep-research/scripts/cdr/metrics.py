from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from statistics import median
from typing import Any

from .blueprints import load_taxonomy_map
from .io_utils import safe_float

D, M, F = dict[str, Any], Mapping[str, Any], float | None
_QF = "revenue cost_of_revenue gross_profit rd sga ebit da interest_expense pretax_income tax_provision net_income cfo capex sbc".split()
_BS = (
    "cash cash_equivalents short_term_investments restricted_cash prepaid_assets "
    "ar inventory inventory_raw_materials inventory_wip inventory_finished_goods "
    "ap deferred_revenue current_assets current_liabilities current_debt long_term_debt "
    "total_debt lease_liabilities gross_ppe accumulated_depreciation net_ppe "
    "ppe_land_buildings ppe_machinery_equipment ppe_cip rou_assets long_term_investments "
    "goodwill intangibles total_assets total_liabilities retained_earnings equity"
).split()
_CA = "cfo capex acquisitions dividends_paid buybacks sbc rd".split()
_CORE = ("revenue", "ebit", "net_income")
_AR = tuple(
    dict.fromkeys(
        (
            *_QF,
            "sm",
            "sga",
            "interest_expense",
            "pretax_income",
            "tax_provision",
            "equity_issuance",
            "debt_issuance",
            "debt_repayment",
            "diluted_shares",
            "cash_equivalents",
            "short_term_investments",
            "restricted_cash",
            "prepaid_assets",
            "ar",
            "inventory",
            "inventory_raw_materials",
            "inventory_wip",
            "inventory_finished_goods",
            "ap",
            "deferred_revenue",
            "current_assets",
            "current_liabilities",
            "gross_ppe",
            "accumulated_depreciation",
            "net_ppe",
            "ppe_land_buildings",
            "ppe_machinery_equipment",
            "ppe_cip",
            "rou_assets",
            "long_term_investments",
            "goodwill",
            "intangibles",
            "total_assets",
            "retained_earnings",
            "total_liabilities",
            *_CA[2:5],
            *_BS,
        )
    )
)
_QT, _STUB = frozenset("Q1 Q2 Q3 Q4 Q".split()), {"6M": "H1", "H1": "H1", "9M": "9M"}

def _tax(meta: M | None = None) -> tuple[set[str], set[str]]:
    src = (meta.get("metrics") if isinstance(meta, Mapping) and "metrics" in meta else meta) or load_taxonomy_map().get("metrics", {})
    return ({k for k, v in src.items() if isinstance(v, Mapping) and v.get("kind") == "additive_flow"}, {k for k, v in src.items() if isinstance(v, Mapping) and v.get("sign") == "abs"})
def _pd(v: Any) -> date | None:
    if isinstance(v, date): return v
    try: return date.fromisoformat(str(v).strip()[:10]) if v else None
    except ValueError: return None
def _div(n: F, d: F) -> F: return n / d if n is not None and d is not None and d > 0 else None
def _abs(v: F) -> F: return abs(v) if v is not None else None
def _sub(a: F, b: F) -> F: return a - b if a is not None and b is not None else None
_TRUST = {"curated_overlay": 4, "us-gaap": 3, "ifrs-full": 3, "dei": 3, "pdf_table": 2, "derived": 1, "yfinance": 0, "unknown": 0}
_AUTH_FILING_TAXONOMIES = frozenset({"us-gaap", "ifrs-full", "dei", "pdf_table"})
def _trust(tax: Any) -> int: return _TRUST.get(str(tax or "").strip().lower(), 1)
def _near(pts: Sequence[tuple[date, float] | tuple[date, float, int]], t: date) -> F:
    h = [(-(p[2] if len(p) > 2 else 0), abs((p[0] - t).days), p[1]) for p in pts if abs((p[0] - t).days) <= 10]
    return min(h)[2] if h else None
def _sum_col(rows: Sequence[M], k: str, ab: bool = False) -> F:
    vs = [safe_float(r.get(k)) for r in rows]
    return sum(abs(v) if ab else v for v in vs if v is not None) if vs and None not in vs else None
def _collapse(dates: Sequence[date | tuple[date, int]], lim: int) -> list[date]:
    pts = sorted(((d if isinstance(d, tuple) else (d, 0)) for d in dates), key=lambda x: x[0], reverse=True)
    cls: list[list[tuple[date, int]]] = []
    for dt, tr in pts:
        if cls and abs((cls[-1][-1][0] - dt).days) <= 10: cls[-1].append((dt, tr))
        else: cls.append([(dt, tr)])
    return sorted((max(c, key=lambda x: (x[1], x[0]))[0] for c in cls), reverse=True)[:lim]
def _fact(raw: Any) -> D | None:
    d = dict(raw) if isinstance(raw, Mapping) else (raw.model_dump(mode="python") if callable(getattr(raw, "model_dump", None)) else None)
    if not d: return None
    s = lambda k, dv="": str(d.get(k) or dv).strip()
    m, v, dt, pt = s("metric"), safe_float(d.get("value")), _pd(d.get("period_end")), s("period_type").upper()
    if not m or v is None or dt is None or not pt: return None
    pe, ps, fl = dt.isoformat(), _pd(d.get("period_start")), s("filed_at") or None
    return d | {"metric": m, "value": v, "period_type": pt, "period_end": pe, "period_start": ps.isoformat() if ps else None, "filed_at": fl, "ticker": s("ticker").upper(), "currency": s("currency", "USD").upper(), "unit": s("unit", "raw"), "taxonomy": s("taxonomy", "unknown"), "fact_id": s("fact_id", f"{m}:{pt}:{pe}:{fl or 'na'}"), "prov_id": s("prov_id", f"prov:{m}:{pt}:{pe}")}
def _norm_ccy(facts: Sequence[Any], req: str) -> tuple[list[D], str]:
    ns = [f for x in facts if (f := _fact(x))]
    r, fy = (req or "USD").strip().upper(), any(f["period_type"] == "FY" for f in ns)
    ok = lambda f: not fy or f["period_type"] == "FY"
    ccy = r if any(f["currency"] == r and ok(f) for f in ns) else max(((f["period_end"], f["currency"]) for f in ([f for f in ns if f["metric"] == "revenue" and ok(f)] or ns)), default=("", r))[1]
    return [f for f in ns if f["currency"] == ccy], ccy
def _flow(r: D) -> D:
    rv, eb, ni, cx, da = r.get("revenue"), r.get("ebit"), r.get("net_income"), _abs(r.get("capex")), _abs(r.get("da"))
    gp = r.get("gross_profit") if r.get("gross_profit") is not None else _sub(rv, _abs(r.get("cost_of_revenue")))
    sf = _sub(r.get("cfo"), cx)
    return r | {"gross_profit": gp, "cogs": _sub(rv, gp) if gp is not None else _abs(r.get("cost_of_revenue")), "capex": cx, "ebitda": eb + da if eb is not None and da is not None else None, "gross_margin": _div(gp, rv), "ebit_margin": _div(eb, rv), "net_margin": _div(ni, rv), "statement_fcf": sf, "true_fcf_ex_sbc": _sub(sf, _abs(r.get("sbc")))}
def dedupe_bitemporal_facts(facts: Sequence[Any]) -> tuple[list[D], list[D]]:
    grp: dict[tuple[str, str, str, str, str], list[D]] = defaultdict(list)
    for x in facts:
        if f := _fact(x):
            grp[(f["ticker"], f["currency"], f["metric"], f["period_type"], f["period_end"])].append(f)
    out, dr, fym = [], [], defaultdict(list)
    for k in sorted(grp):
        g = sorted(grp[k], key=lambda x: (_trust(x["taxonomy"]), x["filed_at"] or "", x["taxonomy"] != "unknown"))
        b = dict(g[-1]); bt = _trust(b["taxonomy"])
        auth = [x for x in g if _trust(x["taxonomy"]) >= 2] if bt >= 2 else [x for x in g if _trust(x["taxonomy"]) == bt]
        a = auth[0]; av, bv = a["value"], b["value"]
        b["as_reported_value"], b["is_restated"] = (av if a.get("as_reported_value") is None else a["as_reported_value"]), bool(b.get("is_restated", False))
        if len(auth) >= 2 and abs(bv - av) / max(abs(av), 1.0) > 0.01:
            b["is_restated"] = True
            if b["taxonomy"].lower() == "curated_overlay" and a["taxonomy"].lower() in _AUTH_FILING_TAXONOMIES:
                dr.append({
                    "drift_type": "overlay_override",
                    "period": b["period_end"],
                    "subject": b["metric"],
                    "detail": f"overlay_override: {b['metric']} {b['period_type']} {av:g}->{bv:g} ({a['taxonomy']}->{b['taxonomy']})",
                    "prov_id": b["prov_id"],
                })
            else:
                dr.append({
                    "drift_type": "restatement",
                    "period": b["period_end"],
                    "subject": b["metric"],
                    "detail": f"{b['metric']} {b['period_type']} {av:g}->{bv:g} ({a['taxonomy']}->{b['taxonomy']})",
                    "prov_id": b["prov_id"],
                })
        out.append(b)
        if b["period_type"] == "FY" and b["taxonomy"].lower() not in {"", "unknown", "dei"}:
            fym[(b["ticker"], b["metric"])].append(b)
    for (_, m), its in sorted(fym.items()):
        its.sort(key=lambda x: (x["period_end"], x["currency"]))
        for a, b in zip(its, its[1:]):
            if a["period_end"] != b["period_end"] and (ta := a["taxonomy"].lower()) != (tb := b["taxonomy"].lower()):
                dr.append({"drift_type": "taxonomy_switch", "period": b["period_end"], "subject": m, "detail": f"{m} {ta}->{tb}", "prov_id": b["prov_id"]})
    return out, dr
def derive_standalone_quarters(facts: Sequence[Any], taxonomy_meta: M | None = None) -> tuple[list[D], dict[str, D]]:
    norm, (add, _) = [f for x in facts if (f := _fact(x))], _tax(taxonomy_meta)
    by_m: dict[str, dict[str, list[tuple[date, D]]]] = defaultdict(lambda: defaultdict(list))
    for f in norm:
        if f["metric"] in add and (dt := _pd(f["period_end"])):
            pt = f["period_type"]
            if k := ("Q" if pt in _QT else "6M" if pt in {"6M", "H1"} else pt if pt in {"9M", "FY"} else ""): by_m[f["metric"]][k].append((dt, f))
    drv, prov = [], {}
    for m, bk in sorted(by_m.items()):
        ql = bk["Q"]; hq = lambda t, c: any(abs((d - t).days) <= 10 and q["currency"] == c for d, q in ql)
        def pr(pl, end, b, ss=True):
            sa = _pd(b.get("period_start")) if ss else None
            hs = [(abs((end - d).days - 91), d, x) for d, x in pl if x["currency"] == b["currency"] and 70 <= (end - d).days <= 115 and (not sa or not (sb := _pd(x.get("period_start"))) or abs((sa - sb).days) <= 7)]
            return min(hs)[1:] if hs else None
        def em(pt, end, st, val, b, fm, ins):
            tag, rv = f"{m}:{pt}:{end}:derived", round(val, 6); pid = f"prov:{tag}"
            rec = b | {"fact_id": tag, "value": rv, "period_type": pt, "period_start": st.isoformat(), "period_end": end.isoformat(), "is_restated": False, "as_reported_value": rv, "prov_id": pid}
            prov[pid] = {"prov_id": pid, "source_type": "derived", "source_id": "derive_q", "formula": fm, "input_fact_ids": [x["fact_id"] for x in ins]}
            drv.append(rec); ql.append((end, rec))
        for pt, sk, pk, pl in (("Q2", "6M", "Q", "Q1"), ("Q3", "9M", "6M", "6M"), ("Q4", "FY", "9M", "9M")):
            for end, f in sorted(bk[sk]):
                if not hq(end, f["currency"]) and (h := pr(bk[pk], end, f)): em(pt, end, h[0] + timedelta(days=1), f["value"] - h[1]["value"], f, f"{pt}={f['period_type']}-{pl}", [f, h[1]])
        for end, fy in sorted(bk["FY"]):
            if not hq(end, fy["currency"]) and (h3 := pr(ql, end, fy, False)) and (h2 := pr(ql, h3[0], h3[1], False)) and (h1 := pr(ql, h2[0], h2[1], False)): em("Q4", end, h3[0] + timedelta(days=1), fy["value"] - h1[1]["value"] - h2[1]["value"] - h3[1]["value"], fy, "Q4=FY-(Q1+Q2+Q3)", [fy, h1[1], h2[1], h3[1]])
    return norm + drv, prov

def _agg_capalloc(sub_rows: Sequence[M], abso: set[str]) -> tuple[D, F, F, F, F, F, F, F]:
    ca_m = {k: sum(vs) if (vs := [abs(r[k]) if k in abso else r[k] for r in sub_rows if r[k] is not None]) else None for k in _CA}
    dep_m = sum(ds) if (ds := [ca_m[k] for k in _CA[1:5] if ca_m[k] is not None]) else None
    eq_m = sum(vs) if (vs := [abs(r["equity_issuance"]) for r in sub_rows if r.get("equity_issuance") is not None]) else None
    di_m = sum(vs) if (vs := [abs(r["debt_issuance"]) for r in sub_rows if r.get("debt_issuance") is not None]) else None
    dr_m = sum(vs) if (vs := [abs(r["debt_repayment"]) for r in sub_rows if r.get("debt_repayment") is not None]) else None
    nd_m = (di_m or 0.0) - (dr_m or 0.0) if (di_m is not None or dr_m is not None) else None
    ts_m = (ca_m.get("cfo") or 0.0) + (eq_m or 0.0) + (nd_m or 0.0) if any(x is not None for x in (ca_m.get("cfo"), eq_m, nd_m)) else None
    un_m = _sub(ts_m, dep_m)
    return ca_m, dep_m, eq_m, di_m, dr_m, nd_m, ts_m, un_m


def compute_annual_anatomy(facts: Sequence[Any], currency: str = "USD", max_years: int = 10) -> D:
    sub, ccy = _norm_ccy(facts, currency); _, abso = _tax()
    fyf = [f for f in sub if f["period_type"] in {"FY", "INSTANT"}]
    top = max(((_trust(f["taxonomy"]), f["period_end"], f["taxonomy"].lower()) for f in fyf if f["metric"] == "revenue" and f["period_type"] == "FY"), default=(0, "", ""))[2]
    pk = {(f["metric"], f["period_end"]): f for f in sorted(fyf, key=lambda x: (_trust(x["taxonomy"]), x["taxonomy"].lower() == top, x["filed_at"] or ""))}
    ser, anc = defaultdict(list), []
    for f in pk.values():
        if dt := _pd(f["period_end"]):
            tr = _trust(f["taxonomy"]); ser[f["metric"]].append((dt, f["value"], tr)); (anc.append((dt, tr)) if f["period_type"] == "FY" and f["metric"] in (*_CORE, "cfo") else None)
    if not (dts := _collapse(anc, max_years)): return {"currency": ccy, "years_count": 0, "latest_fy_end": None, "years": [], "summary": {}, "roic_tree": {}, "qoe_cash_conversion": {}, "capital_allocation": {}}
    rows = [_flow({"fy_end": dt.isoformat(), "fy_label": f"FY{dt.year}", **{m: _near(ser[m], dt) for m in _AR}}) for dt in dts]
    rds = [_abs(r["rd"]) for r in rows]
    for i, r in enumerate(rows):
        rv, eb, ni, cg, ta, cl = r["revenue"], r["ebit"], r["net_income"], r["cogs"], r["total_assets"], r["current_liabilities"]
        et = _div(r["tax_provision"], r["pretax_income"])
        if et is None:
            nt, tax_basis = 0.21, "fallback_21pct"
        else:
            nt = min(0.45, max(0.0, et))
            tax_basis = "clamped_0_45pct" if nt != et else "reported_effective_tax"
        oc = 0.02 * rv if rv and rv > 0 else None
        oc_basis = "2pct_revenue_est" if oc is not None else "unavailable"
        ec = max(0.0, r["cash"] - (oc or 0.0)) if r["cash"] is not None else None
        nb = max(0.0, cl - (_abs(r["current_debt"]) or 0.0)) if cl is not None else None
        ic = v if ta is not None and nb is not None and (v := ta - (ec or 0.0) - nb) > 0 else None
        raw_lti = r.get("long_term_investments")
        lti = _abs(raw_lti) or 0.0
        lti_basis = "reported" if raw_lti is not None else "missing_treated_as_zero"
        op_ic = v if (ic is not None and (v := ic - lti) > 0) else ic
        np = eb * (1 - nt) if eb is not None else None; rc = _div(np, ic); op_rc = _div(np, op_ic)
        dso, dio, dpo = (v * 365 if v is not None else None for v in (_div(r["ar"], rv), _div(r["inventory"], cg), _div(r["ap"], cg)))
        urd = rad = None
        if i + 2 < len(rds) and None not in rds[i : i + 3]:
            r0, r1, r2 = rds[i : i + 3]; r3 = rds[i + 3] if i + 3 < len(rds) else None
            urd, ra = r0 + 2 * r1 / 3 + r2 / 3, ((r1 + r2 + r3) if r3 is not None else (r0 + r1 + r2)) / 3
            rad = _div((eb + r0 - ra) * (1 - nt) if eb is not None else None, ic + urd if ic is not None else None)
        pr = rows[i + 1]["revenue"] if i + 1 < len(rows) else None
        avg_ppe = _avg(r["net_ppe"], rows[i + 1]["net_ppe"] if i + 1 < len(rows) else None)
        r |= {
            "rev_growth_yoy": rv / pr - 1 if rv is not None and pr and pr > 0 else None,
            "effective_tax_rate": et,
            "roic_tax_rate_used": nt,
            "roic_tax_rate_basis": tax_basis,
            "operating_cash": oc,
            "operating_cash_assumption": oc_basis,
            "excess_cash": ec,
            "nibcl": nb,
            "invested_capital": ic,
            "operating_invested_capital": op_ic,
            "lt_investments_basis": lti_basis,
            "nopat": np,
            "roic": rc,
            "roic_operating": op_rc,
            "unamortized_rd": urd,
            "roic_intangible_adj": rad,
            "roic_intangible_delta": _sub(rad, rc),
            "dso": dso,
            "dio": dio,
            "dpo": dpo,
            "ccc": dso + (dio or 0) - dpo if dso is not None and dpo is not None else None,
            "ppe_turns": _div(rv, avg_ppe),
            "cfo_to_ebitda": _div(r["cfo"], r["ebitda"]),
            "fcf_to_ni": _div(r["statement_fcf"], ni),
            "true_fcf_to_ni": _div(r["true_fcf_ex_sbc"], ni),
        }
    lat, rcs = rows[0], [v for r in rows if (v := r["roic"]) is not None]
    op_rcs = [v for r in rows if (v := r.get("roic_operating")) is not None]
    roic_assumptions = {
        "operating_cash_rule": "2.0% of revenue heuristic (calculated estimate, not filing-reported)",
        "tax_rate_rule": "Reported effective tax rate clamped to 0%-45%, with 21.0% fallback when unavailable",
        "latest_tax_rate_used": lat.get("roic_tax_rate_used"),
        "latest_tax_rate_basis": lat.get("roic_tax_rate_basis"),
        "fallback_21pct_years": [r["fy_label"] for r in rows if r.get("roic_tax_rate_basis") == "fallback_21pct"],
        "clamped_tax_years": [r["fy_label"] for r in rows if r.get("roic_tax_rate_basis") == "clamped_0_45pct"],
        "missing_lt_investments_years": [r["fy_label"] for r in rows if r.get("lt_investments_basis") == "missing_treated_as_zero"],
    }
    lm = lambda ks: {f"latest_{k}": lat[k] for k in ks.split()}
    cum = lambda a, b: _div(sum(x for x, _ in ps), sum(y for _, y in ps)) if (ps := [(r[a], r[b]) for r in rows if r[a] is not None and r[b] is not None]) else None
    ca, dep, eq_iss, debt_iss, debt_rep, net_debt_fl, tot_src, unalloc = _agg_capalloc(rows, abso)
    oldest_dt = dts[-1]
    prior_cash_cands = [
        (-tr, abs((oldest_dt - dt).days - 365), val)
        for dt, val, tr in ser.get("cash", ())
        if 320 <= (oldest_dt - dt).days <= 410
    ]
    opening_cash_prior = min(prior_cash_cands)[2] if prior_cash_cands else None
    if opening_cash_prior is not None and rows[0].get("cash") is not None:
        cash_chg = _sub(rows[0].get("cash"), opening_cash_prior)
        cash_change_basis = "full_window_with_opening_cash"
        cash_change_years = len(rows)
        cash_recon_flows: D = {
            "interval_years": len(rows),
            "matched_interval_sources": tot_src,
            "matched_interval_deployed": dep,
            "matched_interval_unallocated": unalloc,
        }
    elif len(rows) >= 2:
        cash_chg = _sub(rows[0].get("cash"), rows[-1].get("cash"))
        cash_change_basis = "matched_interval_trimmed_flows"
        cash_change_years = len(rows) - 1
        _, dep_t, _, _, _, _, tot_src_t, unalloc_t = _agg_capalloc(rows[:-1], abso)
        cash_recon_flows = {
            "interval_years": len(rows) - 1,
            "matched_interval_sources": tot_src_t,
            "matched_interval_deployed": dep_t,
            "matched_interval_unallocated": unalloc_t,
        }
    else:
        cash_chg = None
        cash_change_basis = "unavailable"
        cash_change_years = 0
        cash_recon_flows = {}
    ca_lines = (*_CA, "equity_issuance", "debt_issuance", "debt_repayment")
    coverage_counts = {k: sum(1 for r in rows if r.get(k) is not None) for k in ca_lines}
    partial_lines = [k for k, cnt in coverage_counts.items() if 0 < cnt < len(rows)]
    return {
        "currency": ccy,
        "years_count": len(rows),
        "latest_fy_end": lat["fy_end"],
        "years": rows,
        "summary": lm("fy_label fy_end revenue rev_growth_yoy gross_margin ebit_margin net_margin"),
        "roic_tree": {
            "avg_roic": sum(rcs) / len(rcs) if rcs else None,
            "median_roic": float(median(rcs)) if rcs else None,
            "avg_roic_operating": sum(op_rcs) / len(op_rcs) if op_rcs else None,
            "median_roic_operating": float(median(op_rcs)) if op_rcs else None,
            "assumptions": roic_assumptions,
            **lm("roic roic_operating nopat invested_capital operating_invested_capital roic_intangible_adj roic_tax_rate_used roic_tax_rate_basis operating_cash dso dio dpo ccc ppe_turns"),
        },
        "qoe_cash_conversion": {
            **lm("statement_fcf true_fcf_ex_sbc cfo_to_ebitda fcf_to_ni"),
            "cumulative_cfo_to_ebitda": cum("cfo", "ebitda"),
            "cumulative_fcf_to_ni": cum("statement_fcf", "net_income"),
        },
        "capital_allocation": {
            "years_covered": len(rows),
            **ca,
            "equity_issuance": eq_iss,
            "debt_issuance": debt_iss,
            "debt_repayment": debt_rep,
            "net_debt_flow": net_debt_fl,
            "total_sources": tot_src,
            "total_capital_deployed": dep,
            "opening_cash_prior": opening_cash_prior,
            "cash_change": cash_chg,
            "cash_change_basis": cash_change_basis,
            "cash_change_years": cash_change_years,
            "cash_reconciliation_flows": cash_recon_flows,
            "net_investments_and_cash_build": unalloc,
            "coverage_counts": coverage_counts,
            "partial_lines": partial_lines,
            **{f"{k.split('_')[0]}_pct": _div(ca[k] or 0, dep) for k in _CA[1:5]},
        },
    }

def _bs(bs: dict[str, list[Any]], dt: date) -> dict[str, F]:
    s = {m: _near(bs.get(m, []), dt) for m in _BS}; cd, ltd, td = _abs(s["current_debt"]), _abs(s["long_term_debt"]), _abs(s["total_debt"])
    td = td if td is not None else ((cd or 0) + (ltd or 0) if cd is not None or ltd is not None else None)
    return s | {"current_debt": cd, "long_term_debt": ltd, "total_debt": td, "net_cash": _sub(s["cash"], td)}
def _is_4q(rows: Sequence[M]) -> bool:
    dts = [dt for r in rows if (dt := _pd(r.get("period_end"))) is not None]
    return len(rows) == 4 and len(dts) == 4 and all(70 <= (dts[i] - dts[i + 1]).days <= 115 for i in range(3)) and 250 <= (dts[0] - dts[3]).days <= 385
def _ql(facts: Sequence[Any], ann: Sequence[M], ccy_req: str, max_q: int, q_ov: Sequence[M] | None = None) -> tuple[list[D], D | None]:
    sub, ccy = _norm_ccy(facts, ccy_req); add, abso = _tax()
    qs, bs, fym, stm, anc = defaultdict(list), defaultdict(list), defaultdict(dict), defaultdict(dict), []
    for r in ann:
        if dt := _pd(r.get("fy_end")): fym[dt].update({m: v for m in add if (v := safe_float(r.get(m))) is not None})
    for f in sub:
        if (dt := _pd(f["period_end"])) is None: continue
        pt, m, v, tr = f["period_type"], f["metric"], f["value"], _trust(f["taxonomy"])
        if pt in _QT: qs[m].append((dt, v, tr)); (anc.append((dt, tr)) if m in (*_CORE, "cfo") else None)
        if pt == "INSTANT" or m in _BS: bs[m].append((dt, v, tr))
        if pt == "FY" and m in add: fym[dt].setdefault(m, v)
        elif pt in _STUB and m in add: stm[(_STUB[pt], dt)][m] = v
    qr = list(q_ov) if q_ov is not None else [_flow({"period_end": dt.isoformat(), "period_label": f"Q{(dt.month - 1) // 3 + 1} {dt.year}", "rev_growth_yoy": None, "rev_growth_qoq": None, **{m: _near(qs.get(m, []), dt) for m in _QF}, **_bs(bs, dt)}) for dt in _collapse(anc, max_q)]
    if q_ov is None:
        for i, r in enumerate(qr):
            if (dt := _pd(r["period_end"])) and (rv := r["revenue"]) is not None:
                ps = [((dt - pdt).days, rv / p["revenue"] - 1) for p in qr[i + 1:] if (pdt := _pd(p["period_end"])) and p["revenue"] and p["revenue"] > 0]
                r["rev_growth_qoq"], r["rev_growth_yoy"] = next((g for d, g in ps if 70 <= d <= 115), None), next((g for d, g in ps if 340 <= d <= 390), None)
    fys, val, ok = sorted(fym, reverse=True), (lambda d, m: abs(d[m]) if m in abso else d[m]), (lambda d: any(d[k] is not None for k in _CORE))
    stub_cand: tuple[date, D] | None = None
    stub_fl_any: tuple[date, str, D] | None = None
    for cls, cur in sorted(stm, key=lambda x: x[1], reverse=True):
        if (fys and cur <= fys[0]) or not (ps := [p for pc, p in stm if pc == cls and 340 <= (cur - p).days <= 390]): continue
        prv = min(ps, key=lambda d: abs((cur - d).days - 365))
        if not (ms := [fd for fd in fys if prv < fd < cur]): continue
        fv, cv, pv = fym[ms[0]], stm[(cls, cur)], stm[(cls, prv)]
        fl = {m: val(fv, m) + val(cv, m) - val(pv, m) if m in fv and m in cv and m in pv else None for m in _QF}
        fm_txt = f"LTM({cur})=FY({ms[0]})+{cls}({cur})-{cls}({prv})"
        if any(v is not None for v in fl.values()) and stub_fl_any is None:
            stub_fl_any = (cur, fm_txt, fl)
        if ok(fl) and stub_cand is None:
            stub_cand = (cur, _flow({"ltm_method": "stub_fy_plus_ytd_minus_pytd", "as_of": cur.isoformat(), "currency": ccy, "stub_period": cls, "provenance_formula": fm_txt, **fl, **_bs(bs, cur)}))

    q4_cand: tuple[date, D] | None = None
    t4 = qr[:4]
    if _is_4q(t4) and ok(fl := {m: _sum_col(t4, m, m in abso) for m in _QF}):
        p = [r["period_end"] for r in t4]
        q4_dt = _pd(p[0])
        bs_src = next((r for r in qr if safe_float(r.get("cash")) is not None or safe_float(r.get("total_debt")) is not None), t4[0])
        bs_dict = {k: safe_float(bs_src.get(k)) for k in (*_BS, "net_cash")}
        bs_as_of = str(bs_src.get("period_end") or p[0])
        supp_keys: list[str] = []
        prov_f = "LTM=" + "+".join(p)
        if stub_fl_any is not None:
            st_dt, st_fm, st_fl = stub_fl_any
            for mk, mv in st_fl.items():
                if fl.get(mk) is None and mv is not None:
                    fl[mk] = mv
                    supp_keys.append(mk)
            if supp_keys:
                prov_f += f"; stub({','.join(supp_keys)}):{st_fm}"
        if q4_dt is not None:
            q4_cand = (
                q4_dt,
                _flow(
                    {
                        "ltm_method": "four_quarter_sum",
                        "as_of": p[0],
                        "bs_as_of": bs_as_of,
                        "currency": ccy,
                        "periods": p,
                        "provenance_formula": prov_f,
                        **({"stub_supplemented_metrics": supp_keys, "stub_supplement_as_of": stub_fl_any[0].isoformat()} if supp_keys and stub_fl_any else {}),
                        **fl,
                        **bs_dict,
                    }
                ),
            )

    if stub_cand and q4_cand:
        return qr, (q4_cand[1] if q4_cand[0] > stub_cand[0] else stub_cand[1])
    if stub_cand:
        return qr, stub_cand[1]
    if q4_cand:
        return qr, q4_cand[1]
    return qr, None


def detect_ebit_basis_divergence(annual_rows: Sequence[M], quarterly_rows: Sequence[M], threshold: float = 0.15) -> list[D]:
    """Detect >15% divergence between audited FY EBIT and the sum of 4 standalone quarters for that same FY."""
    drifts: list[D] = []
    q_chrono = sorted(
        ((dt, r) for r in quarterly_rows if (dt := _pd(r.get("period_end"))) is not None),
        key=lambda x: x[0],
        reverse=True,
    )
    for ar in annual_rows:
        fy_dt = _pd(ar.get("fy_end"))
        fy_eb = safe_float(ar.get("ebit"))
        if fy_dt is None or fy_eb is None or abs(fy_eb) < 1.0:
            continue
        start_idx = next((i for i, (dt, _) in enumerate(q_chrono) if abs((dt - fy_dt).days) <= 10), None)
        if start_idx is None or start_idx + 4 > len(q_chrono):
            continue
        window = [r for _, r in q_chrono[start_idx : start_idx + 4]]
        if not _is_4q(window):
            continue
        q_sum = _sum_col(window, "ebit")
        if q_sum is None:
            continue
        rel_diff = abs(q_sum - fy_eb) / max(abs(fy_eb), 1.0)
        if rel_diff > threshold:
            drifts.append(
                {
                    "drift_type": "ebit_basis_divergence",
                    "period": fy_dt.isoformat(),
                    "subject": "ebit",
                    "detail": (
                        f"4Q standalone EBIT sum ({q_sum:,.0f}) diverges {rel_diff * 100:.1f}% from "
                        f"annual FY EBIT ({fy_eb:,.0f}) for {ar.get('fy_label') or fy_dt.isoformat()}; "
                        "verify whether quarterly series includes FVTPL/non-operating marks excluded from normalized annual EBIT"
                    ),
                    "prov_id": None,
                }
            )
    return drifts
def compute_ltm_stub_normalized(facts: Sequence[Any], annual_rows: Sequence[M] = (), quarterly_rows: Sequence[M] = (), currency: str = "USD") -> D | None: return _ql(facts, annual_rows, currency, 12, quarterly_rows or None)[1]
def compute_quarterly_and_ltm(facts: Sequence[Any], annual_rows: Sequence[M] = (), currency: str = "USD", max_quarters: int = 12) -> tuple[list[D], D | None]: return _ql(facts, annual_rows, currency, max_quarters)
def _same_ccy(ccy_a: str, ccy_b: str) -> bool:
    alias = {"RMB": "CNY"}
    a = (ccy_a or "USD").strip().upper()
    b = (ccy_b or "USD").strip().upper()
    return alias.get(a, a) == alias.get(b, b)


def calendarize_peer_series(
    ticker: str,
    name: str,
    is_target: bool,
    currency: str,
    annual_rows: Sequence[M],
    quarterly_rows: Sequence[M],
    target_years: Sequence[str | int],
    comp_currency: str | None = None,
    fx_to_comp: Mapping[str, float] | None = None,
    ltm_fx_to_comp: float | None = None,
    ltm_fx_method: str = "",
) -> D:
    srt = lambda rs, k: sorted(((dt, r) for r in rs if (dt := _pd(r.get(k)))), key=lambda x: x[0], reverse=True)
    fys, qs = srt(annual_rows, "fy_end"), srt(quarterly_rows, "period_end")
    fm, fy = (fys[0][0].month if fys else 12), {dt.year: r for dt, r in reversed(fys)}
    w, g, pct = fm / 12, (lambda r, k: safe_float(r.get(k)) if r else None), (lambda v: round(v * 100, 2) if v is not None else None)
    bl = lambda a, b: w * a + (1 - w) * b if a is not None and b is not None else (a if a is not None else b)
    ext = lambda r: (rv := g(r, "revenue"), gp := g(r, "gross_profit"), eb := g(r, "ebit"), gm if (gm := g(r, "gross_margin")) is not None else _div(gp, rv), em if (em := g(r, "ebit_margin")) is not None else _div(eb, rv), g(r, "roic"))
    p4, mrg, rows = (lambda r: (a := ext(r)) and (a[0], a[3], a[4], a[5])), (lambda x, y, m1, m2, rv: _div(bl(x, y), rv) if x is not None and y is not None else bl(m1, m2)), []
    for cy in (int(str(y).strip()) for y in target_years):
        f1, f2, vals, mode = fy.get(cy), fy.get(cy + 1), (None,) * 4, "missing"
        if fm in (12, 1):
            if hit := fy.get(cy if fm == 12 else cy + 1):
                vals, mode = p4(hit), "direct_fy"
        elif _is_4q(qcy := [r for dt, r in qs if (dt - timedelta(days=45)).year == cy]) and (qr := _sum_col(qcy, "revenue")) is not None:
            vals, mode = (qr, _div(_sum_col(qcy, "gross_profit"), qr), _div(_sum_col(qcy, "ebit"), qr), bl(g(f1, "roic"), g(f2, "roic"))), "exact_4q_sum"
        elif f1 and f2:
            a, b = ext(f1), ext(f2)
            rv = w * a[0] + (1 - w) * b[0] if a[0] is not None and b[0] is not None else None
            vals, mode = (rv, mrg(a[1], b[1], a[3], b[3], rv), mrg(a[2], b[2], a[4], b[4], rv), bl(a[5], b[5])), "pro_rata_weighted"
        elif cl := (f1 if fm >= 6 else f2) or f1 or f2:
            vals, mode = p4(cl), "closest_fy_fallback"
        rows.append((str(cy), *vals, mode))

    ys, revs, gms, ems, rcs, mds = zip(*rows) if rows else ((),) * 6
    ccy = (currency or "USD").strip().upper() or "USD"
    comp_ccy = comp_currency.strip().upper() if comp_currency and str(comp_currency).strip() else None

    base_native = next((v for v in revs if v is not None and v > 0), None)
    indexed_native = [
        round(v / base_native * 100.0, 2) if base_native and v is not None else None
        for v in revs
    ]

    t4 = [r for _, r in qs[:4]]
    ltm_method = ""
    ltm_as_of = ""
    if _is_4q(t4) and (qr := _sum_col(t4, "revenue")) is not None:
        lr, le = qr, pct(_div(_sum_col(t4, "ebit"), qr))
        ltm_method = "four_quarter_sum"
        ltm_as_of = str(t4[0].get("period_end") or "")
    elif fys:
        a0 = ext(fys[0][1])
        lr, le = a0[0], pct(a0[4])
        ltm_method = "fy_fallback"
        ltm_as_of = str(fys[0][1].get("fy_end") or "")
    else:
        lr = le = None

    ltm_ccc = g(fys[0][1], "ccc") if fys else None
    ltm_capex_pct = _pct_of(_abs(g(fys[0][1], "capex")), g(fys[0][1], "revenue")) if fys else None
    ltm_idx_native = round(lr / base_native * 100.0, 2) if base_native and lr is not None and ltm_method == "four_quarter_sum" else None
    ltm_idx_comp: F = None
    eff_ltm_fx: F = None
    eff_ltm_fx_method = ""

    if comp_ccy is None:
        comparison_currency: str | None = None
        fx_method = "native_unadjusted"
        indexed_rev = list(indexed_native)
        fx_rates_used: dict[str, float] = {}
        ltm_rev_comp: F = None
        ltm_idx_comp = ltm_idx_native
    elif _same_ccy(comp_ccy, ccy):
        comparison_currency = ccy
        fx_method = "native_same_ccy"
        indexed_rev = list(indexed_native)
        fx_rates_used = {y: 1.0 for y in ys}
        ltm_rev_comp = lr
        eff_ltm_fx = 1.0
        eff_ltm_fx_method = "native_same_ccy"
        ltm_idx_comp = ltm_idx_native
    else:
        fx_map = {
            str(k).strip(): val
            for k, v in (fx_to_comp or {}).items()
            if (val := safe_float(v)) is not None and val > 0
        }
        tr_revs = [
            v * fx_map[y] if v is not None and y in fx_map else None
            for y, v in zip(ys, revs)
        ]
        base_tr = next((v for v in tr_revs if v is not None and v > 0), None)
        if base_tr is not None:
            indexed_rev = [
                round(v / base_tr * 100.0, 2) if v is not None else None
                for v in tr_revs
            ]
            comparison_currency = comp_ccy
            fx_method = "ias21_period_avg"
            fx_rates_used = {y: round(fx_map[y], 6) for y in ys if y in fx_map}
            ltm_fx = safe_float(ltm_fx_to_comp)
            if ltm_fx is not None and ltm_fx > 0:
                raw_ltm_fx: F = ltm_fx
                eff_ltm_fx = round(ltm_fx, 6)
                eff_ltm_fx_method = ltm_fx_method or "ias21_rolling_12m_avg"
            else:
                fb_fx = next((fx_map[y] for y in reversed(ys) if y in fx_map), None)
                raw_ltm_fx = fb_fx
                eff_ltm_fx = round(fb_fx, 6) if fb_fx is not None else None
                eff_ltm_fx_method = "latest_annual_avg_fallback" if eff_ltm_fx is not None else ""
            ltm_rev_comp = lr * raw_ltm_fx if lr is not None and raw_ltm_fx is not None else None
            if ltm_rev_comp is not None and ltm_method == "four_quarter_sum":
                ltm_idx_comp = round(ltm_rev_comp / base_tr * 100.0, 2)
        else:
            indexed_rev = list(indexed_native)
            comparison_currency = ccy
            fx_method = "native_unadjusted_fx_unavailable"
            fx_rates_used = {}
            ltm_rev_comp = None
            ltm_idx_comp = ltm_idx_native

    nz = [m for m in mds if m != "missing"]
    return {
        "ticker": ticker.strip().upper(),
        "name": name,
        "is_target": bool(is_target),
        "currency": ccy,
        "comparison_currency": comparison_currency,
        "fx_translation_method": fx_method,
        "fy_end_month": fm,
        "periods": list(ys),
        "indexed_revenue": indexed_rev,
        "indexed_revenue_native": indexed_native,
        "fx_rates_used": fx_rates_used,
        "gross_margin_pct": [pct(v) for v in gms],
        "ebit_margin_pct": [pct(v) for v in ems],
        "roic_pct": [pct(v) for v in rcs],
        "ltm_revenue": lr,
        "ltm_revenue_comp_ccy": ltm_rev_comp,
        "ltm_ebit_margin_pct": le,
        "ltm_method": ltm_method,
        "ltm_as_of": ltm_as_of,
        "ltm_indexed_revenue": ltm_idx_comp,
        "ltm_indexed_revenue_native": ltm_idx_native,
        "ltm_fx_rate_used": eff_ltm_fx,
        "ltm_fx_method": eff_ltm_fx_method,
        "ltm_ccc_days": round(ltm_ccc, 1) if ltm_ccc is not None else None,
        "ltm_capex_pct_revenue": ltm_capex_pct,
        "source": "calendarized",
        "calendarization_mode": nz[0] if len(set(nz)) == 1 else ("mixed" if nz else "missing"),
        "calendarization_modes": dict(zip(ys, mds)),
    }


def _avg(cur_v: F, prv_v: F) -> F:
    if cur_v is not None and prv_v is not None:
        return (cur_v + prv_v) / 2.0
    return cur_v


def _yoy_pct(cur_v: F, prv_v: F) -> F:
    if cur_v is not None and prv_v is not None and prv_v > 0:
        return round((cur_v / prv_v - 1.0) * 100.0, 2)
    return None


def _pct_of(part: F, total: F) -> F:
    if part is not None and total is not None and total > 0:
        return round(part / total * 100.0, 2)
    return None


def _asset_item(
    category: str,
    name: str,
    amount: float,
    total_assets: F,
    prior_amount: F = None,
    note: str = "",
) -> D:
    return {
        "category": category,
        "name": name,
        "carrying_amount": float(amount),
        "pct_of_total_assets": _pct_of(amount, total_assets),
        "yoy_pct": _yoy_pct(amount, prior_amount),
        "note": note,
        "prov_id": None,
    }


def _extract_latest_bs_snapshots(
    facts: Sequence[Any],
    annual_rows: Sequence[M],
    quarterly_rows: Sequence[M],
    currency: str,
) -> tuple[D | None, D | None, str, bool]:
    """Return (latest_bs_row, prior_yoy_bs_row, bs_date_iso, is_interim) preferring newest quarterly/interim BS."""
    sub, _ = _norm_ccy(facts, currency) if facts else ([], currency)
    bs_pts: dict[str, list[tuple[date, float, int]]] = defaultdict(list)
    anc: list[tuple[date, int]] = []
    bs_set = set(_BS)
    for f in sub:
        if (dt := _pd(f["period_end"])) is None:
            continue
        if f["period_type"] == "INSTANT" or f["metric"] in bs_set:
            tr = _trust(f["taxonomy"])
            bs_pts[f["metric"]].append((dt, f["value"], tr))
            if f["metric"] in {"total_assets", "current_assets", "cash", "equity"}:
                anc.append((dt, tr))

    snaps: dict[date, D] = {}
    for dt in _collapse(anc, 20):
        row = _bs(bs_pts, dt)
        if any(row.get(k) is not None for k in ("total_assets", "current_assets", "cash")):
            row["period_end"] = dt.isoformat()
            snaps[dt] = row

    for r in quarterly_rows:
        if (dt := _pd(r.get("period_end"))) and any(safe_float(r.get(k)) is not None for k in ("total_assets", "current_assets")):
            if all(abs((dt - k).days) > 10 for k in snaps):
                snaps[dt] = dict(r)
    for r in annual_rows:
        if (dt := _pd(r.get("fy_end"))) and any(safe_float(r.get(k)) is not None for k in ("total_assets", "current_assets", "cash")):
            hit = next((k for k in snaps if abs((dt - k).days) <= 10), None)
            if hit is None:
                snaps[dt] = dict(r)
            else:
                for k, v in r.items():
                    if snaps[hit].get(k) is None and v is not None:
                        snaps[hit][k] = v

    if not snaps:
        if not annual_rows:
            return None, None, "", False
        cur = dict(annual_rows[0])
        prv = dict(annual_rows[1]) if len(annual_rows) > 1 else None
        return cur, prv, str(cur.get("fy_end") or cur.get("fy_label") or ""), False

    ordered = sorted(snaps.keys(), reverse=True)
    lat_dt = ordered[0]
    lat_fy_dt = _pd(annual_rows[0].get("fy_end")) if annual_rows else None
    is_interim = bool(lat_fy_dt is not None and (lat_dt - lat_fy_dt).days > 15)

    # Prefer ~1-year-prior balance sheet for YoY comparisons, else latest earlier snapshot.
    yoy_cands = [(abs((lat_dt - d).days - 365), d) for d in ordered[1:] if 320 <= (lat_dt - d).days <= 410]
    prv_dt = min(yoy_cands)[1] if yoy_cands else (ordered[1] if len(ordered) > 1 else None)
    cur_row = dict(snaps[lat_dt])
    # Carry latest annual D&A only for remaining useful-life estimate when interim D&A is absent.
    if cur_row.get("da") is None and annual_rows:
        cur_row["_fallback_da"] = safe_float(annual_rows[0].get("da"))
    prv_row = dict(snaps[prv_dt]) if prv_dt is not None else None
    return cur_row, prv_row, lat_dt.isoformat(), is_interim


def compute_asset_anatomy(
    annual_rows: Sequence[M],
    currency: str = "USD",
    source: str = "",
    *,
    quarterly_rows: Sequence[M] = (),
    facts: Sequence[Any] = (),
) -> D:
    """Disaggregate latest balance sheet (preferring newest quarterly/interim BS) into Current Assets, Inventory, PP&E, and Non-Current Assets."""
    ccy = (currency or "USD").strip().upper() or "USD"
    cur_opt, prv_opt, as_of, is_interim = _extract_latest_bs_snapshots(facts, annual_rows, quarterly_rows, ccy)
    if not cur_opt:
        return {
            "as_of": "",
            "currency": ccy,
            "source": source,
            "total_assets": None,
            "current_assets_total": None,
            "non_current_assets_total": None,
            "gross_ppe": None,
            "accumulated_depreciation": None,
            "net_ppe": None,
            "ppe_depreciated_pct": None,
            "cip_pct_of_gross_ppe": None,
            "estimated_remaining_life_yrs": None,
            "current_assets_breakdown": [],
            "inventory_breakdown": [],
            "ppe_breakdown": [],
            "non_current_breakdown": [],
            "facilities": [],
        }

    cur = cur_opt
    prv = prv_opt or {}
    g = lambda row, k: safe_float(row.get(k)) if row else None
    eff_source = f"{source} (Latest Interim BS)" if (is_interim and source and "interim" not in source.lower()) else source

    total_assets = g(cur, "total_assets")
    current_assets_total = g(cur, "current_assets")
    non_current_assets_total = (
        total_assets - current_assets_total
        if total_assets is not None and current_assets_total is not None and total_assets >= current_assets_total
        else None
    )

    gross_ppe = g(cur, "gross_ppe")
    accum_dep = _abs(g(cur, "accumulated_depreciation"))
    net_ppe = g(cur, "net_ppe")
    if gross_ppe is None and net_ppe is not None and accum_dep is not None and net_ppe >= 0 and accum_dep > 0:
        gross_ppe = net_ppe + accum_dep
    if net_ppe is None and gross_ppe is not None and accum_dep is not None and gross_ppe >= accum_dep:
        net_ppe = gross_ppe - accum_dep

    cip = g(cur, "ppe_cip")
    da = _abs(g(cur, "da") or g(cur, "_fallback_da"))
    ppe_dep_pct = _pct_of(accum_dep, gross_ppe)
    cip_pct = _pct_of(cip, gross_ppe)
    est_life = round(net_ppe / da, 2) if net_ppe is not None and da is not None and da > 0 else None

    # 1. Current Assets Breakdown
    ca_items: list[D] = []
    cash_eq = g(cur, "cash_equivalents")
    sti = g(cur, "short_term_investments")
    cash_tot = g(cur, "cash")
    if cash_eq is not None and cash_eq > 0:
        ca_items.append(
            _asset_item("current_asset", "Cash & Cash Equivalents", cash_eq, total_assets, g(prv, "cash_equivalents"))
        )
        if sti is not None and sti > 0:
            ca_items.append(
                _asset_item("current_asset", "Short-Term Investments", sti, total_assets, g(prv, "short_term_investments"))
            )
    elif cash_tot is not None and cash_tot > 0:
        note = "Includes short-term investments" if (sti is not None and sti > 0) else ""
        ca_items.append(
            _asset_item("current_asset", "Cash & Short-Term Investments", cash_tot, total_assets, g(prv, "cash"), note)
        )

    for key, label in (
        ("restricted_cash", "Restricted Cash"),
        ("ar", "Accounts Receivable"),
        ("inventory", "Inventory"),
        ("prepaid_assets", "Prepaid & Other Current Assets"),
    ):
        val = g(cur, key)
        if val is not None and val > 0:
            ca_items.append(_asset_item("current_asset", label, val, total_assets, g(prv, key)))

    if current_assets_total is not None and current_assets_total > 0:
        listed_ca = sum(item["carrying_amount"] for item in ca_items)
        residual_ca = current_assets_total - listed_ca
        if residual_ca > current_assets_total * 0.01:
            ca_items.append(
                _asset_item(
                    "current_asset",
                    "Other Current Assets",
                    round(residual_ca, 4),
                    total_assets,
                    None,
                    "Residual Current Assets",
                )
            )

    # 2. Inventory Tiers Breakdown (reconciling gross tiers to net carrying inventory)
    inv_items: list[D] = []
    inv_total = g(cur, "inventory")
    for key, label in (
        ("inventory_raw_materials", "Raw Materials"),
        ("inventory_wip", "Work in Process"),
        ("inventory_finished_goods", "Finished Goods"),
    ):
        val = g(cur, key)
        if val is not None and val > 0:
            inv_note = f"{val / inv_total * 100.0:.1f}% of net inventory" if inv_total and inv_total > 0 else ""
            inv_items.append(_asset_item("inventory_tier", label, val, total_assets, g(prv, key), inv_note))
    if inv_items and inv_total is not None and inv_total > 0:
        gross_tiers = sum(item["carrying_amount"] for item in inv_items)
        allowance = gross_tiers - inv_total
        if allowance > inv_total * 0.005:
            prov_rate = allowance / gross_tiers * 100.0 if gross_tiers > 0 else 0.0
            inv_items.append(
                _asset_item(
                    "inventory_tier",
                    "Less: Inventory Valuation Allowance",
                    -round(allowance, 4),
                    total_assets,
                    None,
                    f"{prov_rate:.1f}% gross write-down reserve reconciling tiers to net inventory",
                )
            )

    # 3. PP&E Classes Breakdown
    ppe_items: list[D] = []
    for key, label in (
        ("ppe_land_buildings", "Land & Buildings"),
        ("ppe_machinery_equipment", "Machinery & Equipment"),
        ("ppe_cip", "Construction in Progress"),
    ):
        val = g(cur, key)
        if val is not None and val > 0:
            ppe_note = f"{val / gross_ppe * 100.0:.1f}% of gross PP&E" if gross_ppe and gross_ppe > 0 else ""
            ppe_items.append(_asset_item("ppe_class", label, val, total_assets, g(prv, key), ppe_note))

    if ppe_items:
        if gross_ppe is not None and gross_ppe > 0:
            listed_ppe = sum(item["carrying_amount"] for item in ppe_items)
            residual_ppe = gross_ppe - listed_ppe
            if residual_ppe > gross_ppe * 0.01:
                ppe_items.append(
                    _asset_item(
                        "ppe_class",
                        "Other PP&E",
                        round(residual_ppe, 4),
                        total_assets,
                        None,
                        "Residual Gross PP&E",
                    )
                )
    elif net_ppe is not None and net_ppe > 0:
        ppe_items.append(
            _asset_item(
                "ppe_class",
                "Net PP&E",
                net_ppe,
                total_assets,
                g(prv, "net_ppe"),
                "Gross class split unavailable",
            )
        )

    # 4. Non-Current Assets Breakdown
    nca_items: list[D] = []
    if net_ppe is not None and net_ppe > 0:
        nca_items.append(_asset_item("non_current_asset", "Net PP&E", net_ppe, total_assets, g(prv, "net_ppe")))
    for key, label in (
        ("rou_assets", "Right-of-Use Lease Assets"),
        ("long_term_investments", "Long-Term & Strategic Investments"),
        ("goodwill", "Goodwill"),
        ("intangibles", "Other Intangible Assets"),
    ):
        val = g(cur, key)
        if val is not None and val > 0:
            nca_items.append(_asset_item("non_current_asset", label, val, total_assets, g(prv, key)))

    if non_current_assets_total is not None and non_current_assets_total > 0:
        listed_nca = sum(item["carrying_amount"] for item in nca_items)
        residual_nca = non_current_assets_total - listed_nca
        if residual_nca > non_current_assets_total * 0.01:
            nca_items.append(
                _asset_item(
                    "non_current_asset",
                    "Other Non-Current Assets",
                    round(residual_nca, 4),
                    total_assets,
                    None,
                    "Residual Non-Current Assets",
                )
            )

    return {
        "as_of": as_of,
        "currency": ccy,
        "source": eff_source,
        "total_assets": total_assets,
        "current_assets_total": current_assets_total,
        "non_current_assets_total": non_current_assets_total,
        "gross_ppe": gross_ppe,
        "accumulated_depreciation": accum_dep,
        "net_ppe": net_ppe,
        "ppe_depreciated_pct": ppe_dep_pct,
        "cip_pct_of_gross_ppe": cip_pct,
        "estimated_remaining_life_yrs": est_life,
        "current_assets_breakdown": ca_items,
        "inventory_breakdown": inv_items,
        "ppe_breakdown": ppe_items,
        "non_current_breakdown": nca_items,
        "facilities": [],
    }


def _resolve_cash_and_sti(row: M) -> F:
    cash = safe_float(row.get("cash"))
    if cash is not None:
        return cash
    ceq = safe_float(row.get("cash_equivalents"))
    sti = safe_float(row.get("short_term_investments"))
    if ceq is not None or sti is not None:
        return (ceq or 0.0) + (sti or 0.0)
    return None


def _resolve_total_debt(row: M) -> F:
    td = _abs(safe_float(row.get("total_debt")))
    if td is not None:
        return td
    cd = _abs(safe_float(row.get("current_debt")))
    ltd = _abs(safe_float(row.get("long_term_debt")))
    if cd is not None or ltd is not None:
        return (cd or 0.0) + (ltd or 0.0)
    return None


def _altman_zone(score: F) -> str | None:
    if score is None:
        return None
    if score > 2.60:
        return "Band A (>2.60)"
    if score >= 1.10:
        return "Band B (1.10-2.60)"
    return "Band C (<1.10)"


def _compute_single_ratio_row(
    r: M,
    prv: M,
    fy_end: str,
    fy_label: str,
    *,
    is_interim: bool = False,
    bs_as_of: str | None = None,
    fallback_tax_rate: F = None,
) -> D:
    g = lambda row, k: safe_float(row.get(k)) if row else None

    rev = g(r, "revenue")
    cogs = g(r, "cogs")
    if cogs is None:
        gp = g(r, "gross_profit")
        cogs = _sub(rev, gp) if gp is not None else _abs(g(r, "cost_of_revenue"))
    rd = _abs(g(r, "rd"))
    sga = _abs(g(r, "sga"))
    ebit = g(r, "ebit")
    da = _abs(g(r, "da"))
    ebitda = g(r, "ebitda")
    if ebitda is None and ebit is not None and da is not None:
        ebitda = ebit + da
    ebt = g(r, "pretax_income")
    ni = g(r, "net_income")
    cfo = g(r, "cfo")
    capex = _abs(g(r, "capex"))
    sbc = _abs(g(r, "sbc"))
    int_exp = _abs(g(r, "interest_expense"))

    cash_sti = _resolve_cash_and_sti(r)
    ar = g(r, "ar")
    inv = g(r, "inventory")
    inv_fg = g(r, "inventory_finished_goods")
    ap = g(r, "ap")
    ca = g(r, "current_assets")
    cl = g(r, "current_liabilities")
    cur_debt = _abs(g(r, "current_debt"))
    tot_debt = _resolve_total_debt(r)
    net_ppe = g(r, "net_ppe")
    gross_ppe = g(r, "gross_ppe")
    accum_dep = _abs(g(r, "accumulated_depreciation"))
    if gross_ppe is None and net_ppe is not None and accum_dep is not None and net_ppe >= 0 and accum_dep > 0:
        gross_ppe = net_ppe + accum_dep
    ppe_cip = g(r, "ppe_cip")
    goodwill = g(r, "goodwill")
    intangibles = g(r, "intangibles")
    ta = g(r, "total_assets")
    eq = g(r, "equity")
    ret_earn = g(r, "retained_earnings")
    tot_liab = g(r, "total_liabilities")
    if (tot_liab is None or tot_liab <= 0) and ta is not None and eq is not None and (ta - eq) > 0:
        tot_liab = ta - eq

    avg_ta = _avg(ta, g(prv, "total_assets"))
    avg_eq = _avg(eq, g(prv, "equity"))
    avg_inv = _avg(inv, g(prv, "inventory"))
    avg_ar = _avg(ar, g(prv, "ar"))
    avg_ap = _avg(ap, g(prv, "ap"))
    avg_net_ppe = _avg(net_ppe, g(prv, "net_ppe"))

    roic = g(r, "roic")
    roic_op = g(r, "roic_operating")
    raw_lti = g(r, "long_term_investments")
    lti = _abs(raw_lti) or 0.0
    lti_basis = str(r.get("lt_investments_basis") or ("reported" if raw_lti is not None else "missing_treated_as_zero"))
    roic_tax_used = g(r, "roic_tax_rate_used")
    roic_tax_basis = str(r.get("roic_tax_rate_basis") or ("from_annual_row" if (roic is not None and roic_op is not None) else "unavailable"))
    op_cash_assump = str(
        r.get("operating_cash_assumption")
        or ("2pct_revenue_est" if g(r, "operating_cash") is not None else ("from_annual_row" if (roic is not None and roic_op is not None) else "unavailable"))
    )
    if (roic is None or roic_op is None) and ebit is not None and ta is not None and cl is not None and rev is not None and rev > 0:
        reported_et = _div(g(r, "tax_provision"), ebt)
        if reported_et is not None:
            nt = min(0.45, max(0.0, reported_et))
            roic_tax_basis = "clamped_0_45pct" if nt != reported_et else "reported_effective_tax"
        elif fallback_tax_rate is not None:
            nt = min(0.45, max(0.0, fallback_tax_rate))
            roic_tax_basis = "clamped_0_45pct" if nt != fallback_tax_rate else "from_annual_row"
        else:
            nt = 0.21
            roic_tax_basis = "fallback_21pct"
        roic_tax_used = nt
        op_cash_assump = "2pct_revenue_est"
        oc = 0.02 * rev
        ec = max(0.0, cash_sti - oc) if cash_sti is not None else 0.0
        nb = max(0.0, cl - (cur_debt or 0.0))
        ic = ta - ec - nb
        nopat_v = ebit * (1.0 - nt)
        if roic is None and ic > 0:
            roic = nopat_v / ic
        if roic_op is None:
            op_ic = (ic - lti) if (ic - lti) > 0 else ic
            if op_ic > 0:
                roic_op = nopat_v / op_ic
    gp_v = g(r, "gross_profit")
    if gp_v is None and rev is not None and cogs is not None:
        gp_v = rev - cogs
    gross_margin_v = g(r, "gross_margin")
    if gross_margin_v is None:
        gross_margin_v = _div(gp_v, rev)
    rd_pct_rev = _pct_of(rd, rev)
    fcf_margin = _div(_sub(cfo, capex), rev)

    # 1. 5-Step DuPont (guarded against non-positive denominators or negative EBT/EBIT)
    roe = _div(ni, avg_eq)
    roa = _div(ni, avg_ta)
    tax_burden = _div(ni, ebt)
    interest_burden = (ebt / ebit) if (ebt is not None and ebt > 0 and ebit is not None and ebit > 0) else None
    ebit_margin = _div(ebit, rev)
    asset_turnover = _div(rev, avg_ta)
    financial_leverage = (
        avg_ta / avg_eq if avg_ta is not None and avg_ta > 0 and avg_eq is not None and avg_eq > 0 else None
    )
    dupont_check_roe = (
        tax_burden * interest_burden * ebit_margin * asset_turnover * financial_leverage
        if None not in (tax_burden, interest_burden, ebit_margin, asset_turnover, financial_leverage)
        else None
    )

    # 2. Liquidity
    current_ratio = _div(ca, cl)
    quick_assets = (cash_sti + (ar or 0.0)) if cash_sti is not None else None
    quick_ratio = _div(quick_assets, cl)
    cash_ratio = _div(cash_sti, cl)
    nwc = _sub(ca, cl)
    nwc_pct_rev = (nwc / rev * 100.0) if nwc is not None and rev is not None and rev > 0 else None

    if cogs is not None and sga is not None:
        annual_cash_opex: F = cogs + (rd or 0.0) + sga - (da or 0.0)
    elif rev is not None and ebit is not None:
        annual_cash_opex = rev - ebit - (da or 0.0)
    elif any(x is not None for x in (cogs, rd, sga)):
        annual_cash_opex = (cogs or 0.0) + (rd or 0.0) + (sga or 0.0) - (da or 0.0)
    else:
        annual_cash_opex = None

    daily_cash_opex = (annual_cash_opex / 365.0) if annual_cash_opex is not None and annual_cash_opex > 0 else None
    defensive_interval = _div(quick_assets, daily_cash_opex)

    # 3. Efficiency
    dso = g(r, "dso")
    if dso is None and (v := _div(ar, rev)) is not None:
        dso = v * 365.0
    dio = g(r, "dio")
    if dio is None and (v := _div(inv, cogs)) is not None:
        dio = v * 365.0
    dpo = g(r, "dpo")
    if dpo is None and (v := _div(ap, cogs)) is not None:
        dpo = v * 365.0
    ccc = g(r, "ccc")
    if ccc is None and dso is not None and dpo is not None:
        ccc = dso + (dio or 0.0) - dpo

    inv_turn = _div(cogs, avg_inv)
    ar_turn = _div(rev, avg_ar)
    ap_turn = _div(cogs, avg_ap)
    fa_turn = _div(rev, avg_net_ppe)
    fg_share_pct = _pct_of(inv_fg, inv)

    # 4. Solvency & Coverage
    debt_to_eq = _div(tot_debt, eq)
    debt_to_cap = (
        tot_debt / (tot_debt + eq)
        if tot_debt is not None and eq is not None and eq > 0 and (tot_debt + eq) > 0
        else None
    )
    debt_to_ebitda = _div(tot_debt, ebitda)
    net_debt = _sub(tot_debt, cash_sti)
    net_debt_to_ebitda = _div(net_debt, ebitda)
    cfo_to_debt = _div(cfo, tot_debt)
    ffo_num = (ni + (da or 0.0) + (sbc or 0.0)) if ni is not None and (da is not None or sbc is not None) else None
    ffo_to_debt = _div(ffo_num, tot_debt)
    int_cov_ebit = _div(ebit, int_exp)
    int_cov_ebitda = _div(ebitda, int_exp)
    st_debt_pct = _pct_of(cur_debt, tot_debt)

    # 5. Asset Health & Early-Warning Signals
    capex_to_da = _div(capex, da)
    capex_pct_rev = _pct_of(capex, rev)
    ppe_dep_pct = _pct_of(accum_dep, gross_ppe)
    cip_pct_ppe = _pct_of(ppe_cip, gross_ppe)
    est_rem_life = _div(net_ppe, da)
    gw_int_pct = (
        ((goodwill or 0.0) + (intangibles or 0.0)) / ta * 100.0
        if (goodwill is not None or intangibles is not None) and ta is not None and ta > 0
        else None
    )
    tang_eq_pct = (
        (eq - (goodwill or 0.0) - (intangibles or 0.0)) / ta * 100.0
        if eq is not None and ta is not None and ta > 0
        else None
    )
    sloan_accrual = _div(_sub(ni, cfo), avg_ta)

    if (
        ta is not None
        and ta > 0
        and nwc is not None
        and ret_earn is not None
        and ebit is not None
        and eq is not None
        and tot_liab is not None
        and tot_liab > 0
    ):
        altman_z: F = round(
            6.56 * (nwc / ta)
            + 3.26 * (ret_earn / ta)
            + 6.72 * (ebit / ta)
            + 1.05 * (eq / tot_liab),
            4,
        )
    else:
        altman_z = None

    return {
        "fy_end": fy_end,
        "fy_label": fy_label,
        "is_interim": is_interim,
        "bs_as_of": bs_as_of or fy_end,
        "roic": roic,
        "roic_operating": roic_op,
        "roic_tax_rate_used": roic_tax_used,
        "roic_tax_rate_basis": roic_tax_basis,
        "operating_cash_assumption": op_cash_assump,
        "lt_investments_basis": lti_basis,
        "gross_margin": gross_margin_v,
        "rd_pct_revenue": rd_pct_rev,
        "fcf_margin": fcf_margin,
        "equity_raw": eq,
        "ebitda_raw": ebitda,
        "roe": roe,
        "roa": roa,
        "tax_burden": tax_burden,
        "interest_burden": interest_burden,
        "ebit_margin": ebit_margin,
        "asset_turnover": asset_turnover,
        "financial_leverage": financial_leverage,
        "dupont_check_roe": dupont_check_roe,
        "current_ratio": current_ratio,
        "quick_ratio": quick_ratio,
        "cash_ratio": cash_ratio,
        "nwc": nwc,
        "nwc_pct_revenue": nwc_pct_rev,
        "defensive_interval_days": defensive_interval,
        "dso": dso,
        "dio": dio,
        "dpo": dpo,
        "ccc": ccc,
        "inventory_turnover": inv_turn,
        "receivables_turnover": ar_turn,
        "payables_turnover": ap_turn,
        "fixed_asset_turnover": fa_turn,
        "finished_goods_share_pct": fg_share_pct,
        "debt_to_equity": debt_to_eq,
        "debt_to_capital": debt_to_cap,
        "debt_to_ebitda": debt_to_ebitda,
        "net_debt_to_ebitda": net_debt_to_ebitda,
        "cfo_to_debt": cfo_to_debt,
        "ffo_to_debt": ffo_to_debt,
        "interest_coverage_ebit": int_cov_ebit,
        "interest_coverage_ebitda": int_cov_ebitda,
        "short_term_debt_pct": st_debt_pct,
        "capex_to_da": capex_to_da,
        "capex_pct_revenue": capex_pct_rev,
        "ppe_depreciated_pct": ppe_dep_pct,
        "cip_pct_gross_ppe": cip_pct_ppe,
        "est_remaining_life_yrs": est_rem_life,
        "goodwill_intangibles_pct_assets": gw_int_pct,
        "tangible_equity_pct_assets": tang_eq_pct,
        "sloan_accrual_ratio": sloan_accrual,
        "altman_z_double_prime": altman_z,
        "altman_zone": _altman_zone(altman_z),
    }


def compute_financial_ratios(
    annual_rows: Sequence[M],
    currency: str = "USD",
    *,
    ltm_summary: M | None = None,
    quarterly_rows: Sequence[M] = (),
    facts: Sequence[Any] = (),
) -> D:
    """Compute multi-year and latest LTM/interim CFO/CEO ratios: 5-step DuPont, liquidity, efficiency, solvency, and early-warning signals."""
    ccy = (currency or "USD").strip().upper() or "USD"
    annual_out: list[D] = [
        _compute_single_ratio_row(
            r,
            annual_rows[i + 1] if i + 1 < len(annual_rows) else {},
            str(r.get("fy_end") or ""),
            str(r.get("fy_label") or ""),
            is_interim=False,
        )
        for i, r in enumerate(annual_rows)
    ]

    out = list(annual_out)
    latest_is_interim = False
    lat_fy_dt = _pd(annual_rows[0].get("fy_end")) if annual_rows else None
    cur_bs, prv_bs, bs_date, bs_is_interim = _extract_latest_bs_snapshots(facts, annual_rows, quarterly_rows, ccy)
    ltm_dt = _pd(ltm_summary.get("as_of")) if isinstance(ltm_summary, Mapping) else None
    ltm_is_newer = bool(ltm_dt is not None and (lat_fy_dt is None or (ltm_dt - lat_fy_dt).days > 15))

    if (bs_is_interim or ltm_is_newer) and (cur_bs is not None or isinstance(ltm_summary, Mapping)):
        merged: D = dict(cur_bs or {})
        if isinstance(ltm_summary, Mapping):
            for k in (*_QF, "cogs", "ebitda", "gross_margin", "ebit_margin", "net_margin", "statement_fcf", "true_fcf_ex_sbc"):
                if ltm_summary.get(k) is not None:
                    merged[k] = ltm_summary[k]
        # Pick the newer end date for chronological sorting and clean label.
        eff_dt = max((d for d in (ltm_dt, _pd(bs_date)) if d is not None), default=lat_fy_dt)
        if eff_dt is not None:
            q_num = (eff_dt.month - 1) // 3 + 1
            lbl = f"LTM Q{q_num} {eff_dt.year}" if isinstance(ltm_summary, Mapping) and ltm_summary.get("revenue") is not None else f"Q{q_num} {eff_dt.year}"
            fb_tax = safe_float(annual_rows[0].get("effective_tax_rate")) if annual_rows else None
            interim_row = _compute_single_ratio_row(
                merged,
                prv_bs or (annual_rows[0] if annual_rows else {}),
                eff_dt.isoformat(),
                lbl,
                is_interim=True,
                bs_as_of=bs_date or eff_dt.isoformat(),
                fallback_tax_rate=fb_tax,
            )
            out.insert(0, interim_row)
            latest_is_interim = True

    lat_row = out[0] if out else {}
    latest_roic_assumptions = (
        {
            "period": lat_row.get("fy_label"),
            "is_interim": bool(lat_row.get("is_interim", False)),
            "bs_as_of": lat_row.get("bs_as_of"),
            "roic_tax_rate_used": lat_row.get("roic_tax_rate_used"),
            "roic_tax_rate_basis": lat_row.get("roic_tax_rate_basis"),
            "operating_cash_assumption": lat_row.get("operating_cash_assumption"),
            "lt_investments_basis": lat_row.get("lt_investments_basis"),
        }
        if lat_row
        else {}
    )
    return {
        "currency": ccy,
        "years_count": len(out),
        "latest_fy_label": annual_out[0]["fy_label"] if annual_out else (out[0]["fy_label"] if out else None),
        "latest_label": out[0]["fy_label"] if out else None,
        "latest_is_interim": latest_is_interim,
        "latest": lat_row,
        "latest_fy": annual_out[0] if annual_out else {},
        "latest_roic_assumptions": latest_roic_assumptions,
        "years": out,
    }


# (key, display_label, fmt_kind, polarity, near_median_abs_floor)
_PEER_RATIO_SPEC: tuple[tuple[str, str, str, str, float], ...] = (
    ("roic_operating", "Operating ROIC (ex-LT Inv.)", "p", "higher", 0.015),
    ("roic", "Total-Capital ROIC (incl. LT Inv.)", "p", "higher", 0.015),
    ("roe", "Return on Equity (ROE)", "p", "higher", 0.015),
    ("roa", "Return on Assets (ROA)", "p", "higher", 0.01),
    ("gross_margin", "Gross Margin", "p", "higher", 0.01),
    ("ebit_margin", "EBIT Margin", "p", "higher", 0.01),
    ("rd_pct_revenue", "R&D % Revenue", "p1", "context", 1.0),
    ("fcf_margin", "Statement FCF Margin", "p", "higher", 0.01),
    ("asset_turnover", "Asset Turnover", "x", "higher", 0.06),
    ("financial_leverage", "Financial Leverage (Assets/Eq)", "x", "context", 0.20),
    ("current_ratio", "Current Ratio", "x", "context", 0.10),
    ("quick_ratio", "Quick Ratio", "x", "context", 0.08),
    ("cash_ratio", "Cash Ratio", "x", "context", 0.08),
    ("defensive_interval_days", "Defensive Interval (Days)", "d", "higher", 12.0),
    ("dso", "Days Sales Outstanding (DSO)", "d", "lower", 4.0),
    ("dio", "Days Inventory Outstanding (DIO)", "d", "lower", 6.0),
    ("dpo", "Days Payable Outstanding (DPO)", "d", "context", 6.0),
    ("ccc", "Cash Conversion Cycle (CCC)", "d", "lower", 8.0),
    ("fixed_asset_turnover", "Fixed Asset Turnover", "x", "higher", 0.40),
    ("debt_to_equity", "Debt / Equity", "x", "lower", 0.05),
    ("debt_to_ebitda", "Gross Debt / EBITDA", "x", "lower", 0.15),
    ("net_debt_to_ebitda", "Net Debt / EBITDA", "x", "lower", 0.20),
    ("cfo_to_debt", "CFO / Debt", "x", "higher", 0.12),
    ("ffo_to_debt", "FFO / Debt", "x", "higher", 0.12),
    ("interest_coverage_ebit", "EBIT / Interest Coverage", "x", "higher", 1.25),
    ("capex_to_da", "CapEx / D&A", "x", "context", 0.12),
    ("capex_pct_revenue", "CapEx % Revenue", "p1", "context", 1.2),
    ("sloan_accrual_ratio", "Sloan Accrual Ratio", "p", "lower", 0.015),
    ("altman_z_double_prime", "Altman Z''-Score", "f2", "higher", 0.30),
)

_FINANCIAL_SECTOR_EXEMPT_METRICS: frozenset[str] = frozenset(
    {
        "current_ratio",
        "quick_ratio",
        "cash_ratio",
        "defensive_interval_days",
        "dso",
        "dio",
        "dpo",
        "ccc",
        "fixed_asset_turnover",
        "debt_to_ebitda",
        "net_debt_to_ebitda",
        "altman_z_double_prime",
    }
)

_EBIT_SENSITIVE_METRICS: frozenset[str] = frozenset(
    {
        "ebit",
        "ebit_margin",
        "ebitda",
        "roic",
        "roic_operating",
        "debt_to_ebitda",
        "net_debt_to_ebitda",
        "altman_z_double_prime",
    }
)

# (key, display_label, fmt_kind, tol, polarity)
_OPERATING_TREND_SPEC: tuple[tuple[str, str, str, float, str], ...] = (
    ("revenue", "Revenue", "n", 0.03, "higher"),
    ("gross_profit", "Gross Profit", "n", 0.03, "higher"),
    ("gross_margin", "Gross Margin", "p", 0.01, "higher"),
    ("ebit", "EBIT (Operating Income)", "n", 0.05, "higher"),
    ("ebit_margin", "EBIT Margin", "p", 0.01, "higher"),
    ("ebitda", "EBITDA", "n", 0.05, "higher"),
    ("net_income", "Net Income", "n", 0.05, "higher"),
    ("cfo", "Operating Cash Flow (CFO)", "n", 0.05, "higher"),
    ("capex", "Capital Expenditures (CapEx)", "n", 0.05, "context"),
    ("statement_fcf", "Statement FCF", "n", 0.05, "higher"),
    ("roic_operating", "Operating ROIC (ex-LT Inv.)", "p", 0.015, "higher"),
    ("roic", "Total-Capital ROIC (incl. LT Inv.)", "p", 0.015, "higher"),
)

_RATIO_POLARITY_MAP: dict[str, str] = {k: pol for k, _, _, pol, _ in _PEER_RATIO_SPEC}

_RATIO_TREND_SPEC: tuple[tuple[str, str, str, float], ...] = (
    ("roic_operating", "Operating ROIC (ex-LT Inv.)", "p", 0.015),
    ("roic", "Total-Capital ROIC (incl. LT Inv.)", "p", 0.015),
    ("roe", "Return on Equity (ROE)", "p", 0.015),
    ("roa", "Return on Assets (ROA)", "p", 0.01),
    ("asset_turnover", "Asset Turnover", "x", 0.05),
    ("financial_leverage", "Financial Leverage", "x", 0.12),
    ("current_ratio", "Current Ratio", "x", 0.10),
    ("quick_ratio", "Quick Ratio", "x", 0.08),
    ("defensive_interval_days", "Defensive Interval (Days)", "d", 10.0),
    ("dso", "DSO (Days)", "d", 3.0),
    ("dio", "DIO (Days)", "d", 5.0),
    ("dpo", "DPO (Days)", "d", 5.0),
    ("ccc", "Cash Conversion Cycle (Days)", "d", 5.0),
    ("fixed_asset_turnover", "Fixed Asset Turnover", "x", 0.50),
    ("debt_to_equity", "Debt / Equity", "x", 0.05),
    ("debt_to_ebitda", "Gross Debt / EBITDA", "x", 0.20),
    ("net_debt_to_ebitda", "Net Debt / EBITDA", "x", 0.25),
    ("cfo_to_debt", "CFO / Debt", "x", 0.15),
    ("ffo_to_debt", "FFO / Debt", "x", 0.15),
    ("interest_coverage_ebit", "EBIT / Interest Coverage", "x", 1.50),
    ("capex_to_da", "CapEx / D&A", "x", 0.15),
    ("capex_pct_revenue", "CapEx % Revenue", "p1", 1.0),
    ("sloan_accrual_ratio", "Sloan Accrual Ratio", "p", 0.015),
    ("altman_z_double_prime", "Altman Z''-Score", "f2", 0.25),
)


def extract_peer_latest_ratios(financial_ratios: M | None) -> tuple[str, D]:
    """Extract compact benchmarkable ratio snapshot from compute_financial_ratios output."""
    if not isinstance(financial_ratios, Mapping):
        return "", {}
    lat = financial_ratios.get("latest")
    if not isinstance(lat, Mapping) or not lat:
        return "", {}
    fy0 = financial_ratios.get("latest_fy")
    fy_map = fy0 if isinstance(fy0, Mapping) else {}
    period = str(lat.get("fy_label") or financial_ratios.get("latest_label") or "").strip()
    out: D = {}
    fallback_keys: list[str] = []
    for key, _, _, _, _ in _PEER_RATIO_SPEC:
        v = safe_float(lat.get(key))
        if v is None and fy_map:
            v = safe_float(fy_map.get(key))
            if v is not None:
                fallback_keys.append(key)
        if v is not None:
            out[key] = round(v, 4)
    if lat.get("altman_zone"):
        out["altman_zone"] = str(lat["altman_zone"])
    elif fy_map.get("altman_zone"):
        out["altman_zone"] = str(fy_map["altman_zone"])
    if lat.get("bs_as_of"):
        out["bs_as_of"] = str(lat["bs_as_of"])
    out["is_interim"] = bool(lat.get("is_interim", False))
    if fallback_keys:
        out["fy_fallback_metrics"] = fallback_keys
    # Explicit negative-equity and non-positive-EBITDA n/m reason tracking.
    eq_raw = safe_float(lat.get("equity_raw"))
    if eq_raw is None:
        eq_raw = safe_float(fy_map.get("equity_raw"))
    ebitda_raw = safe_float(lat.get("ebitda_raw"))
    if ebitda_raw is None:
        ebitda_raw = safe_float(fy_map.get("ebitda_raw"))
    nm_reasons: dict[str, str] = {}
    neg_eq = bool(eq_raw is not None and eq_raw <= 0)
    if neg_eq:
        for ek in ("roe", "financial_leverage", "debt_to_equity"):
            if ek not in out:
                nm_reasons[ek] = "negative_or_zero_equity"
    if ebitda_raw is not None and ebitda_raw <= 0:
        for dk in ("debt_to_ebitda", "net_debt_to_ebitda"):
            if dk not in out:
                nm_reasons[dk] = "non_positive_ebitda"
    out["negative_equity_flag"] = neg_eq
    if nm_reasons:
        out["nm_reasons"] = nm_reasons
    # Flag buyback-shrunk / thin book equity where ROE or Debt/Equity become extreme outliers.
    roe_v = safe_float(out.get("roe"))
    lev_v = safe_float(out.get("financial_leverage"))
    dte_v = safe_float(out.get("debt_to_equity"))
    out["thin_equity_flag"] = bool(
        neg_eq
        or (lev_v is not None and lev_v >= 5.0)
        or (roe_v is not None and abs(roe_v) >= 0.75)
        or (dte_v is not None and dte_v >= 2.5)
    )
    # Preserve latest audited FY CCC to flag large peer FY->LTM working-capital swings.
    fy_ccc = safe_float(fy_map.get("ccc"))
    if fy_ccc is not None:
        out["fy_ccc_ref"] = round(fy_ccc, 1)
    return period, out


def compute_peer_ratio_benchmarks(
    target_ratios: M | None,
    peers: Sequence[M],
    *,
    target_name: str = "",
    sector_family: str = "",
    drift_events: Sequence[M] = (),
) -> D:
    """Benchmark target's latest CFO ratios against non-target peers using peer medians (never means)."""
    t_period, t_map = extract_peer_latest_ratios(target_ratios)
    outlier_tickers = {
        str(d.get("subject") or "").split(":", 1)[-1].strip().upper()
        for d in drift_events
        if isinstance(d, Mapping) and d.get("drift_type") == "ltm_outlier_notice"
    }
    has_ebit_basis_break = any(
        isinstance(d, Mapping) and d.get("drift_type") == "ebit_basis_divergence"
        for d in drift_events
    )

    peer_entries: list[tuple[str, str, str, D]] = []
    peer_notes: list[str] = []
    outlier_names: list[str] = []
    peer_fy_fallbacks: dict[str, list[str]] = {}
    peer_bs_dates: dict[str, str] = {}

    for p in peers:
        if not isinstance(p, Mapping) or p.get("is_target"):
            continue
        rmap = p.get("latest_ratios")
        if not isinstance(rmap, Mapping) or not rmap:
            continue
        ptk = str(p.get("ticker") or "").strip().upper()
        pname = str(p.get("name") or ptk or "Peer").strip()
        pperiod = str(p.get("latest_ratio_period") or "").strip()
        peer_entries.append((ptk, pname, pperiod, dict(rmap)))
        if rmap.get("bs_as_of"):
            peer_bs_dates[pname] = str(rmap["bs_as_of"])
        if rmap.get("fy_fallback_metrics"):
            peer_fy_fallbacks[pname] = list(rmap["fy_fallback_metrics"])
        if ptk and ptk in outlier_tickers:
            outlier_names.append(pname)
            peer_notes.append(
                f"{pname} carries an active LTM outlier notice (`ltm_outlier_notice`); "
                "inspect both full peer median and outlier-excluded peer median."
            )
        if rmap.get("negative_equity_flag"):
            peer_notes.append(
                f"{pname} carries negative or zero book equity (n/m for ROE, Financial Leverage, and Debt/Equity); "
                "excluded cleanly from equity-denominator medians."
            )
        elif rmap.get("thin_equity_flag"):
            peer_notes.append(
                f"{pname} carries thin book equity (buyback-driven high Financial Leverage/ROE/Debt-to-Equity); "
                "rely on Operating ROIC, Debt/EBITDA, and peer medians rather than raw averages."
            )
        ltm_c = safe_float(rmap.get("ccc"))
        fy_c = safe_float(rmap.get("fy_ccc_ref"))
        if ltm_c is not None and fy_c is not None and abs(ltm_c - fy_c) > 20.0:
            peer_notes.append(
                f"{pname} CCC shifted {ltm_c - fy_c:+.1f}d from FY ({fy_c:.1f}d) to LTM ({ltm_c:.1f}d); "
                "verify interim AP/inventory cadence or supplier-payment shifts."
            )
    if not t_map or not peer_entries:
        return {}

    is_fin_sector = str(sector_family or "").strip().lower() in {
        "banks_depository",
        "insurance",
        "asset_mgmt_brokers",
    }
    if is_fin_sector:
        peer_notes.append(
            f"Sector family `{sector_family}` exempts corporate-only working-capital, EBITDA-leverage, and Altman Z'' metrics."
        )
    if len(peer_entries) < 3:
        peer_notes.append(
            f"Small peer set (`n={len(peer_entries)} < 3`); treat peer medians as directional context rather than a robust distribution."
        )
    if has_ebit_basis_break:
        peer_notes.append(
            "Target carries an active EBIT basis divergence (`ebit_basis_divergence`); EBIT-linked LTM metrics carry `[Basis Break]` tags."
        )
    t_bs = str(t_map.get("bs_as_of") or "").strip()
    if t_bs and peer_bs_dates and any(d != t_bs for d in peer_bs_dates.values()):
        peer_notes.append(
            f"Balance-sheet cut-off mismatch: {target_name or 'Target'} BS is dated {t_bs} vs. peers ({', '.join(f'{k}: {v}' for k, v in peer_bs_dates.items())})."
        )

    metrics_out: list[D] = []
    for key, label, fmt_kind, polarity, tol in _PEER_RATIO_SPEC:
        if is_fin_sector and key in _FINANCIAL_SECTOR_EXEMPT_METRICS:
            continue
        tv = safe_float(t_map.get(key))
        pvals: dict[str, float] = {}
        pvals_ex_out: list[float] = []
        p_fb_peers: list[str] = []
        for _, pname, _, rmap in peer_entries:
            pv = safe_float(rmap.get(key))
            if pv is not None:
                pvals[pname] = pv
                if pname not in outlier_names:
                    pvals_ex_out.append(pv)
                if key in (rmap.get("fy_fallback_metrics") or ()):
                    p_fb_peers.append(pname)
        if tv is None and not pvals:
            continue
        vals_list = list(pvals.values())
        p_med = round(float(median(vals_list)), 4) if vals_list else None
        p_med_ex_out = (
            round(float(median(pvals_ex_out)), 4)
            if (outlier_names and len(pvals_ex_out) >= 2)
            else None
        )
        p_min = round(min(vals_list), 4) if vals_list else None
        p_max = round(max(vals_list), 4) if vals_list else None
        delta = round(tv - p_med, 4) if (tv is not None and p_med is not None) else None
        # Relative + floor tolerance so small ratios (e.g. 0.16x vs 0.24x = -33%) are not miscast as in-line.
        eff_tol = min(tol, max(tol * 0.4, abs(p_med) * 0.12)) if p_med is not None else tol
        if delta is None:
            pos = "insufficient_peer_data"
            signal = "insufficient_peer_data"
        elif abs(delta) <= eff_tol:
            pos = "near_peer_median"
            signal = "context_dependent" if polarity == "context" else "in_line_with_median"
        elif delta > 0:
            pos = "above_peer_median"
            signal = (
                "context_dependent"
                if polarity == "context"
                else ("stronger_than_median" if polarity == "higher" else "weaker_than_median")
            )
        else:
            pos = "below_peer_median"
            signal = (
                "context_dependent"
                if polarity == "context"
                else ("weaker_than_median" if polarity == "higher" else "stronger_than_median")
            )
        metrics_out.append(
            {
                "metric": key,
                "label": label,
                "format": fmt_kind,
                "polarity": polarity,
                "target_value": round(tv, 4) if tv is not None else None,
                "target_is_fy_fallback": key in (t_map.get("fy_fallback_metrics") or ()),
                "basis_break_warning": bool(has_ebit_basis_break and key in _EBIT_SENSITIVE_METRICS and t_map.get("is_interim")),
                "peer_median": p_med,
                "peer_median_ex_outliers": p_med_ex_out,
                "peer_min": p_min,
                "peer_max": p_max,
                "peer_count": len(vals_list),
                "peer_values": pvals,
                "peer_fy_fallback_names": p_fb_peers,
                "delta_vs_median": delta,
                "relative_position": pos,
                "comparison_signal": signal,
            }
        )

    return {
        "target_name": target_name or "Target",
        "target_period": t_period,
        "target_bs_as_of": t_bs,
        "peer_names": [p[1] for p in peer_entries],
        "peer_periods": {p[1]: p[2] for p in peer_entries},
        "peer_bs_dates": peer_bs_dates,
        "peer_fy_fallbacks": peer_fy_fallbacks,
        "outlier_peers": outlier_names,
        "small_peer_group": len(peer_entries) < 3,
        "sector_exemptions_applied": is_fin_sector,
        "has_ebit_basis_break": has_ebit_basis_break,
        "peer_notes": peer_notes,
        "metrics": metrics_out,
    }


def _health_direction(trajectory: str, polarity: str) -> str:
    if trajectory == "basis_break":
        return "basis_break"
    if polarity == "context":
        return "context_dependent"
    if trajectory in ("stable", "single_period"):
        return "stable"
    if trajectory == "volatile":
        return "volatile"
    if trajectory in ("rising", "inflecting_up"):
        return "improving" if polarity == "higher" else "deteriorating"
    if trajectory in ("falling", "inflecting_down"):
        return "deteriorating" if polarity == "higher" else "improving"
    return "context_dependent"


def _classify_series_trajectory(
    fy_points: list[tuple[str, float]],
    ltm_point: tuple[str, float] | None,
    fmt_kind: str,
    tol: float,
    *,
    polarity: str = "context",
    basis_break: bool = False,
) -> D | None:
    """Deterministically summarize multi-year direction, volatility, LTM inflection, and polarity health (Zone A/C only)."""
    if not fy_points and ltm_point is None:
        return None
    pts = list(fy_points)
    all_pts = pts + ([ltm_point] if ltm_point is not None else [])
    vals = [v for _, v in all_pts]
    fy_vals = [v for _, v in pts]
    start_lbl, start_v = all_pts[0]
    lat_fy_lbl, lat_fy_v = pts[-1] if pts else (None, None)
    ltm_lbl, ltm_v = ltm_point if ltm_point is not None else (None, None)
    min_v, max_v = min(vals), max(vals)
    span = max_v - min_v

    # Multi-year audited FY direction and step signs.
    fy_delta: F = None
    fy_cagr_pct: F = None
    fy_dir = "single_period"
    if len(pts) >= 2:
        fy_delta = fy_vals[-1] - fy_vals[0]
        if fmt_kind == "n":
            base = abs(fy_vals[0])
            rel_chg = (fy_delta / base) if base > 0 else 0.0
            if fy_vals[0] > 0 and fy_vals[-1] > 0:
                fy_cagr_pct = round(((fy_vals[-1] / fy_vals[0]) ** (1.0 / (len(pts) - 1)) - 1.0) * 100.0, 2)
            steps = [fy_vals[i] - fy_vals[i - 1] for i in range(1, len(fy_vals))]
            pos_s = sum(1 for s in steps if s > max(abs(fy_vals[0]) * tol, 1e-9))
            neg_s = sum(1 for s in steps if s < -max(abs(fy_vals[0]) * tol, 1e-9))
            if abs(rel_chg) <= tol and span <= max(base, abs(fy_vals[-1]), 1.0) * (tol * 2.5):
                fy_dir = "stable"
            elif pos_s > 0 and neg_s > 0 and span > abs(fy_delta) * 1.45:
                fy_dir = "volatile"
            elif rel_chg > tol:
                fy_dir = "rising"
            elif rel_chg < -tol:
                fy_dir = "falling"
            else:
                fy_dir = "volatile" if span > max(base, 1.0) * (tol * 3.0) else "stable"
        else:
            steps = [fy_vals[i] - fy_vals[i - 1] for i in range(1, len(fy_vals))]
            pos_s = sum(1 for s in steps if s > tol * 0.5)
            neg_s = sum(1 for s in steps if s < -tol * 0.5)
            if abs(fy_delta) <= tol and span <= tol * 2.0:
                fy_dir = "stable"
            elif pos_s > 0 and neg_s > 0 and span > abs(fy_delta) * 1.45:
                fy_dir = "volatile"
            elif fy_delta > tol:
                fy_dir = "rising"
            elif fy_delta < -tol:
                fy_dir = "falling"
            else:
                fy_dir = "volatile" if span > tol * 2.5 else "stable"

    ltm_vs_fy: F = (ltm_v - lat_fy_v) if (ltm_v is not None and lat_fy_v is not None) else None
    ltm_vs_fy_pct: F = (
        round((ltm_v / lat_fy_v - 1.0) * 100.0, 2)
        if (fmt_kind == "n" and ltm_v is not None and lat_fy_v is not None and lat_fy_v > 0)
        else None
    )

    if basis_break and ltm_point is not None and pts:
        trajectory = "basis_break"
    else:
        trajectory = fy_dir
        if ltm_vs_fy is not None and lat_fy_v is not None:
            if fmt_kind == "n":
                denom = max(abs(lat_fy_v), 1.0)
                rel_ltm = ltm_vs_fy / denom
                sig_down = rel_ltm < -max(tol, 0.04)
                sig_up = rel_ltm > max(tol, 0.04)
            else:
                sig_down = ltm_vs_fy < -tol
                sig_up = ltm_vs_fy > tol
            if sig_down and fy_dir in ("rising", "stable", "volatile", "single_period"):
                trajectory = "inflecting_down"
            elif sig_up and fy_dir in ("falling", "stable", "volatile", "single_period"):
                trajectory = "inflecting_up"
            elif sig_down and fy_dir == "falling":
                trajectory = "falling"
            elif sig_up and fy_dir == "rising":
                trajectory = "rising"

    return {
        "start_period": start_lbl,
        "start_value": round(start_v, 4),
        "latest_fy_period": lat_fy_lbl,
        "latest_fy_value": round(lat_fy_v, 4) if lat_fy_v is not None else None,
        "ltm_period": ltm_lbl,
        "ltm_value": round(ltm_v, 4) if ltm_v is not None else None,
        "min_value": round(min_v, 4),
        "max_value": round(max_v, 4),
        "peak_to_trough": round(span, 4),
        "fy_delta": round(fy_delta, 4) if fy_delta is not None else None,
        "fy_cagr_pct": fy_cagr_pct,
        "ltm_vs_fy_delta": round(ltm_vs_fy, 4) if ltm_vs_fy is not None else None,
        "ltm_vs_fy_pct": ltm_vs_fy_pct,
        "fy_direction": fy_dir,
        "polarity": polarity,
        "basis_break": bool(basis_break and ltm_point is not None and pts),
        "trajectory": trajectory,
        "health_direction": _health_direction(trajectory, polarity),
    }


def compute_trend_diagnostics(
    annual_rows: Sequence[M],
    quarterly_rows: Sequence[M],
    ltm_summary: M | None,
    financial_ratios: M | None,
    *,
    drift_events: Sequence[M] = (),
) -> D:
    """Compute deterministic SPC-inspired trend & ratio trajectory telemetry with polarity and basis-break guards."""
    ann_chrono = list(reversed(annual_rows))
    ltm_dt = _pd(ltm_summary.get("as_of")) if isinstance(ltm_summary, Mapping) else None
    lat_fy_dt = _pd(annual_rows[0].get("fy_end")) if annual_rows else None
    ltm_newer = bool(ltm_dt is not None and (lat_fy_dt is None or (ltm_dt - lat_fy_dt).days > 15))
    ltm_lbl = f"LTM ({ltm_dt.isoformat()})" if (ltm_newer and ltm_dt is not None) else ""
    has_ebit_basis_break = any(
        isinstance(d, Mapping) and d.get("drift_type") == "ebit_basis_divergence"
        for d in drift_events
    )

    fr_years = list((financial_ratios or {}).get("years") or ()) if isinstance(financial_ratios, Mapping) else []
    fr_interim = next((r for r in fr_years if isinstance(r, Mapping) and r.get("is_interim")), None)
    fr_fy_chrono = list(reversed([r for r in fr_years if isinstance(r, Mapping) and not r.get("is_interim")]))

    op_trends: list[D] = []
    for key, label, fmt_kind, tol, pol in _OPERATING_TREND_SPEC:
        fy_pts = [
            (str(r.get("fy_label") or r.get("fy_end") or ""), v)
            for r in ann_chrono
            if (v := safe_float(r.get(key))) is not None
        ]
        ltm_pt = None
        if ltm_newer and isinstance(ltm_summary, Mapping):
            lv = safe_float(ltm_summary.get(key))
            if lv is None and key in ("roic", "roic_operating") and isinstance(fr_interim, Mapping):
                lv = safe_float(fr_interim.get(key))
            if lv is not None:
                ltm_pt = (ltm_lbl, lv)
        diag = _classify_series_trajectory(
            fy_pts,
            ltm_pt,
            fmt_kind,
            tol,
            polarity=pol,
            basis_break=bool(has_ebit_basis_break and key in _EBIT_SENSITIVE_METRICS),
        )
        if diag:
            op_trends.append({"metric": key, "label": label, "format": fmt_kind, **diag})

    ratio_trends: list[D] = []
    for key, label, fmt_kind, tol in _RATIO_TREND_SPEC:
        fy_pts = [
            (str(r.get("fy_label") or r.get("fy_end") or ""), v)
            for r in fr_fy_chrono
            if (v := safe_float(r.get(key))) is not None
        ]
        ltm_pt = None
        if isinstance(fr_interim, Mapping) and (lv := safe_float(fr_interim.get(key))) is not None:
            ltm_pt = (str(fr_interim.get("fy_label") or "LTM"), lv)
        pol = _RATIO_POLARITY_MAP.get(key, "context")
        diag = _classify_series_trajectory(
            fy_pts,
            ltm_pt,
            fmt_kind,
            tol,
            polarity=pol,
            basis_break=bool(has_ebit_basis_break and key in _EBIT_SENSITIVE_METRICS),
        )
        if diag:
            ratio_trends.append({"metric": key, "label": label, "format": fmt_kind, **diag})

    # Quarterly YoY revenue streak and margin peak-to-latest compression telemetry.
    q_meta: D = {}
    if quarterly_rows:
        yoy_vals = [(str(q.get("period_label") or q.get("period_end") or ""), safe_float(q.get("rev_growth_yoy"))) for q in quarterly_rows]
        yoy_valid = [(lbl, v) for lbl, v in yoy_vals if v is not None]
        if yoy_valid:
            first_sign = "negative" if yoy_valid[0][1] < 0 else ("positive" if yoy_valid[0][1] > 0 else "flat")
            streak = 0
            for _, v in yoy_valid:
                if (first_sign == "negative" and v < 0) or (first_sign == "positive" and v > 0):
                    streak += 1
                else:
                    break
            q_meta["latest_quarter"] = yoy_valid[0][0]
            q_meta["latest_yoy_rev_growth"] = round(yoy_valid[0][1], 4)
            q_meta["yoy_streak_direction"] = first_sign
            q_meta["yoy_streak_quarters"] = streak
        gms = [(str(q.get("period_label") or q.get("period_end") or ""), v) for q in quarterly_rows[:8] if (v := safe_float(q.get("gross_margin"))) is not None]
        if len(gms) >= 2:
            pk_lbl, pk_gm = max(gms, key=lambda x: x[1])
            q_meta["gm_peak_quarter"] = pk_lbl
            q_meta["gm_peak_pct"] = round(pk_gm * 100.0, 2)
            q_meta["gm_latest_pct"] = round(gms[0][1] * 100.0, 2)
            q_meta["gm_vs_peak_bps"] = round((gms[0][1] - pk_gm) * 10000.0, 1)
        ems = [(str(q.get("period_label") or q.get("period_end") or ""), v) for q in quarterly_rows[:8] if (v := safe_float(q.get("ebit_margin"))) is not None]
        if len(ems) >= 2:
            pk_lbl, pk_em = max(ems, key=lambda x: x[1])
            q_meta["ebit_margin_peak_quarter"] = pk_lbl
            q_meta["ebit_margin_peak_pct"] = round(pk_em * 100.0, 2)
            q_meta["ebit_margin_latest_pct"] = round(ems[0][1] * 100.0, 2)
            q_meta["ebit_margin_vs_peak_bps"] = round((ems[0][1] - pk_em) * 10000.0, 1)
        # LTM vs LTM-1Y revenue momentum when 8 consecutive quarters exist.
        if len(quarterly_rows) >= 8:
            ltm_cur_rev = _sum_col(quarterly_rows[:4], "revenue")
            ltm_prv_rev = _sum_col(quarterly_rows[4:8], "revenue")
            if ltm_cur_rev is not None and ltm_prv_rev is not None and ltm_prv_rev > 0:
                q_meta["ltm_vs_prior_ltm_rev_growth"] = round(ltm_cur_rev / ltm_prv_rev - 1.0, 4)

    return {
        "has_ebit_basis_break": has_ebit_basis_break,
        "operating_trends": op_trends,
        "ratio_trends": ratio_trends,
        "quarterly_momentum": q_meta,
    }
