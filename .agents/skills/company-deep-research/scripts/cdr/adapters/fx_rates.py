"""IAS 21 period-average and spot FX rate adapter (ECB/Frankfurter primary, yfinance fallback)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

from ..io_utils import DiskCache, HttpClient, RateLimiter, safe_float

_FRANKFURTER_BASE = "https://api.frankfurter.dev/v1"
_ANNUAL_TTL_SECONDS = 7.0 * 86400.0
_LATEST_TTL_SECONDS = 86400.0
_PROVIDER_ALIAS = {"RMB": "CNY"}

# Currencies published in ECB reference rates (Frankfurter).
_ECB_CURRENCIES = frozenset(
    {
        "AUD", "BGN", "BRL", "CAD", "CHF", "CNY", "CZK", "DKK", "EUR", "GBP",
        "HKD", "HUF", "IDR", "ILS", "INR", "ISK", "JPY", "KRW", "MXN", "MYR",
        "NOK", "NZD", "PHP", "PLN", "RON", "SEK", "SGD", "THB", "TRY", "USD",
        "ZAR",
    }
)


def _norm_ccy(ccy: str) -> str:
    return (ccy or "USD").strip().upper() or "USD"


def _provider_ccy(ccy: str) -> str:
    norm = _norm_ccy(ccy)
    return _PROVIDER_ALIAS.get(norm, norm)


def _default_http() -> HttpClient:
    return HttpClient(
        user_agent="company-deep-research/2.0 (fx-rates)",
        rate_limiter=RateLimiter(0.1),
        timeout=10.0,
        max_retries=1,
    )


def _parse_years(years: Sequence[int | str]) -> list[int]:
    parsed: set[int] = set()
    for raw in years:
        text = str(raw).strip()[:4]
        if text.isdigit():
            yr = int(text)
            if 1990 <= yr <= 2100:
                parsed.add(yr)
    return sorted(parsed)


def _average_daily_usd_rates(
    rates_payload: dict[str, Any],
    target_years: set[int],
) -> dict[str, dict[str, float]]:
    """Average Frankfurter daily USD->CCY observations into calendar-year means."""
    buckets: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for dt_str, day_map in rates_payload.items():
        if not isinstance(day_map, dict) or len(dt_str) < 4 or not dt_str[:4].isdigit():
            continue
        yr = int(dt_str[:4])
        if yr not in target_years:
            continue
        yr_key = str(yr)
        for sym, raw_val in day_map.items():
            val = safe_float(raw_val)
            if val is not None and val > 0:
                buckets[str(sym).strip().upper()][yr_key].append(val)

    averages: dict[str, dict[str, float]] = {}
    for sym, by_yr in buckets.items():
        averages[sym] = {
            yr_key: sum(vals) / len(vals)
            for yr_key, vals in by_yr.items()
            if vals
        }
    return averages


def _fetch_frankfurter_annual_usd_rates(
    symbols: Sequence[str],
    sorted_years: Sequence[int],
    cache: DiskCache | None,
    http: HttpClient,
) -> dict[str, dict[str, float]]:
    """Fetch annual average USD->CCY rates from Frankfurter ECB timeseries."""
    req_syms = sorted({s for s in symbols if s and s != "USD"})
    if not req_syms or not sorted_years:
        return {}

    min_yr, max_yr = sorted_years[0], sorted_years[-1]
    year_set = set(sorted_years)
    csv_syms = ",".join(req_syms)
    cache_key = f"fx:frankfurter:annual:{min_yr}:{max_yr}:{csv_syms}"
    if cache is not None:
        cached = cache.get_json(cache_key, ttl_seconds=_ANNUAL_TTL_SECONDS)
        if isinstance(cached, dict):
            return {
                str(sym).upper(): {str(yr): float(v) for yr, v in yr_map.items() if safe_float(v)}
                for sym, yr_map in cached.items()
                if isinstance(yr_map, dict)
            }

    url = f"{_FRANKFURTER_BASE}/{min_yr}-01-01..{max_yr}-12-31?base=USD&symbols={csv_syms}"
    payload, err = http.get_json(url)
    if (not isinstance(payload, dict) or not isinstance(payload.get("rates"), dict)) and len(req_syms) > 1:
        # Non-ECB currencies (e.g., TWD, SAR) cause Frankfurter to reject the batch; retry ECB subset.
        ecb_only = [s for s in req_syms if s in _ECB_CURRENCIES]
        if ecb_only and ecb_only != req_syms:
            retry_csv = ",".join(ecb_only)
            retry_url = (
                f"{_FRANKFURTER_BASE}/{min_yr}-01-01..{max_yr}-12-31"
                f"?base=USD&symbols={retry_csv}"
            )
            payload, err = http.get_json(retry_url)

    if err or not isinstance(payload, dict) or not isinstance(payload.get("rates"), dict):
        return {}

    averages = _average_daily_usd_rates(payload["rates"], year_set)
    if cache is not None and averages:
        cache.set_json(cache_key, averages)
    return averages


def _fetch_yfinance_annual_usd_rate(
    provider_ccy: str,
    sorted_years: Sequence[int],
    cache: DiskCache | None,
) -> dict[str, float]:
    """Fallback daily close annual average USD->CCY via yfinance for non-ECB currencies."""
    if provider_ccy == "USD" or not sorted_years:
        return {}

    min_yr, max_yr = sorted_years[0], sorted_years[-1]
    cache_key = f"fx:yf:annual:{provider_ccy}:{min_yr}:{max_yr}"
    if cache is not None:
        cached = cache.get_json(cache_key, ttl_seconds=_ANNUAL_TTL_SECONDS)
        if isinstance(cached, dict):
            return {str(yr): float(v) for yr, v in cached.items() if safe_float(v)}

    try:
        import yfinance as yf  # noqa: PLC0415
    except Exception:
        return {}

    start_str = f"{min_yr}-01-01"
    end_str = f"{max_yr + 1}-01-01"
    year_set = set(sorted_years)

    for yf_ticker, invert in ((f"USD{provider_ccy}=X", False), (f"{provider_ccy}USD=X", True)):
        try:
            hist = yf.Ticker(yf_ticker).history(start=start_str, end=end_str, auto_adjust=False)
        except Exception:
            continue
        if hist is None or getattr(hist, "empty", True) or "Close" not in hist:
            continue

        by_yr: dict[str, list[float]] = defaultdict(list)
        for idx, raw_close in hist["Close"].items():
            val = safe_float(raw_close)
            if val is None or val <= 0:
                continue
            yr = getattr(idx, "year", None)
            if yr not in year_set:
                continue
            usd_to_ccy = (1.0 / val) if invert else val
            if usd_to_ccy > 0:
                by_yr[str(yr)].append(usd_to_ccy)

        if by_yr:
            result = {yr_key: sum(vals) / len(vals) for yr_key, vals in by_yr.items() if vals}
            if cache is not None:
                cache.set_json(cache_key, result)
            return result

    return {}


def fetch_annual_average_fx_rates(
    currencies: Sequence[str],
    years: Sequence[int | str],
    target_currency: str = "USD",
    cache: DiskCache | None = None,
    http: HttpClient | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    """Fetch IAS 21 calendar-year average multipliers converting each currency into target_currency.

    Returns ``(rates_by_ccy, meta)`` where ``rates_by_ccy[src_ccy][year_str]`` satisfies:
    ``amount_in_target = amount_in_src * rates_by_ccy[src_ccy][year_str]``.
    """
    tgt = _norm_ccy(target_currency)
    tgt_p = _provider_ccy(tgt)
    clean_ccys = list(dict.fromkeys(_norm_ccy(c) for c in currencies if str(c or "").strip()))
    sorted_years = _parse_years(years)
    year_strs = [str(y) for y in sorted_years]

    rates_by_ccy: dict[str, dict[str, float]] = {}
    need_conversion: list[str] = []
    for ccy in clean_ccys:
        if _provider_ccy(ccy) == tgt_p:
            rates_by_ccy[ccy] = {ys: 1.0 for ys in year_strs}
        else:
            rates_by_ccy[ccy] = {}
            need_conversion.append(ccy)

    if not clean_ccys or not sorted_years:
        return rates_by_ccy, {
            "source": "unavailable",
            "target_currency": tgt,
            "years": year_strs,
            "currencies_covered": [c for c in clean_ccys if rates_by_ccy.get(c)],
            "missing": [c for c in clean_ccys if not rates_by_ccy.get(c)],
        }

    if not need_conversion:
        return rates_by_ccy, {
            "source": "same_currency",
            "target_currency": tgt,
            "years": year_strs,
            "currencies_covered": list(clean_ccys),
            "missing": [],
        }

    needed_provider_syms = sorted(
        {
            p
            for p in (*(_provider_ccy(c) for c in need_conversion), tgt_p)
            if p != "USD"
        }
    )

    client = http or _default_http()
    usd_to_ccy: dict[str, dict[str, float]] = {"USD": {ys: 1.0 for ys in year_strs}}
    sources_used: set[str] = set()

    ecb_rates = _fetch_frankfurter_annual_usd_rates(needed_provider_syms, sorted_years, cache, client)
    for sym, yr_map in ecb_rates.items():
        if yr_map:
            usd_to_ccy[sym] = dict(yr_map)
            sources_used.add("frankfurter_ecb")

    # Fallback via yfinance for any non-USD currency missing one or more years.
    for sym in needed_provider_syms:
        existing = usd_to_ccy.get(sym, {})
        missing_yrs = [y for y in sorted_years if str(y) not in existing]
        if not missing_yrs:
            continue
        yf_rates = _fetch_yfinance_annual_usd_rate(sym, missing_yrs, cache)
        if yf_rates:
            merged = dict(existing)
            merged.update(yf_rates)
            usd_to_ccy[sym] = merged
            sources_used.add("yfinance_fx")

    tgt_usd_map = usd_to_ccy.get(tgt_p, {})
    for ccy in need_conversion:
        src_p = _provider_ccy(ccy)
        src_usd_map = usd_to_ccy.get(src_p, {})
        converted: dict[str, float] = {}
        for ys in year_strs:
            r_src = src_usd_map.get(ys)
            r_tgt = tgt_usd_map.get(ys)
            if r_src is not None and r_src > 0 and r_tgt is not None and r_tgt > 0:
                converted[ys] = round(r_tgt / r_src, 6)
        rates_by_ccy[ccy] = converted

    covered = [c for c in clean_ccys if rates_by_ccy.get(c)]
    missing = [c for c in clean_ccys if not rates_by_ccy.get(c)]
    any_converted = any(rates_by_ccy.get(c) for c in need_conversion)

    if not any_converted:
        source_label = "unavailable"
    elif len(sources_used) > 1:
        source_label = "mixed"
    elif "frankfurter_ecb" in sources_used:
        source_label = "frankfurter_ecb"
    elif "yfinance_fx" in sources_used:
        source_label = "yfinance_fx"
    else:
        source_label = "unavailable"

    meta = {
        "source": source_label,
        "target_currency": tgt,
        "years": year_strs,
        "currencies_covered": covered,
        "missing": missing,
    }
    return rates_by_ccy, meta


def _fetch_yfinance_latest_usd_rate(provider_ccy: str) -> float | None:
    if provider_ccy == "USD":
        return 1.0
    try:
        import yfinance as yf  # noqa: PLC0415
    except Exception:
        return None

    for yf_ticker, invert in ((f"USD{provider_ccy}=X", False), (f"{provider_ccy}USD=X", True)):
        try:
            hist = yf.Ticker(yf_ticker).history(period="10d", auto_adjust=False)
        except Exception:
            continue
        if hist is None or getattr(hist, "empty", True) or "Close" not in hist:
            continue
        closes = [v for raw in hist["Close"].tolist() if (v := safe_float(raw)) is not None and v > 0]
        if closes:
            last = closes[-1]
            return (1.0 / last) if invert else last
    return None


def fetch_latest_fx_rate(
    src_ccy: str,
    target_currency: str = "USD",
    cache: DiskCache | None = None,
    http: HttpClient | None = None,
) -> float | None:
    """Fetch latest spot multiplier converting 1 unit of src_ccy into target_currency."""
    src_p = _provider_ccy(src_ccy)
    tgt_p = _provider_ccy(target_currency)
    if src_p == tgt_p:
        return 1.0

    cache_key = f"fx:latest:{src_p}:{tgt_p}:{date.today().isoformat()}"
    if cache is not None:
        cached = cache.get_json(cache_key, ttl_seconds=_LATEST_TTL_SECONDS)
        if isinstance(cached, dict) and (rate := safe_float(cached.get("rate"))) is not None and rate > 0:
            return rate

    needed_syms = sorted({s for s in (src_p, tgt_p) if s != "USD"})
    usd_rates: dict[str, float] = {"USD": 1.0}
    client = http or _default_http()

    ecb_syms = [s for s in needed_syms if s in _ECB_CURRENCIES]
    if ecb_syms:
        url = f"{_FRANKFURTER_BASE}/latest?base=USD&symbols={','.join(ecb_syms)}"
        payload, err = client.get_json(url)
        if not err and isinstance(payload, dict) and isinstance(payload.get("rates"), dict):
            for sym, raw_val in payload["rates"].items():
                val = safe_float(raw_val)
                if val is not None and val > 0:
                    usd_rates[str(sym).strip().upper()] = val

    for sym in needed_syms:
        if sym not in usd_rates:
            val = _fetch_yfinance_latest_usd_rate(sym)
            if val is not None and val > 0:
                usd_rates[sym] = val

    r_src = usd_rates.get(src_p)
    r_tgt = usd_rates.get(tgt_p)
    if r_src is None or r_src <= 0 or r_tgt is None or r_tgt <= 0:
        return None

    mult = round(r_tgt / r_src, 6)
    if cache is not None:
        cache.set_json(cache_key, {"rate": mult, "src": src_p, "target": tgt_p})
    return mult


def _fetch_yfinance_window_avg_usd_rate(
    provider_ccy: str,
    start_dt: date,
    end_dt: date,
) -> float | None:
    if provider_ccy == "USD":
        return 1.0
    try:
        import yfinance as yf  # noqa: PLC0415
    except Exception:
        return None
    start_str = start_dt.isoformat()
    end_str = (end_dt + timedelta(days=1)).isoformat()
    for yf_ticker, invert in ((f"USD{provider_ccy}=X", False), (f"{provider_ccy}USD=X", True)):
        try:
            hist = yf.Ticker(yf_ticker).history(start=start_str, end=end_str, auto_adjust=False)
        except Exception:
            continue
        if hist is None or getattr(hist, "empty", True) or "Close" not in hist:
            continue
        vals = [
            (1.0 / v) if invert else v
            for raw in hist["Close"].tolist()
            if (v := safe_float(raw)) is not None and v > 0
        ]
        if vals:
            return sum(vals) / len(vals)
    return None


def fetch_rolling_average_fx_rate(
    src_ccy: str,
    target_currency: str = "USD",
    *,
    as_of_date: date | str | None = None,
    window_days: int = 365,
    cache: DiskCache | None = None,
    http: HttpClient | None = None,
) -> float | None:
    """Fetch IAS 21 rolling period-average multiplier converting 1 unit of src_ccy into target_currency.

    Averages daily ECB/Frankfurter rates (with yfinance fallback) across ``[as_of - window_days .. as_of]``
    so trailing-12-month revenue uses an IAS 21 period-average rate rather than a single-day spot quote.
    """
    src_p = _provider_ccy(src_ccy)
    tgt_p = _provider_ccy(target_currency)
    if src_p == tgt_p:
        return 1.0

    end_dt = date.today()
    if isinstance(as_of_date, date):
        end_dt = as_of_date
    elif isinstance(as_of_date, str) and len(as_of_date.strip()) >= 10:
        try:
            end_dt = date.fromisoformat(as_of_date.strip()[:10])
        except ValueError:
            end_dt = date.today()
    if end_dt > date.today():
        end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(window_days, 30))

    cache_key = f"fx:rolling:{src_p}:{tgt_p}:{start_dt.isoformat()}:{end_dt.isoformat()}"
    if cache is not None:
        cached = cache.get_json(cache_key, ttl_seconds=_ANNUAL_TTL_SECONDS)
        if isinstance(cached, dict) and (rate := safe_float(cached.get("rate"))) is not None and rate > 0:
            return rate

    needed_syms = sorted({s for s in (src_p, tgt_p) if s != "USD"})
    usd_avgs: dict[str, float] = {"USD": 1.0}
    client = http or _default_http()

    ecb_syms = [s for s in needed_syms if s in _ECB_CURRENCIES]
    if ecb_syms:
        url = f"{_FRANKFURTER_BASE}/{start_dt.isoformat()}..{end_dt.isoformat()}?base=USD&symbols={','.join(ecb_syms)}"
        payload, err = client.get_json(url)
        if not err and isinstance(payload, dict) and isinstance(payload.get("rates"), dict):
            buckets: dict[str, list[float]] = defaultdict(list)
            for day_map in payload["rates"].values():
                if not isinstance(day_map, dict):
                    continue
                for sym, raw_val in day_map.items():
                    val = safe_float(raw_val)
                    if val is not None and val > 0:
                        buckets[str(sym).strip().upper()].append(val)
            for sym, vals in buckets.items():
                if vals:
                    usd_avgs[sym] = sum(vals) / len(vals)

    for sym in needed_syms:
        if sym not in usd_avgs:
            val = _fetch_yfinance_window_avg_usd_rate(sym, start_dt, end_dt)
            if val is not None and val > 0:
                usd_avgs[sym] = val

    r_src = usd_avgs.get(src_p)
    r_tgt = usd_avgs.get(tgt_p)
    if r_src is None or r_src <= 0 or r_tgt is None or r_tgt <= 0:
        return None

    mult = round(r_tgt / r_src, 6)
    if cache is not None:
        cache.set_json(cache_key, {"rate": mult, "src": src_p, "target": tgt_p, "start": start_dt.isoformat(), "end": end_dt.isoformat()})
    return mult
