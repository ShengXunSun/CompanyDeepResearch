"""Canonical Markdown financial tables and CEO collection brief renderer."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from .io_utils import safe_float, sanitize_untrusted_text
from .model import AssetComponent, CompanyAnatomy

_SYM = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "CNY": "¥",
    "RMB": "¥",
    "HKD": "HK$",
    "CAD": "C$",
}


def _scale(vals: Sequence[float | None]) -> tuple[float, str]:
    pk = max((abs(v) for v in vals if v is not None), default=0.0)
    if pk >= 1e6:
        return 1e6, "millions"
    if pk >= 1e3:
        return 1e3, "thousands"
    return 1.0, "units"


def _fmt(v: Any, kd: str, div: float = 1e6) -> str:
    if kd == "s":
        return str(v) if v not in (None, "") else "-"
    x = safe_float(v)
    if x is None:
        return "-"
    if kd == "n":
        scaled = x / div
        return f"{scaled:,.0f}" if abs(scaled) >= 1000 else f"{scaled:,.1f}"
    if kd == "p":
        return f"{x * 100:.1f}%"
    if kd == "p1":
        return f"{x:.1f}%"
    if kd == "x":
        return f"{x:.2f}x"
    if kd == "d":
        return f"{x:.1f}d"
    if kd == "y":
        return f"{x:.1f}y"
    if kd == "f2":
        return f"{x:.2f}"
    return f"{x:.1f}"


def _tbl(hs: Sequence[str], rs: Sequence[Sequence[Any]], al: Sequence[str] | None = None) -> str:
    if not rs:
        return "_No rows._\n"
    align = list(al) if al else [":---" if idx == 0 else "---:" for idx in range(len(hs))]
    header = "| " + " | ".join(hs) + " |"
    divider = "| " + " | ".join(align) + " |"
    body = [
        "| " + " | ".join(str(cell).replace("|", "\\|") for cell in row) + " |"
        for row in rs
    ]
    return "\n".join([header, divider, *body]) + "\n"


def _grid(rs: Sequence[dict[str, Any]], sp: str, div: float) -> str:
    cols = [tuple(col.split(":")) for col in sp.split(",")]
    headers = [h for h, _, _ in cols]
    rows = [[_fmt(r.get(k), kd, div) for _, k, kd in cols] for r in rs]
    align = [":---" if kd == "s" else "---:" for _, _, kd in cols]
    return _tbl(headers, rows, align)


def _asset_rows(items: Sequence[AssetComponent], div: float) -> list[list[str]]:
    return [
        [
            item.name,
            _fmt(item.carrying_amount, "n", div),
            _fmt(item.pct_of_total_assets, "p1"),
            _fmt(item.yoy_pct, "p1"),
            item.note or "-",
        ]
        for item in items
    ]


def _render_asset_anatomy_section(anatomy: CompanyAnatomy, sym: str, div: float, tag: str) -> list[str]:
    aa = anatomy.asset_anatomy
    if aa is None:
        return []
    has_data = any(
        (
            aa.total_assets is not None,
            aa.current_assets_breakdown,
            aa.inventory_breakdown,
            aa.ppe_breakdown,
            aa.non_current_breakdown,
            aa.facilities,
        )
    )
    if not has_data:
        return []

    m = lambda v: f"{sym}{_fmt(v, 'n', div)}" if safe_float(v) is not None else "-"
    src_tag = f" | Source `{aa.source}`" if aa.source else ""
    out = [
        f"## 4. Granular Balance-Sheet Asset & PP&E Anatomy {tag}\n",
        (
            f"- As of `{aa.as_of or '-'}`{src_tag} | Total Assets {m(aa.total_assets)} | "
            f"Current {m(aa.current_assets_total)} | Non-Current {m(aa.non_current_assets_total)}"
        ),
        (
            f"- Gross PP&E {m(aa.gross_ppe)} | Accum. Depr. {m(aa.accumulated_depreciation)} | "
            f"Net PP&E {m(aa.net_ppe)} | % Depreciated {_fmt(aa.ppe_depreciated_pct, 'p1')} | "
            f"CIP % Gross PP&E {_fmt(aa.cip_pct_of_gross_ppe, 'p1')} | "
            f"Est. Remaining Life {_fmt(aa.estimated_remaining_life_yrs, 'y')}\n"
        ),
    ]

    headers = ["Component", f"Amount ({aa.currency})", "% Total Assets", "YoY %", "Note"]
    align = [":---", "---:", "---:", "---:", ":---"]

    if aa.current_assets_breakdown:
        out += ["### 4A. Current Assets Breakdown\n", _tbl(headers, _asset_rows(aa.current_assets_breakdown, div), align)]
    if aa.inventory_breakdown:
        out += ["### 4B. Inventory Tiers\n", _tbl(headers, _asset_rows(aa.inventory_breakdown, div), align)]
    if aa.ppe_breakdown:
        out += ["### 4C. PP&E Classes & Asset Age\n", _tbl(headers, _asset_rows(aa.ppe_breakdown, div), align)]
    if aa.non_current_breakdown:
        out += ["### 4D. Non-Current Assets Breakdown\n", _tbl(headers, _asset_rows(aa.non_current_breakdown, div), align)]
    if aa.facilities:
        fac_rows = [
            [
                f.name,
                f.asset_class,
                f.location or "-",
                f.ownership,
                f.capacity_or_scale or "-",
                f.status or "-",
            ]
            for f in aa.facilities
        ]
        out += [
            "### 4E. Physical Facilities Footprint\n",
            _tbl(["Facility", "Class", "Location", "Ownership", "Capacity / Scale", "Status"], fac_rows, [":---"] * 6),
        ]
    return out


def _fmt_delta(v: Any, kd: str, div: float = 1e6) -> str:
    x = safe_float(v)
    if x is None:
        return "-"
    sign = "+" if x > 0 else ""
    if kd == "p":
        return f"{sign}{x * 100:.1f}pp"
    if kd == "p1":
        return f"{sign}{x:.1f}pp"
    if kd == "x":
        return f"{sign}{x:.2f}x"
    if kd == "d":
        return f"{sign}{x:.1f}d"
    if kd == "f2":
        return f"{sign}{x:.2f}"
    if kd == "n":
        scaled = x / div
        return f"{sign}{scaled:,.0f}" if abs(scaled) >= 1000 else f"{sign}{scaled:,.1f}"
    return f"{sign}{x:.1f}"


def _render_financial_ratios_section(anatomy: CompanyAnatomy, div: float) -> list[str]:
    fr = anatomy.financial_ratios or {}
    rows = fr.get("years") if isinstance(fr, dict) else None
    if not isinstance(rows, list) or not rows:
        return []

    lat = fr.get("latest") if isinstance(fr.get("latest"), dict) else {}
    interim_note = (
        f"- Latest Period `{lat.get('fy_label') or '-'}` (Interim/LTM; Balance Sheet as of `{lat.get('bs_as_of') or '-'}`; "
        f"prior audited fiscal years shown below for multi-year comparison)\n"
        if fr.get("latest_is_interim")
        else ""
    )
    out = [
        "## 5. CEO & CFO Financial Ratio Scorecard\n",
        *([interim_note] if interim_note else []),
        "### 5A. 5-Step DuPont Decomposition\n",
        _grid(
            rows,
            (
                "Period:fy_label:s,ROE:roe:p,ROA:roa:p,Tax Burden:tax_burden:x,"
                "Int. Burden:interest_burden:x,EBIT Margin:ebit_margin:p,"
                "Asset Turn.:asset_turnover:x,Fin. Lev.:financial_leverage:x,"
                "DuPont Check:dupont_check_roe:p"
            ),
            div,
        ),
        "### 5B. Liquidity & Working-Capital Efficiency\n",
        _grid(
            rows,
            (
                "Period:fy_label:s,Curr.:current_ratio:x,Quick:quick_ratio:x,Cash:cash_ratio:x,"
                "NWC % Rev:nwc_pct_revenue:p1,Def. Int.:defensive_interval_days:d,"
                "DSO:dso:d,DIO:dio:d,DPO:dpo:d,CCC:ccc:d,"
                "Inv Turn:inventory_turnover:x,AR Turn:receivables_turnover:x,"
                "FA Turn:fixed_asset_turnover:x,FG Share:finished_goods_share_pct:p1"
            ),
            div,
        ),
        "### 5C. Solvency, Coverage & Early-Warning Signals\n",
        _grid(
            rows,
            (
                "Period:fy_label:s,Debt/Eq:debt_to_equity:x,Debt/Cap:debt_to_capital:p,"
                "Debt/EBITDA:debt_to_ebitda:x,NetDebt/EBITDA:net_debt_to_ebitda:x,"
                "CFO/Debt:cfo_to_debt:x,FFO/Debt:ffo_to_debt:x,"
                "EBIT/Int:interest_coverage_ebit:x,EBITDA/Int:interest_coverage_ebitda:x,"
                "ST Debt %:short_term_debt_pct:p1,CapEx/D&A:capex_to_da:x,"
                "CapEx % Rev:capex_pct_revenue:p1,Sloan Accrual:sloan_accrual_ratio:p,"
                "Altman Z'':altman_z_double_prime:f2,Altman Band:altman_zone:s"
            ),
            div,
        ),
    ]

    pb = fr.get("peer_benchmarks") if isinstance(fr.get("peer_benchmarks"), dict) else {}
    pb_metrics = pb.get("metrics") if isinstance(pb.get("metrics"), list) else []
    peer_names = [str(n) for n in (pb.get("peer_names") or [])]
    if pb_metrics and peer_names:
        t_name = str(pb.get("target_name") or anatomy.identity.company_name)
        t_per = str(pb.get("target_period") or "Latest")
        t_bs = str(pb.get("target_bs_as_of") or "")
        p_per_map = pb.get("peer_periods") if isinstance(pb.get("peer_periods"), dict) else {}
        p_bs_map = pb.get("peer_bs_dates") if isinstance(pb.get("peer_bs_dates"), dict) else {}
        out_peers = set(pb.get("outlier_peers") or [])
        has_ex_out = any(m.get("peer_median_ex_outliers") is not None for m in pb_metrics)
        per_tags = ", ".join(
            f"{pn} ({p_per_map.get(pn) or 'Latest'}{f', BS {p_bs_map[pn]}' if p_bs_map.get(pn) else ''}{', Outlier' if pn in out_peers else ''})"
            for pn in peer_names
        )
        t_tag = f"{t_name} ({t_per}{f', BS {t_bs}' if t_bs else ''})"
        headers = [
            "Ratio",
            f"{t_name} ({t_per})",
            *peer_names,
            "Peer Median",
            *(["Med. (ex-Out.)"] if has_ex_out else []),
            "vs. Median",
            "Signal",
        ]
        pb_rows = []
        for m in pb_metrics:
            kd = str(m.get("format") or "f2")
            tv_str = _fmt(m.get("target_value"), kd, div)
            if tv_str != "-" and m.get("target_is_fy_fallback"):
                tv_str += "*"
            if tv_str != "-" and m.get("basis_break_warning"):
                tv_str += " [Basis]"
            pvals = m.get("peer_values") if isinstance(m.get("peer_values"), dict) else {}
            p_fb_set = set(m.get("peer_fy_fallback_names") or [])
            peer_cells = []
            for pn in peer_names:
                c = _fmt(pvals.get(pn), kd, div)
                if c != "-" and pn in p_fb_set:
                    c += "*"
                peer_cells.append(c)
            pb_rows.append(
                [
                    str(m.get("label") or m.get("metric")),
                    tv_str,
                    *peer_cells,
                    _fmt(m.get("peer_median"), kd, div),
                    *([_fmt(m.get("peer_median_ex_outliers"), kd, div)] if has_ex_out else []),
                    _fmt_delta(m.get("delta_vs_median"), kd, div),
                    str(m.get("comparison_signal") or "-"),
                ]
            )
        num_cols = len(peer_names) + (4 if has_ex_out else 3)
        out += [
            "### 5D. Target vs. Peer Ratio Benchmark Matrix\n",
            f"- Target: {t_tag} | Peers: {per_tags}\n",
            "- Legend: `*` = audited FY fallback where interim line is undisclosed; `[Basis]` = target EBIT basis break (`ebit_basis_divergence`); medians exclude target.\n",
            _tbl(headers, pb_rows, [":---"] + ["---:"] * num_cols + [":---"]),
        ]
        for note in pb.get("peer_notes") or []:
            out.append(f"- Peer comparability note: {note}\n")

    td = fr.get("trend_diagnostics") if isinstance(fr.get("trend_diagnostics"), dict) else {}
    op_tr = td.get("operating_trends") if isinstance(td.get("operating_trends"), list) else []
    ra_tr = td.get("ratio_trends") if isinstance(td.get("ratio_trends"), list) else []
    qm = td.get("quarterly_momentum") if isinstance(td.get("quarterly_momentum"), dict) else {}
    if op_tr or ra_tr:
        out.append("### 5E. Multi-Year Trend & Ratio Trajectory Diagnostics\n")
        if td.get("has_ebit_basis_break"):
            out.append("- Basis-break alert: EBIT-linked rows are tagged `basis_break` because LTM quarterly EBIT and audited FY EBIT use divergent accounting bases.\n")
        if qm:
            bits = []
            if qm.get("yoy_streak_quarters"):
                bits.append(
                    f"Quarterly YoY revenue streak: {qm['yoy_streak_quarters']} consecutive "
                    f"{qm.get('yoy_streak_direction', '')} quarter(s) (latest {qm.get('latest_quarter', '')}: "
                    f"{_fmt(qm.get('latest_yoy_rev_growth'), 'p')})"
                )
            if qm.get("ltm_vs_prior_ltm_rev_growth") is not None:
                bits.append(f"LTM vs Prior-LTM rev growth: {_fmt(qm.get('ltm_vs_prior_ltm_rev_growth'), 'p')}")
            if qm.get("gm_vs_peak_bps") is not None:
                bits.append(
                    f"GM vs recent peak ({qm.get('gm_peak_quarter', '')} {qm.get('gm_peak_pct', 0):.1f}%): "
                    f"{qm['gm_vs_peak_bps']:+.0f} bps"
                )
            if qm.get("ebit_margin_vs_peak_bps") is not None:
                bits.append(
                    f"EBIT margin vs recent peak ({qm.get('ebit_margin_peak_quarter', '')} {qm.get('ebit_margin_peak_pct', 0):.1f}%): "
                    f"{qm['ebit_margin_vs_peak_bps']:+.0f} bps"
                )
            if bits:
                out.append("- " + " | ".join(bits) + "\n")

        def _trend_tbl(items: list[dict[str, Any]], heading: str) -> list[str]:
            if not items:
                return []
            t_rows = []
            for it in items:
                kd = str(it.get("format") or "f2")
                fy_chg = (
                    f"{it['fy_cagr_pct']:+.1f}% CAGR"
                    if it.get("fy_cagr_pct") is not None
                    else _fmt_delta(it.get("fy_delta"), kd, div)
                )
                ltm_chg = (
                    f"{it['ltm_vs_fy_pct']:+.1f}%"
                    if it.get("ltm_vs_fy_pct") is not None
                    else _fmt_delta(it.get("ltm_vs_fy_delta"), kd, div)
                )
                t_rows.append(
                    [
                        str(it.get("label") or it.get("metric")),
                        f"{it.get('start_period') or '-'}: {_fmt(it.get('start_value'), kd, div)}",
                        f"{it.get('latest_fy_period') or '-'}: {_fmt(it.get('latest_fy_value'), kd, div)}",
                        _fmt(it.get("ltm_value"), kd, div),
                        fy_chg,
                        ltm_chg,
                        str(it.get("trajectory") or "-"),
                        str(it.get("health_direction") or "-"),
                    ]
                )
            return [
                f"#### {heading}\n",
                _tbl(
                    ["Metric", "Start", "Latest FY", "LTM / Interim", "FY Change", "LTM vs. FY", "Trajectory", "Health"],
                    t_rows,
                    [":---", "---:", "---:", "---:", "---:", "---:", ":---", ":---"],
                ),
            ]

        out.extend(_trend_tbl(op_tr, "Operating P&L & Cash-Flow Trajectories"))
        out.extend(_trend_tbl(ra_tr, "Multi-Year CFO Ratio Trajectories"))

    return out


def _render_peers_section(anatomy: CompanyAnatomy) -> list[str]:
    if not anatomy.competition or not anatomy.competition.peers:
        return []

    peers = anatomy.competition.peers
    yr = peers[0].periods[-1] if peers[0].periods else "Lat"
    last_val = lambda xs: xs[-1] if xs else None

    def fmt_ltm(p: Any) -> str:
        val = p.ltm_revenue_comp_ccy if p.ltm_revenue_comp_ccy is not None else p.ltm_revenue
        ccy = (p.comparison_currency or p.currency) if p.ltm_revenue_comp_ccy is not None else p.currency
        if val is None:
            return "-"
        d, u = _scale([val])
        tag = " [FY]" if p.ltm_method == "fy_fallback" else ""
        return f"{_SYM.get(ccy, ccy + ' ')}{_fmt(val, 'n', d)} ({u[0].upper()}){tag}"

    prows = []
    fx_notes: list[str] = []
    for p in peers:
        comp_ccy = p.comparison_currency or p.currency
        native_idx = last_val(p.indexed_revenue_native)
        if native_idx is None:
            native_idx = last_val(p.indexed_revenue)
        prows.append(
            [
                f"**{p.ticker}**" if p.is_target else p.ticker,
                p.name,
                p.currency,
                comp_ccy,
                p.fx_translation_method or "native_unadjusted",
                p.ltm_method or "-",
                fmt_ltm(p),
                _fmt(p.ltm_ebit_margin_pct, "p1"),
                _fmt(p.ltm_indexed_revenue if p.ltm_indexed_revenue is not None else last_val(p.indexed_revenue), "r"),
                _fmt(last_val(p.indexed_revenue), "r"),
                _fmt(native_idx, "r"),
                _fmt(last_val(p.gross_margin_pct), "p1"),
                _fmt(last_val(p.ebit_margin_pct), "p1"),
                _fmt(last_val(p.roic_pct), "p1"),
                _fmt(p.ltm_ccc_days, "d"),
                _fmt(p.ltm_capex_pct_revenue, "p1"),
            ]
        )
        if p.fx_translation_method == "ias21_period_avg" and p.fx_rates_used:
            pairs = ", ".join(f"{k}={v:.6f}" for k, v in sorted(p.fx_rates_used.items()))
            ltm_bit = f", LTM={p.ltm_fx_rate_used:.6f} ({p.ltm_fx_method})" if p.ltm_fx_rate_used else ""
            fx_notes.append(f"`{p.ticker}` ({p.currency}->{comp_ccy}: {pairs}{ltm_bit})")

    out = [
        "## 6. FX-Adjusted Calendarized Peers\n",
        _tbl(
            [
                "Ticker",
                "Company Name",
                "Rep. CCY",
                "Comp. CCY",
                "FX Method",
                "LTM Basis",
                "LTM Rev",
                "LTM EBIT",
                "LTM FX Idx",
                f"{yr} FX Idx",
                f"{yr} Nat Idx",
                f"{yr} GM",
                f"{yr} EBIT",
                f"{yr} ROIC",
                "CCC",
                "CapEx %",
            ],
            prows,
            [":---"] * 6 + ["---:"] * 10,
        ),
    ]
    if fx_notes:
        out.append("- IAS 21 Period-Avg FX Multipliers: " + " | ".join(fx_notes) + "\n")
    return out


def render_financial_tables_markdown(anatomy: CompanyAnatomy) -> str:
    """Render audited FY, quarterly, LTM, ROIC, asset anatomy, ratio scorecard, peer, and drift Markdown tables."""
    a = anatomy
    i, ann, qtrs, ltm = a.identity, a.annual_summary, a.quarterly_summary, a.ltm_summary
    ccy = i.financial_currency or "USD"
    sym = _SYM.get(ccy, f"{ccy} ")
    scale_vals = [
        safe_float(r.get(k))
        for r in (*ann[:5], *qtrs[:4], *([ltm] if ltm else []))
        for k in ("revenue", "ebit", "cfo", "cash", "total_debt", "total_assets")
    ]
    div, unit = _scale(scale_vals)
    tag = f"({ccy} in {unit})"
    g = lambda rs, sp: _grid(rs, sp, div)

    out = [
        f"# Financial Anatomy: {i.company_name} ({i.ticker})\n",
        f"- Cut-Off `{a.data_cutoff_date}` | CCY `{ccy}` | Ann `{a.financial_anatomy_source}` | Qtr `{a.quarterly_anatomy_source}`\n",
        f"## 1. Latest Quarter & LTM Run-Rate {tag}\n",
    ]
    if ltm or qtrs:
        lq = qtrs[0] if qtrs else {}
        if ltm:
            formula = f" (`{ltm['provenance_formula']}`)" if ltm.get("provenance_formula") else ""
            out.append(f"- LTM `{ltm.get('ltm_method', '?')}` as of `{ltm.get('as_of', '-')}`{formula}\n")
        qc = f"Qtr ({lq.get('period_label') or lq.get('period_end', '-')})" if lq else "Latest Qtr"
        lc = f"LTM ({ltm.get('as_of', '-')})" if ltm else "LTM"
        ms = (
            "Revenue:revenue:n,Gross Profit:gross_profit:n,Gross Margin:gross_margin:p,R&D:rd:n,"
            "EBIT:ebit:n,EBIT Margin:ebit_margin:p,Net Income:net_income:n,Net Margin:net_margin:p,"
            "CFO:cfo:n,CapEx:capex:n,Stmt FCF:statement_fcf:n,FCF ex-SBC:true_fcf_ex_sbc:n,"
            "Cash:cash:n,Total Debt:total_debt:n,Net Cash:net_cash:n"
        )
        rows_1 = [
            [lbl, _fmt(lq.get(k), kd, div) if lq else "-", _fmt(ltm.get(k), kd, div) if ltm else "-"]
            for lbl, k, kd in (item.split(":") for item in ms.split(","))
        ]
        out.append(_tbl(["Metric", qc, lc], rows_1))
    else:
        out.append("_No quarterly/LTM data._\n")

    out += [
        f"## 2. Recent Quarters (Up to 8Q) {tag}\n",
        (
            g(
                qtrs[:8],
                "Qtr:period_label:s,End:period_end:s,Rev:revenue:n,YoY:rev_growth_yoy:p,QoQ:rev_growth_qoq:p,"
                "GM:gross_margin:p,EBIT:ebit:n,EBIT%:ebit_margin:p,CFO:cfo:n,FCF:statement_fcf:n,"
                "Cash:cash:n,Debt:total_debt:n",
            )
            if qtrs
            else "_No quarterly rows._\n"
        ),
        f"## 3. Audited Multi-Year P&L, ROIC, QoE & Capital Allocation {tag}\n",
    ]
    if ann:
        rg, qg, cg = (a.roic_tree or {}).get, (a.qoe or {}).get, (a.capital_allocation or {}).get
        m = lambda v: f"{sym}{_fmt(v, 'n', div)}"
        cp = lambda k: f"{m(cg(k))} ({_fmt(cg(k.split('_')[0] + '_pct'), 'p')})"
        sc = (
            ("Stmt FCF", m(qg("latest_statement_fcf")), "Cumul. CFO", m(cg("cfo"))),
            ("FCF ex-SBC", m(qg("latest_true_fcf_ex_sbc")), "Equity / Net Debt", f"{m(cg('equity_issuance'))} / {m(cg('net_debt_flow'))}"),
            ("CFO/EBITDA", _fmt(qg("latest_cfo_to_ebitda"), "x"), "Total Cash Sources", m(cg("total_sources"))),
            ("Cum CFO/EBITDA", _fmt(qg("cumulative_cfo_to_ebitda"), "x"), "CapEx", cp("capex")),
            ("FCF/NI", _fmt(qg("latest_fcf_to_ni"), "x"), "Buybacks / Divs", f"{cp('buybacks')} / {cp('dividends_paid')}"),
            ("Cum FCF/NI", _fmt(qg("cumulative_fcf_to_ni"), "x"), "Acq. / Unalloc. Build", f"{cp('acquisitions')} / {m(cg('net_investments_and_cash_build'))}"),
        )
        out += [
            "### 3A. Audited P&L & Cash Flows\n",
            g(
                ann,
                "FY:fy_label:s,End:fy_end:s,Rev:revenue:n,YoY:rev_growth_yoy:p,GM:gross_margin:p,R&D:rd:n,"
                "EBIT:ebit:n,EBIT%:ebit_margin:p,NI:net_income:n,CFO:cfo:n,CapEx:capex:n,"
                "FCF:statement_fcf:n,FCF-SBC:true_fcf_ex_sbc:n,Cash:cash:n,Debt:total_debt:n",
            ),
            "### 3B. ROIC & Working Capital (Calculated Assumptions Disclosed)\n",
            (
                f"- Total-Cap ROIC: Avg {_fmt(rg('avg_roic'), 'p')} | Med {_fmt(rg('median_roic'), 'p')} | "
                f"Lat {_fmt(rg('latest_roic'), 'p')} | R&D-Adj {_fmt(rg('latest_roic_intangible_adj'), 'p')} | "
                f"Operating ROIC (ex-LT Inv.): Med {_fmt(rg('median_roic_operating'), 'p')} | Lat {_fmt(rg('latest_roic_operating'), 'p')}"
            ),
            (
                f"- Calculated inputs (separate from filing-reported amounts): Operating Cash estimated at 2.0% of revenue; "
                f"NOPAT tax rate uses reported effective tax bounded to 0%-45% (21.0% fallback when unavailable). "
                f"Latest tax used {_fmt(rg('latest_roic_tax_rate_used'), 'p')} (`{rg('latest_roic_tax_rate_basis') or 'unknown'}`); "
                f"21% fallback years: {', '.join((rg('assumptions') or {}).get('fallback_21pct_years') or []) or 'none'}; "
                f"clamped years: {', '.join((rg('assumptions') or {}).get('clamped_tax_years') or []) or 'none'}.\n"
            ),
            g(
                ann,
                "FY:fy_label:s,EffTax:effective_tax_rate:p,TaxUsed:roic_tax_rate_used:p,TaxBasis:roic_tax_rate_basis:s,"
                "OpCash(2%Est):operating_cash:n,NOPAT:nopat:n,InvCap:invested_capital:n,OpIC:operating_invested_capital:n,"
                "TotROIC:roic:p,OpROIC:roic_operating:p,R&D-Adj:roic_intangible_adj:p,DSO:dso:d,DIO:dio:d,DPO:dpo:d,CCC:ccc:d,PP&E:ppe_turns:x",
            ),
            f"### 3C. QoE & Capital Allocation ({cg('years_covered') or len(ann)}Y)\n",
            _tbl(["QoE", "Value", "Allocation", "Cumulative (% Dep)"], sc, [":---", "---:", ":---", "---:"]),
        ]
        ca_notes: list[str] = []
        cc_basis = cg("cash_change_basis")
        cc_yrs = cg("cash_change_years")
        crf = cg("cash_reconciliation_flows") if isinstance(cg("cash_reconciliation_flows"), dict) else {}
        if cc_basis:
            if cc_basis == "full_window_with_opening_cash":
                ca_notes.append(
                    f"- Cash-change alignment: `{cc_basis}` ({cc_yrs}Y; Cash Change {m(cg('cash_change'))} "
                    f"vs prior opening cash {m(cg('opening_cash_prior'))} matches full {cg('years_covered') or len(ann)}Y window)"
                )
            elif cc_basis == "matched_interval_trimmed_flows":
                ca_notes.append(
                    f"- Cash-change alignment: `{cc_basis}` ({cc_yrs}Y; Cash Change {m(cg('cash_change'))}; "
                    f"matched {cc_yrs}Y flows -> Sources {m(crf.get('matched_interval_sources'))}, "
                    f"Deployed {m(crf.get('matched_interval_deployed'))}, "
                    f"Unallocated {m(crf.get('matched_interval_unallocated'))})"
                )
            else:
                ca_notes.append(f"- Cash-change alignment: `{cc_basis}` ({cc_yrs or 0}Y)")
        cov_counts = cg("coverage_counts") if isinstance(cg("coverage_counts"), dict) else {}
        partial_lines = [str(k) for k in (cg("partial_lines") or [])]
        n_cov_yrs = cg("years_covered") or len(ann)
        if partial_lines:
            p_desc = ", ".join(f"{k} ({cov_counts.get(k, '?')}/{n_cov_yrs}Y)" for k in partial_lines)
            ca_notes.append(f"- Partial capital-allocation line coverage (<{n_cov_yrs}Y): {p_desc}")
        elif cov_counts:
            reported_lines = [f"{k}={cnt}/{n_cov_yrs}Y" for k, cnt in cov_counts.items() if cnt]
            if reported_lines:
                ca_notes.append(f"- Line coverage counts: {', '.join(reported_lines)}")
        if ca_notes:
            out.append("\n".join(ca_notes) + "\n")
    else:
        out.append("_No annual rows._\n")

    out.extend(_render_asset_anatomy_section(a, sym, div, tag))
    out.extend(_render_financial_ratios_section(a, div))
    out.extend(_render_peers_section(a))

    if a.drift_events:
        out += [
            "## 7. Drift Events\n",
            _tbl(
                ["Period", "Type", "Subject", "Detail", "Prov"],
                [[d.period, d.drift_type, d.subject, d.detail, d.prov_id or "-"] for d in a.drift_events],
                [":---"] * 5,
            ),
        ]

    assump_rows: list[list[str]] = []
    rt_assump = (a.roic_tree or {}).get("assumptions") if isinstance(a.roic_tree, dict) else None
    if isinstance(rt_assump, dict):
        assump_rows.append([
            "Required operating cash",
            "2.0% of revenue heuristic (not filing-reported)",
            "All annual ROIC rows",
            "Affects excess cash, Invested Capital, and ROIC",
        ])
        fb_yrs = ", ".join(rt_assump.get("fallback_21pct_years") or []) or "none"
        cl_yrs = ", ".join(rt_assump.get("clamped_tax_years") or []) or "none"
        assump_rows.append([
            "NOPAT tax rate rule",
            "Effective tax bounded 0%-45%; 21.0% fallback when missing",
            f"Fallback: {fb_yrs}; Clamped: {cl_yrs}",
            "Affects NOPAT and ROIC",
        ])
        ml_yrs = ", ".join(rt_assump.get("missing_lt_investments_years") or []) or "none"
        assump_rows.append([
            "Missing long-term investments",
            "Treated as zero when untagged in source feed",
            ml_yrs,
            "Sets Operating IC equal to Total Invested Capital in affected years",
        ])
        if (a.roic_tree or {}).get("latest_roic_intangible_adj") is not None:
            assump_rows.append([
                "R&D capitalization sensitivity",
                "3-year straight-line R&D amortization schedule",
                "Trailing 3-year R&D window",
                "Produces R&D-adjusted ROIC sensitivity only",
            ])
    if a.ltm_summary:
        assump_rows.append([
            "LTM normalization",
            str(a.ltm_summary.get("ltm_method") or "derived"),
            str(a.ltm_summary.get("as_of") or "-"),
            str(a.ltm_summary.get("provenance_formula") or "Derived trailing 12-month flows"),
        ])
    fr_dict = a.financial_ratios if isinstance(a.financial_ratios, dict) else {}
    lat_roic_assump = fr_dict.get("latest_roic_assumptions")
    if not isinstance(lat_roic_assump, dict) or not lat_roic_assump:
        lat_row = fr_dict.get("latest")
        if isinstance(lat_row, dict) and lat_row.get("roic_tax_rate_basis"):
            lat_roic_assump = {
                "period": lat_row.get("fy_label"),
                "bs_as_of": lat_row.get("bs_as_of"),
                "roic_tax_rate_used": lat_row.get("roic_tax_rate_used"),
                "roic_tax_rate_basis": lat_row.get("roic_tax_rate_basis"),
                "operating_cash_assumption": lat_row.get("operating_cash_assumption"),
                "lt_investments_basis": lat_row.get("lt_investments_basis"),
            }
    if isinstance(lat_roic_assump, dict) and lat_roic_assump:
        p_lbl = str(lat_roic_assump.get("period") or "Latest")
        bs_ref = f" (BS {lat_roic_assump['bs_as_of']})" if lat_roic_assump.get("bs_as_of") else ""
        assump_rows.append([
            "Latest / LTM ROIC inputs",
            (
                f"Tax {_fmt(lat_roic_assump.get('roic_tax_rate_used'), 'p')} "
                f"(`{lat_roic_assump.get('roic_tax_rate_basis') or 'unknown'}`); "
                f"OpCash `{lat_roic_assump.get('operating_cash_assumption') or 'unknown'}`; "
                f"LT Inv `{lat_roic_assump.get('lt_investments_basis') or 'unknown'}`"
            ),
            f"{p_lbl}{bs_ref}",
            "Calculated tax, 2% operating-cash, and LT-investment inputs on latest/LTM ratio row",
        ])
    fr_pb = (a.financial_ratios or {}).get("peer_benchmarks") if isinstance(a.financial_ratios, dict) else None
    if isinstance(fr_pb, dict) and fr_pb.get("metrics"):
        fy_fb = [str(m.get("label") or m.get("metric")) for m in fr_pb["metrics"] if isinstance(m, dict) and m.get("target_is_fy_fallback")]
        assump_rows.append([
            "Peer FX and FY fallbacks",
            "IAS 21 period-average FX; '*' denotes audited FY fallback",
            f"Target FY fallbacks: {', '.join(fy_fb) or 'none'}",
            "Separates FX-adjusted growth and mixed-period peer ratios",
        ])
    if assump_rows:
        out += [
            "## 8. Assumptions & Adjustments Register\n",
            _tbl(
                ["Assumption or adjustment", "Rule or heuristic", "Scope / affected years", "Analytical effect"],
                assump_rows,
                [":---"] * 4,
            ),
        ]
    return "\n".join(out).rstrip() + "\n"


def render_collection_brief(anatomy: CompanyAnatomy, output_dir: Path) -> str:
    """Render concise CEO research brief with blueprint, freshness, asset/ratio highlights, and coverage audits."""
    a = anatomy
    i, bp, cov, ltm = a.identity, a.blueprint, a.coverage, a.ltm_summary
    ccy = i.financial_currency or "USD"
    sym = _SYM.get(ccy, f"{ccy} ")
    lfy = a.annual_summary[0]["fy_end"] if a.annual_summary else "none"
    lq = a.quarterly_summary[0]["period_end"] if a.quarterly_summary else "none"
    jl = lambda xs, f: ", ".join(f(c) for c in xs) or "none"

    ta = [c for c in cov if c.tier in ("A_zero_key", "A_optional_key") and c.state in ("fetched", "partial")]
    sk = [c for c in cov if c.state == "skipped_no_key"]
    tb = [c for c in cov if c.tier == "B_web_fallback"]
    tc = [c for c in cov if c.state == "unavailable_tier_c"]
    er = [c for c in cov if c.state == "error"]
    pdfs = sum(1 for c in cov if c.source_id.startswith(("pdf:", "pdf_table")))

    injection_hits: list[str] = []

    def _clean_ext(val: Any, ctx_label: str) -> str:
        cleaned, flags = sanitize_untrusted_text(str(val or ""))
        cleaned = " ".join(cleaned.splitlines()).strip()
        if flags:
            injection_hits.append(f"{ctx_label}: {', '.join(flags)}")
        return cleaned

    edgar_inj = (a.edgar_signals or {}).get("prompt_injection_flags") if isinstance(a.edgar_signals, dict) else None
    if isinstance(edgar_inj, dict):
        for sk_name, sflags in sorted(edgar_inj.items()):
            if sflags:
                injection_hits.append(f"sec_slice:{sk_name}: {', '.join(str(x) for x in sflags)}")

    safe_company = _clean_ext(i.company_name, "identity.company_name")
    ret_bit = f" | Retrieved `{a.retrieval_date}`" if a.retrieval_date and a.retrieval_date != a.data_cutoff_date else ""
    out = [
        f"# Collection Brief: {safe_company} ({i.ticker})\n\n## 1. Identity & Freshness\n",
        (
            f"- {safe_company} (`{i.ticker}`) | {i.exchange or '-'} | "
            f"`{i.listing_region}`/`{i.home_jurisdiction}` | ADR `{i.is_adr_or_fpi}` | "
            f"CIK `{i.sec_cik or 'none'}` (`{i.sec_form_family}`) | LEI `{i.lei or 'none'}` | "
            f"CCY `{i.trade_currency}`/`{i.financial_currency}`"
        ),
        (
            f"- Cut-Off `{a.data_cutoff_date}`{ret_bit} | FY `{lfy}` ({len(a.annual_summary)}Y) | "
            f"Qtr `{lq}` ({len(a.quarterly_summary)}Q) | LTM "
            + (f"`{ltm.get('ltm_method')}` ({ltm.get('as_of')})" if ltm else "none")
        ),
        (
            f"- `{len(a.facts)}` facts | `{len(a.provenance)}` prov | `{len(a.filing_slices)}` slices | "
            f"`{pdfs}` PDFs | `{len(a.charts)}` charts | `{len(a.drift_events)}` drift"
        ),
    ]

    if a.competition and a.competition.peers:
        peer_tags = [
            f"`{p.ticker}` ({p.currency}->{p.comparison_currency or p.currency}, {p.fx_translation_method or 'native'})"
            for p in a.competition.peers
        ]
        comp_ccys = sorted({p.comparison_currency or p.currency for p in a.competition.peers})
        out.append(f"- Peers (FX basis `{','.join(comp_ccys)}`): " + ", ".join(peer_tags))

    aa = a.asset_anatomy
    if aa is not None:
        div, unit = _scale([aa.total_assets, aa.gross_ppe, aa.net_ppe])
        m = lambda v: f"{sym}{_fmt(v, 'n', div)}" if safe_float(v) is not None else "-"
        src_lbl = f", `{aa.source}`" if aa.source else ""
        out.append(
            f"- Asset Anatomy ({ccy} in {unit}, `{aa.as_of or '-'}`{src_lbl}): "
            f"Gross PP&E {m(aa.gross_ppe)} | Net PP&E {m(aa.net_ppe)} | "
            f"Depreciated {_fmt(aa.ppe_depreciated_pct, 'p1')} | "
            f"CIP {_fmt(aa.cip_pct_of_gross_ppe, 'p1')} | "
            f"Rem. Life {_fmt(aa.estimated_remaining_life_yrs, 'y')} | "
            f"Facilities `{len(aa.facilities)}`"
        )

    lat_fr = (a.financial_ratios or {}).get("latest") if isinstance(a.financial_ratios, dict) else None
    if isinstance(lat_fr, dict) and lat_fr:
        z_val = _fmt(lat_fr.get("altman_z_double_prime"), "f2")
        z_zone = lat_fr.get("altman_zone")
        z_txt = f"{z_val} ({z_zone})" if z_zone else z_val
        bs_lbl = f", BS `{lat_fr.get('bs_as_of')}`" if lat_fr.get("is_interim") and lat_fr.get("bs_as_of") else ""
        out.append(
            f"- CFO Ratios (`{lat_fr.get('fy_label') or '-'}`{bs_lbl}): "
            f"ROE {_fmt(lat_fr.get('roe'), 'p')} | "
            f"Curr. Ratio {_fmt(lat_fr.get('current_ratio'), 'x')} | "
            f"Debt/EBITDA {_fmt(lat_fr.get('debt_to_ebitda'), 'x')} | "
            f"FFO/Debt {_fmt(lat_fr.get('ffo_to_debt'), 'x')} | "
            f"CapEx/D&A {_fmt(lat_fr.get('capex_to_da'), 'x')} | "
            f"Def. Int. {_fmt(lat_fr.get('defensive_interval_days'), 'd')} | "
            f"Sloan Accrual {_fmt(lat_fr.get('sloan_accrual_ratio'), 'p')} | "
            f"Altman Z'' {z_txt}"
        )
    pb_b = (a.financial_ratios or {}).get("peer_benchmarks") if isinstance(a.financial_ratios, dict) else None
    if isinstance(pb_b, dict) and pb_b.get("metrics"):
        out.append(
            f"- Peer Ratio Benchmarks: `{len(pb_b['metrics'])}` ratios benchmarked vs. "
            f"{', '.join(pb_b.get('peer_names') or [])} (Section 5D in `financial_anatomy_tables.md`)"
        )
    td_b = (a.financial_ratios or {}).get("trend_diagnostics") if isinstance(a.financial_ratios, dict) else None
    if isinstance(td_b, dict):
        all_tr = [
            it
            for grp in ("operating_trends", "ratio_trends")
            for it in (td_b.get(grp) or [])
            if isinstance(it, dict)
        ]
        imp = list(dict.fromkeys(str(it.get("label")) for it in all_tr if it.get("health_direction") == "improving" and it.get("trajectory") in ("inflecting_up", "inflecting_down", "rising", "falling")))
        det = list(dict.fromkeys(str(it.get("label")) for it in all_tr if it.get("health_direction") == "deteriorating" and it.get("trajectory") in ("inflecting_down", "inflecting_up", "falling", "rising")))
        bbrk = list(dict.fromkeys(str(it.get("label")) for it in all_tr if it.get("health_direction") == "basis_break"))
        if imp or det or bbrk:
            out.append(
                f"- Trajectory Health (Section 5E): Improving [{', '.join(imp[:6]) or 'none'}] | "
                f"Deteriorating [{', '.join(det[:6]) or 'none'}] | Basis-Break [{', '.join(bbrk[:5]) or 'none'}]"
            )

    cp = a.capital_plan
    if cp is not None:
        guidance_flag = "yes" if cp.disclosed_capex_guidance else "no"
        out.append(
            f"- Capital Plan (Zone-B, `{cp.as_of or '-'}`): present | "
            f"Guidance `{guidance_flag}` | CapEx Projects `{len(cp.capex_projects)}` | "
            f"Financing Plans `{len(cp.financing_plans)}`"
        )
    else:
        out.append("- Capital Plan (Zone-B): none (populate via overlay if disclosed)")

    out += [
        f"\n## 2. Blueprint & KPIs\n\n- **{bp.display_name}** (`{bp.archetype_id}` | `{bp.sector_family}` | `{bp.sub_model}`)",
        "- Limiting Steps:",
        *(f"  - {p}" for p in bp.limiting_step_prompts),
        "",
    ]
    if bp.paired_kpis:
        out.append(
            _tbl(
                ["Primary KPI", "Counter KPI", "Why Paired", "Source"],
                [[k.primary_kpi, k.counter_kpi, k.why_paired, k.authoritative_source] for k in bp.paired_kpis],
                [":---"] * 4,
            )
        )
    if a.registries:
        reg_rows = []
        for sid, s in sorted(a.registries.items()):
            clean_summary = _clean_ext(s.summary, f"registry:{sid}.summary") or "-"
            rej_bits = [
                f"{_clean_ext(r.get('candidate_name', '?'), f'registry:{sid}.rejected')} ({r.get('score', 0):.2f})"
                for r in s.rejected_samples[:3]
            ]
            for rec in s.records[:5]:
                if isinstance(rec, dict):
                    for rk, rv in rec.items():
                        if isinstance(rv, str) and rv:
                            _clean_ext(rv, f"registry:{sid}.{rk}")
            reg_rows.append(
                [
                    sid,
                    str(s.matched_count),
                    str(s.rejected_count),
                    f"{s.min_confidence:.2f}",
                    clean_summary,
                    "; ".join(rej_bits) or "-",
                ]
            )
        out += [
            "## 3. Entity-Resolution Audit\n",
            _tbl(
                ["Registry", "OK", "Rej", "Min", "Summary", "Rejected Samples"],
                reg_rows,
                [":---", "---:", "---:", "---:", ":---", ":---"],
            ),
        ]
    out += [
        f"## 4. Coverage & Blind Spots\n\n- Tier-A ({len(ta)}): {jl(ta, lambda c: f'`{c.source_id}` ({c.state},{c.records_count})')}",
        f"- Skipped Keys ({len(sk)}): {jl(sk, lambda c: f'`{c.source_id}` (`{c.env_var}`)')}",
        f"- Tier-B ({len(tb)}): {jl(tb, lambda c: f'`{c.source_id}`')}",
        f"- Tier-C ({len(tc)}): {jl(tc, lambda c: f'`{c.source_id}`')}",
    ]
    if er:
        out.append(f"- Errors ({len(er)}): {jl(er, lambda c: f'`{c.source_id}` ({_clean_ext(c.detail[:55], c.source_id)})')}")
    if injection_hits:
        dedup_hits = list(dict.fromkeys(injection_hits))
        out.append(f"- Untrusted-Text Sanitization Flags ({len(dedup_hits)}): {'; '.join(dedup_hits[:8])}")
    artifacts_tail = (
        (f", `charts/` ({len(a.charts)})" if a.charts else "")
        + (f", `evidence/slices/` ({len(a.filing_slices)})" if a.filing_slices else "")
    )
    out.append(
        f"\n## 5. Artifacts (`{output_dir}`)\n\n"
        f"- `company_anatomy.json`, `coverage_manifest.json`, `financial_anatomy_tables.md`, `collection_brief.md`"
        f"{artifacts_tail}"
    )
    return "\n".join(out).rstrip() + "\n"
