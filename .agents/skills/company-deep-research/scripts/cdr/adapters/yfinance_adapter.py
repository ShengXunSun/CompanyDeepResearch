"""Yahoo Finance financial statement & sanitized snapshot adapter for company-deep-research v2."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from ..blueprints import load_taxonomy_map
from ..io_utils import safe_float, sanitize_yfinance_info, utc_now_iso


def _norm_label(label: Any) -> str:
    return " ".join(str(label or "").strip().lower().split())


def _parse_col_date(col: Any) -> date | None:
    if isinstance(col, datetime):
        return col.date()
    if isinstance(col, date):
        return col
    if hasattr(col, "to_pydatetime"):
        try:
            return col.to_pydatetime().date()
        except (TypeError, ValueError, AttributeError):
            return None
    try:
        return date.fromisoformat(str(col).strip()[:10])
    except ValueError:
        return None


def _index_df(df: Any) -> tuple[dict[str, tuple[str, Any]], list[tuple[Any, date]]]:
    if df is None or getattr(df, "empty", True):
        return {}, []
    rows: dict[str, tuple[str, Any]] = {}
    for idx in df.index:
        norm = _norm_label(idx)
        if norm and norm not in rows:
            rows[norm] = (str(idx), df.loc[idx])
    cols = [(c, dt) for c in df.columns if (dt := _parse_col_date(c)) is not None]
    return rows, cols


def extract_yfinance_facts_from_dfs(
    ticker: str, currency: str, inc_a: Any, bs_a: Any, cf_a: Any,
    inc_q: Any = None, bs_q: Any = None, cf_q: Any = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """Pure converter turning annual and quarterly yfinance DataFrames into canonical facts."""
    tk, ccy = (ticker or "").strip().upper(), (currency or "USD").strip().upper() or "USD"
    metrics_cfg = load_taxonomy_map().get("metrics") or {}
    indexed = {("inc", "annual"): _index_df(inc_a), ("bs", "annual"): _index_df(bs_a), ("cf", "annual"): _index_df(cf_a), ("inc", "quarterly"): _index_df(inc_q), ("bs", "quarterly"): _index_df(bs_q), ("cf", "quarterly"): _index_df(cf_q)}
    facts, provenance, seen, url = [], {}, set(), f"https://finance.yahoo.com/quote/{tk}/financials"

    # Process annual before quarterly so overlapping instant balance-sheet dates prefer annual.
    for cadence in ("annual", "quarterly"):
        for metric, spec in metrics_cfg.items():
            if not isinstance(spec, dict) or not (stmts := spec.get("yfinance_statements")) or not (labels := spec.get("yfinance_labels")):
                continue
            kind, sign = str(spec.get("kind") or "additive_flow"), str(spec.get("sign") or "raw")
            unit = "shares" if spec.get("unit_type") == "shares" else "raw"
            for stmt in stmts:
                row_map, cols = indexed.get((str(stmt), cadence), ({}, []))
                if not row_map or not cols:
                    continue
                for label in labels:
                    if not (hit := row_map.get(_norm_label(label))):
                        continue
                    raw_label, series = hit
                    matched_any = False
                    for col_key, dt in cols:
                        pe = dt.isoformat()
                        pt = "INSTANT" if (kind == "instant" or str(stmt) == "bs") else ("FY" if cadence == "annual" else f"Q{(dt.month - 1) // 3 + 1}")
                        if (dkey := (str(metric), pt, pe)) in seen:
                            continue
                        if (raw_val := safe_float(series[col_key] if col_key in series else None)) is None:
                            continue
                        val = abs(raw_val) if sign == "abs" else raw_val
                        seen.add(dkey)
                        matched_any = True
                        pid = f"prov:yf:{tk}:{stmt}:{cadence}:{pe}:{metric}"
                        provenance[pid] = {"prov_id": pid, "source_type": "yfinance", "source_id": f"yfinance:{tk}:{stmt}_{cadence}", "source_url": url, "filing_form": f"yfinance_{cadence}", "filing_date": None, "excerpt": f"{stmt}:{raw_label}"}
                        facts.append({"fact_id": f"yf:{tk}:{metric}:{pt}:{pe}", "ticker": tk, "metric": str(metric), "value": val, "currency": ccy, "unit": unit, "period_start": None, "period_end": pe, "period_type": pt, "filed_at": None, "taxonomy": "yfinance", "filing_id": f"yf:{stmt}:{cadence}:{pe}", "is_restated": False, "as_reported_value": val, "prov_id": pid})
                    if matched_any:
                        break

    facts.sort(key=lambda f: (f["period_end"], f["metric"], f["period_type"]))
    return facts, provenance


def _safe_df(tk: Any, attr: str) -> Any:
    try:
        return getattr(tk, attr, None)
    except Exception:
        return None


def fetch_yfinance_data(ticker: str, *, include_quarterly: bool = True) -> dict[str, Any]:
    """Fetch strictly sanitized Yahoo Finance snapshot and annual/quarterly financial facts."""
    tk_u = (ticker or "").strip().upper()
    url = f"https://finance.yahoo.com/quote/{tk_u}"
    cov = lambda st, n, dt: [{"source_id": "yfinance", "label": "Yahoo Finance Financials & Snapshot", "tier": "A_zero_key", "state": st, "records_count": n, "detail": dt, "url": url, "fetched_at": utc_now_iso()}]
    try:
        import yfinance as yf
    except ImportError as exc:
        return {"snapshot": {}, "currency": "USD", "facts": [], "provenance": {}, "coverage": cov("error", 0, f"yfinance not installed: {exc}")}

    notes: list[str] = []
    tk = yf.Ticker(tk_u)
    try:
        raw_info = tk.info or {}
    except Exception as exc:
        raw_info = {}
        notes.append(f"info: {type(exc).__name__}")
    snapshot = sanitize_yfinance_info(raw_info)
    ccy = str(snapshot.get("financialCurrency") or snapshot.get("currency") or "USD").strip().upper()

    inc_a, bs_a, cf_a = _safe_df(tk, "income_stmt"), _safe_df(tk, "balance_sheet"), _safe_df(tk, "cashflow")
    inc_q, bs_q, cf_q = (_safe_df(tk, "quarterly_income_stmt"), _safe_df(tk, "quarterly_balance_sheet"), _safe_df(tk, "quarterly_cashflow")) if include_quarterly else (None, None, None)

    facts, prov = extract_yfinance_facts_from_dfs(tk_u, ccy, inc_a, bs_a, cf_a, inc_q, bs_q, cf_q)
    state = "fetched" if (snapshot and facts) else ("partial" if (snapshot or facts) else "error")
    return {"snapshot": snapshot, "currency": ccy, "facts": facts, "provenance": prov, "coverage": cov(state, len(facts), "; ".join(notes) or f"currency={ccy}, quarterly={include_quarterly}")}
