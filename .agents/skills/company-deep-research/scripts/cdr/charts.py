"""Declarative Altair + vl-convert charting engine (+ compact Matplotlib org diagram) for CDR v2."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import io, os, re, textwrap, threading
from pathlib import Path
from typing import Any

import altair as alt
from PIL import Image
import vl_convert as vlc

from .io_utils import assert_no_zone_d, safe_float as sf
from .model import CompanyAnatomy as CA

D, M, S = dict[str, Any], Mapping[str, Any], Sequence
X, Y, CL, AX = alt.X, alt.Y, alt.Color, alt.Axis
NAVY, TEAL, AMBER, CORAL, BLUE, SLATE = "#0F2942", "#0D7A72", "#D97706", "#C2413B", "#3B82F6", "#64748B"
GRID, CHARCOAL, WHITE, BORDER, LIGHT_BG = "#E2E8F0", "#1E293B", "#FFFFFF", "#CBD5E1", "#F8FAFC"
NAVY_TINT, TEAL_TINT, AMBER_TINT, BLUE_TINT, SLATE_TINT = "#E8EEF5", "#E6F4F1", "#FEF3C7", "#EFF6FF", "#F1F5F9"
PAL = [NAVY, TEAL, AMBER, BLUE, CORAL, SLATE]
FONT = "Arial, DejaVu Sans, Liberation Sans, sans-serif"
_SYM = {"USD": "$", "EUR": "€", "GBP": "£", "JPY": "¥", "CNY": "¥", "RMB": "¥", "HKD": "HK$", "CAD": "C$"}
_CT, _CR = {"cornerRadiusTopLeft": 2, "cornerRadiusTopRight": 2}, {"cornerRadiusTopRight": 3, "cornerRadiusBottomRight": 3}
_NO_AX, _HT, _CC = AX(labels=False, ticks=False, domain=False), "historical_trends", "competitor_and_comp_trends"
_NSTY = {"person": (NAVY, NAVY, "-", WHITE, BORDER), "public_float": (SLATE_TINT, SLATE, "--", CHARCOAL, SLATE), "holding": (NAVY_TINT, NAVY, "-", NAVY, SLATE), "subsidiary": (WHITE, TEAL, "-", CHARCOAL, SLATE), "wfoe": (TEAL_TINT, TEAL, "-", NAVY, TEAL), "vie": (AMBER_TINT, AMBER, "--", CHARCOAL, "#92400E"), "affiliate": (BLUE_TINT, BLUE, ":", CHARCOAL, "#1D4ED8")}
_ESTY = {"direct_equity": (NAVY, "-", 1.25), "voting_rights": (TEAL, "-", 1.55), "vie_contractual": (AMBER, "--", 1.5), "affiliate": (BLUE, ":", 1.35)}
_SEN = {"operating_subsidiary": ("Op. Sub", AMBER), "senior_secured": ("Sr. Sec.", AMBER), "senior_unsecured": ("Sr. Unsec.", NAVY), "parent_guaranteed": ("Parent Gtd.", NAVY), "convertible": ("Convert.", CORAL), "lease": ("Lease", SLATE)}
_M_BASE = (("Gross Margin %", "gross_margin", NAVY), ("EBIT Margin %", "ebit_margin", TEAL))
_ACRO = {"byd": "BYD", "tsmc": "TSMC", "ibm": "IBM", "ge": "GE", "hp": "HP", "sap": "SAP", "amd": "AMD", "nvda": "NVDA", "bmw": "BMW", "hsbc": "HSBC", "jpm": "JPM", "ev": "EV", "ai": "AI", "aiot": "AIoT", "us": "US", "uk": "UK", "hk": "HK", "plc": "PLC", "llc": "LLC", "llp": "LLP", "ag": "AG", "se": "SE", "n.v.": "N.V.", "s.a.": "S.A."}
_MINOR = frozenset({"of", "and", "the", "for", "in", "on", "de", "la", "du"})
_LEGAL_SUFFIX_RE = re.compile(r"(?:,\s*|\s+)(?:company\s+limited|co\.?,?\s*ltd\.?|co\.?\s+limited|holdings?,?\s+(?:limited|ltd\.?|plc|inc\.?|corp\.?|n\.v\.?|s\.a\.?)|corporation|corp\.?|incorporated|inc\.?|limited|ltd\.?|p\.?l\.?c\.?|n\.v\.?|s\.a\.?|ag|se)\.?\s*$", re.I)
_CASH_RE = re.compile(r"\b(?:cash|short[-\s]?term\s+inv|sti\b|restricted|pledged|marketable|time\s+deposit|treasury\s+bill)", re.I)
_PPE_RE = re.compile(r"\b(?:pp&e|ppe|property|plant|equipment|building|machinery|construction|cip|rou|right[-\s]of[-\s]use|lease\s+asset)", re.I)
_INV_RE = re.compile(r"\b(?:invest|equity[-\s]?method|associate|joint\s+venture|financial\s+asset|strategic)", re.I)

def _smart_word(tok: str, idx: int) -> str:
    if "-" in tok: return "-".join(_smart_word(p, idx + j) for j, p in enumerate(tok.split("-")))
    m = re.match(r"^([^A-Za-z0-9]*)(.*?)([^A-Za-z0-9]*)$", tok)
    if not m or not m.group(2): return tok
    pre, core, suf = m.groups(); low = core.lower()
    if low in _ACRO: return f"{pre}{_ACRO[low]}{suf}"
    if (lf := f"{core}{suf}".lower()) in _ACRO: return f"{pre}{_ACRO[lf]}"
    if idx > 0 and low in _MINOR: return f"{pre}{low}{suf}"
    return f"{pre}{core[0].upper()}{core[1:].lower()}{suf}"

def _display_name(raw_name: str, *, short: bool = False) -> str:
    s = " ".join(str(raw_name or "").split())
    if not s: return ""
    lets = [c for c in s if c.isalpha()]
    if lets and (all(c.isupper() for c in lets) or all(c.islower() for c in lets)):
        s = " ".join(_smart_word(tok, i) for i, tok in enumerate(s.split(" ")))
    if short:
        for _ in range(2):
            nxt = _LEGAL_SUFFIX_RE.sub("", s).strip(" ,")
            if not nxt or nxt == s: break
            s = nxt
    return s

def _peer_labels(prs: S[Any]) -> list[str]:
    raw = [_display_name(pr.name, short=True) or (pr.ticker or f"Peer {i + 1}") for i, pr in enumerate(prs)]
    cnt: dict[str, int] = defaultdict(int)
    for lb in raw: cnt[lb.lower()] += 1
    out: list[str] = []
    for i, (pr, lb) in enumerate(zip(prs, raw)):
        if cnt[lb.lower()] <= 1: out.append(lb); continue
        full = _display_name(pr.name, short=False)
        if full and full.lower() != lb.lower() and sum(1 for p in prs if _display_name(p.name, short=False).lower() == full.lower()) == 1:
            out.append(full)
        else:
            ccy = (pr.currency or "").strip().upper()
            same = sum(1 for p, l in zip(prs, raw) if l.lower() == lb.lower() and (p.currency or "").strip().upper() == ccy)
            out.append(f"{lb} ({ccy})" if ccy and same == 1 else f"{lb} ({i + 1})")
    return out

def _norm_pct(val: float | None, ref_ratio: float | None = None) -> float | None:
    if (v := sf(val)) is None: return None
    if ref_ratio is not None and ref_ratio > 0:
        return v * 100.0 if abs(v * 100.0 - ref_ratio * 100.0) < abs(v - ref_ratio * 100.0) else v
    return v * 100.0 if 0.0 < abs(v) <= 1.0 else v

def _wvr(wd: float | None, rt: float | None, zero_msg: str = "") -> str:
    return f"WVR Control Wedge: +{wd:.1f}pp" + (f" ({rt:.2f}x Vote/Econ)" if rt else "") if wd is not None and wd > 0.5 else zero_msg

def _sym(ccy: str) -> str: return _SYM.get(c := (ccy or "USD").strip().upper(), f"{c} ")
def _fmt(v: float | None, pre: str = "", suf: str = "") -> str: return "" if v is None else (f"{pre}{v:,.0f}{suf}" if abs(v) >= 1000 else f"{pre}{v:,.1f}{suf}")
def _trunc(s: str, n: int) -> str: t = " ".join(str(s or "").split()); return t if len(t) <= n else t[: max(1, n - 1)].rstrip() + "…"
def _sep(*xs: str) -> str: return " · ".join(x for x in xs if x)
def _chrono(rows: S[M], dk: str, fb: str) -> list[D]: return [dict(r) for r in sorted(rows, key=lambda r: str(r.get(dk) or r.get(fb) or ""))]
def _ch(rows: S[M]) -> alt.Chart: return alt.Chart(alt.Data(values=list(rows)))
def _sc(dom: S[Any], rng: S[Any] | None = None) -> alt.Scale: return alt.Scale(domain=list(dom), **({"range": list(rng)} if rng is not None else {}))
def _leg(cols: int | None = None) -> alt.Legend: return alt.Legend(orient="top", title=None, **({"columns": cols} if cols else {}))
def _tp(text: str, sub: str = "", **kw: Any) -> alt.TitleParams: return alt.TitleParams(text, **({"subtitle": sub} if sub else {}), anchor="start", **kw)
def _vc(a: Any, b: Any) -> Any: return alt.vconcat(a, b, spacing=10).resolve_scale(color="independent")

def _scale(vals: S[float | None], ccy: str = "USD") -> tuple[float, str, str]:
    hi = max((abs(v) for v in vals if v is not None), default=0.0)
    for lim, div, suf in ((2e12, 1e12, "T"), (1e9, 1e9, "B"), (1e6, 1e6, "M"), (1e3, 1e3, "K")):
        if hi >= lim: return div, suf, f"{ccy} {suf}"
    return 1.0, "", ccy or _sym(ccy).strip()

def _pct(r: M, k: str) -> float | None:
    if (v := sf(r.get(f"{k}_pct"))) is not None: return round(v, 2)
    return round(v * 100.0 if abs(v) <= 2.5 else v, 2) if (v := sf(r.get(k))) is not None else None

def _ann(a: CA, n: int = 8) -> tuple[list[D], list[str], str]:
    rows = _chrono(a.annual_summary, "fy_end", "fy_label")[-n:]
    return rows, [str(r.get("fy_label") or str(r.get("fy_end", ""))[:4]) for r in rows], a.identity.financial_currency

def _dom(vals: S[float | None], *, zero: bool = True, hi_p: float = 0.22, lo_p: float = 0.18) -> list[float]:
    xs = [float(v) for v in vals if v is not None]
    if not xs: return [0.0, 1.0]
    lo, hi = (min(min(xs), 0.0), max(max(xs), 0.0)) if zero else (min(xs), max(xs))
    sp = max(hi - lo, abs(hi) * 0.2, 1.0)
    return [round(lo - sp * lo_p if lo < 0 or not zero else 0.0, 4), round(hi + sp * hi_p if hi > 0 or not zero else max(hi + sp * 0.08, 0.0), 4)]

def _deconflict(pts: list[D], gap: float, lo: float, hi: float) -> list[D]:
    if len(pts) <= 1: return [{**p, "ly": p["v"]} for p in pts]
    out = sorted(({**p, "ly": float(p["v"])} for p in pts), key=lambda p: p["ly"])
    for i in range(1, len(out)):
        if out[i]["ly"] - out[i - 1]["ly"] < gap: out[i]["ly"] = out[i - 1]["ly"] + gap
    for d in (-(ov) if (ov := out[-1]["ly"] - hi) > 0 else 0.0, (un) if (un := lo - out[0]["ly"]) > 0 else 0.0):
        if d:
            for p in out: p["ly"] += d
    return out

def _melt(ps: S[str], rows: S[M], specs: S[tuple[str, str, str]], *, pct: bool = False, div: float = 1.0, abs_k: set[str] | None = None, dec: int = 2) -> tuple[list[D], list[str], list[str]]:
    ak, out = abs_k or set(), []
    for p, r in zip(ps, rows):
        for l, k, _ in specs:
            if pct:
                if (v := _pct(r, k)) is not None: out.append({"p": p, "s": l, "v": v})
            elif (v := sf(r.get(k))) is not None:
                sv = (abs(v) if k in ak else v) / div; out.append({"p": p, "s": l, "v": round(sv, dec), "l": _fmt(sv)})
    pr = [(l, c) for l, _, c in specs if any(x["s"] == l for x in out)]
    return out, [x[0] for x in pr], [x[1] for x in pr]

def _cum_stk(items: S[tuple[str, float]], p: str, div: float, extra: D | None = None) -> tuple[list[D], float]:
    out, cur = [], 0.0
    for nm, raw in items:
        if (v := round(raw / div, 2)) > 0: out.append({"p": p, "s": nm, "y0": round(cur, 2), "y1": round(cur + v, 2), **(extra or {})}); cur += v
    return out, round(cur, 2)

def _write_png(raw: bytes, path: Path, cid: str, title: str, cat: str) -> D:
    path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw)) as im: im.verify()
    with Image.open(io.BytesIO(raw)) as im: w, h = im.size
    tmp = path.parent / f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
    try: tmp.write_bytes(raw); os.replace(tmp, path)
    finally: tmp.unlink(missing_ok=True)
    return {"chart_id": cid, "filename": path.name, "path": str(path.resolve()), "title": title, "category": cat, "width": w, "height": h, "bytes": path.stat().st_size}

def _export_vl_png(chart: alt.TopLevelMixin, out_path: Path, chart_id: str, title: str, category: str, scale: float = 2.5) -> D:
    return _write_png(vlc.vegalite_to_png(chart.to_dict(), scale=scale), out_path, chart_id, title, category)

def _finish(a: CA, od: Path, cid: str, cat: str, hd: str, panels: S[Any], *, sub: str = "", src: str | None = None, h_gap: int = 46, pad_r: int = 36) -> D:
    title, st = f"{_display_name(a.identity.company_name)} — {hd}", (a.financial_anatomy_source if src is None else src).strip()
    body = panels[0] if len(panels) == 1 else alt.hconcat(*panels, spacing=h_gap).resolve_scale(color="independent").resolve_legend(color="independent")
    foot = _ch([{"t": f"Source: {st + ' | ' if st else ''}Data cutoff: {a.data_cutoff_date}"}]).mark_text(align="left", baseline="top", fontSize=8.5, fontStyle="italic", color=SLATE, clip=False).encode(x=alt.value(0), y=alt.value(0), text="t:N").properties(width=40, height=14)
    spec = alt.vconcat(body, foot, spacing=8).properties(title=_tp(title, sub, fontSize=14, fontWeight="bold", color=NAVY, subtitleColor=SLATE, subtitleFontSize=10, subtitlePadding=4, offset=14)).configure(background=WHITE, font=FONT, padding={"left": 18, "right": pad_r, "top": 14, "bottom": 12}).configure_view(stroke=None).configure_axis(labelColor=CHARCOAL, labelFontSize=9.5, titleColor=CHARCOAL, titleFontSize=10, titleFontWeight="bold", domainColor="#94A3B8", tickColor="#94A3B8", gridColor=GRID, gridDash=[2, 2], labelLimit=320).configure_title(fontSize=11.5, fontWeight="bold", color=NAVY, anchor="start", subtitleColor=SLATE, subtitleFontSize=9.5, offset=8).configure_legend(orient="top", direction="horizontal", title=None, labelColor=CHARCOAL, labelFontSize=9.5, symbolSize=90, columnPadding=14, padding=4)
    return _export_vl_png(spec, od / f"{cid}.png", cid, title, cat)

def _lbls(rows: list[D], xe: X, dom: list[float], xo: alt.XOffset | None = None, fs: float = 8.2) -> list[alt.Chart]:
    xoe = {"xOffset": xo} if xo else {}
    return [_ch(sub).mark_text(dy=dy, baseline=bs, fontSize=fs, fontWeight="bold", color=CHARCOAL, clip=False).encode(x=xe, y=Y("v:Q", scale=_sc(dom)), text="l:N", **xoe) for sub, dy, bs in (([r for r in rows if (r.get("v") or 0) >= 0 and r.get("l")], -5, "bottom"), ([r for r in rows if (r.get("v") or 0) < 0 and r.get("l")], 5, "top")) if sub]

def _vbar(rows: list[D], ps: list[str], title: str, yt: str, *, w: int = 430, h: int = 275, ser: list[str] | None = None, cols: list[str] | None = None, grp: bool = False, no_x: bool = False, fs: float = 8.2, hi_p: float = 0.22, lo_p: float = 0.20, leg: bool = True, lrows: list[D] | None = None, sub: str = "") -> alt.LayerChart:
    dom, xe = _dom([r["v"] for r in rows], zero=True, hi_p=hi_p, lo_p=lo_p), X("p:N", sort=ps, scale=_sc(ps), title=None, axis=_NO_AX if no_x else AX(labelAngle=-25 if len(ps) > 6 else 0))
    xo = alt.XOffset("s:N", sort=ser) if grp and ser else None
    enc: D = {"x": xe, "y": Y("v:Q", title=yt, scale=_sc(dom)), **({"xOffset": xo} if xo else {})}
    bar = _ch(rows).mark_bar(**_CT).encode(**enc, color=CL("s:N", scale=_sc(ser, cols), legend=_leg(2) if leg else None)) if ser and cols else _ch(rows).mark_bar(color=(cols[0] if cols else NAVY), **_CT).encode(**enc)
    return alt.layer(*(([_ch([{"y": 0.0}]).mark_rule(color="#94A3B8").encode(y="y:Q")] if dom[0] < 0 else []) + [bar, *_lbls(rows if lrows is None else lrows, xe, dom, xo, fs=fs)])).properties(width=w, height=h, title=_tp(title, sub))

def _hbar(rows: list[D], ord_k: list[str], title: str, xt: str, *, cf: str = "k", cdom: list[str] | None = None, cols: list[str] | None = None, w: int = 425, h: int | None = None, bh: int = 24, x_pad: float = 1.60, x_cap: float | None = None, leg: bool = False, leg_cols: int | None = None, grp: bool = False, fs: float = 8.5, sub: str = "") -> alt.LayerChart:
    mv = max((r["v"] for r in rows), default=1.0); hi = max(mv * x_pad, mv + 1.0)
    xd, ye, cd = [0.0, min(x_cap, hi) if x_cap else hi], Y("k:N", sort=ord_k, title=None), cdom or ord_k
    yoe = {"yOffset": alt.YOffset(f"{cf}:N", sort=cd)} if grp else {}
    return alt.layer(_ch(rows).mark_bar(**_CR, **({} if grp else {"height": bh})).encode(y=ye, x=X("v:Q", title=xt, scale=_sc(xd)), color=CL(f"{cf}:N", scale=_sc(cd, cols or (PAL * 3)[: len(cd)]), legend=_leg(leg_cols) if leg else None), **yoe), _ch(rows).mark_text(align="left", dx=6, fontSize=fs, fontWeight="bold", color=CHARCOAL, clip=False).encode(y=ye, x="v:Q", text="l:N", **yoe)).properties(width=w, height=h or max(235, 38 * len(ord_k)), title=_tp(title, sub))

def _stack(rows: list[D], tots: list[D], ps: list[str], l_ord: list[str], cols: list[str], title: str, yt: str, *, g_ord: list[str] | None = None, w: int = 425, h: int = 220, fs: float = 8.0) -> alt.LayerChart:
    dom, xe = _dom([r["y1"] for r in rows] + [t["v"] for t in tots], zero=True, hi_p=0.22), X("p:N", sort=ps, title=None, axis=AX(labelAngle=-20 if len(ps) > 5 else 0))
    xo_b, xo_t = (alt.XOffset("g:N", sort=g_ord), alt.XOffset("s:N", sort=g_ord)) if g_ord else (None, None)
    bars = _ch(rows).mark_bar(**({} if g_ord else _CT)).encode(x=xe, y=Y("y0:Q", title=yt, scale=_sc(dom)), y2="y1:Q", color=CL("s:N", scale=_sc(l_ord, cols), legend=_leg(2)), **({"xOffset": xo_b} if xo_b else {}))
    return alt.layer(bars, *_lbls(tots, xe, dom, xo_t, fs=fs)).properties(width=w, height=h, **({"title": _tp(title)} if title else {}))

def _line(rows: list[D], ps: list[str], ser: list[str], cols: list[str], title: str, yt: str, *, w: int = 405, h: int = 275, suf: str = "%", dashed: set[str] | None = None, bold: set[str] | None = None, ref: float | None = 0.0, pre_lbl: bool = False, pre_trunc: int = 11, sub: str = "") -> alt.LayerChart:
    vals = [r["v"] for r in rows if r.get("v") is not None]; dom = _dom(vals, zero=(ref == 0.0 or any(v < 0 for v in vals)), hi_p=0.20, lo_p=0.16)
    ce, xe, ye = CL("s:N", scale=_sc(ser, cols[: len(ser)]), legend=_leg(min(len(ser), 3 if pre_lbl else 4))), X("p:N", sort=ps, title=None, axis=AX(labelAngle=-25 if len(ps) > 6 else 0)), Y("v:Q", title=yt, scale=_sc(dom))
    lays: list[alt.Chart] = [_ch([{"y": ref}]).mark_rule(color="#94A3B8", strokeDash=[4, 3]).encode(y="y:Q")] if ref is not None and dom[0] <= ref <= dom[1] else []
    d_s, b_s, p_i, ends = dashed or set(), bold or set(), {p: i for i, p in enumerate(ps)}, []
    for s in ser:
        if not (sr := [r for r in rows if r["s"] == s and r.get("v") is not None]): continue
        lays.append(_ch(sr).mark_line(strokeWidth=3.0 if s in b_s else 2.2, strokeDash=[5, 3] if s in d_s else [1, 0], point=alt.OverlayMarkDef(size=55 if s in b_s else 38, filled=True)).encode(x=xe, y=ye, color=ce))
        last = max(sr, key=lambda r: p_i.get(r["p"], -1))
        ends.append({"p": last["p"], "v": last["v"], "s": s, "l": f"{_trunc(s, pre_trunc)} {_fmt(last['v'], suf=suf)}" if pre_lbl else _fmt(last["v"], suf=suf)})
    sp = max(dom[1] - dom[0], 1.0)
    return alt.layer(*lays, _ch(_deconflict(ends, sp * 0.088, dom[0] + sp * 0.04, dom[1] - sp * 0.04)).mark_text(align="left", dx=7, fontSize=8.4, fontWeight="bold", clip=False).encode(x=xe, y=Y("ly:Q", scale=_sc(dom)), text="l:N", color=ce)).properties(width=w, height=h, title=_tp(title, sub))


# Charts 01 - 07 & 09

def _r01(a: CA, od: Path) -> D | None:
    rows, ps, ccy = _ann(a, 8)
    if len(rows) < 2: return None
    div, suf, u = _scale([sf(r.get(k)) for r in rows for k in ("revenue", "ebit")], ccy)
    bars, bs, bc = _melt(ps, rows, (("Revenue", "revenue", NAVY), ("EBIT", "ebit", TEAL)), div=div)
    if not bars: return None
    lr, ls, lc = _melt(ps, rows, (*_M_BASE, ("YoY Rev Growth %", "rev_growth_yoy", AMBER)), pct=True)
    panels = [_vbar(bars, ps, f"A. Annual Revenue & EBIT ({u})", u, ser=bs, cols=bc, grp=True, fs=7.8 if len(ps) > 6 else 8.4)] + ([_line(lr, ps, ls, lc, "B. Margins & Revenue Growth Trajectory (%)", "Percent (%)", dashed={"YoY Rev Growth %"})] if lr else [])
    rv, em = sf(rows[-1].get("revenue")), _pct(rows[-1], "ebit_margin")
    sub = f"{ps[0]}–{ps[-1]} | Latest {ps[-1]}: Rev {_fmt(rv / div if rv is not None else None, _sym(ccy), suf)}" + (f" · EBIT Margin {em:.1f}%" if em is not None else "")
    return _finish(a, od, "01_historical_operating_trends", _HT, "Historical Operating Trends", panels, sub=sub, pad_r=56)

def _r01b(a: CA, od: Path) -> D | None:
    if len(rows := _chrono(a.quarterly_summary, "period_end", "period_label")[-8:]) < 2: return None
    ccy, ps = a.identity.financial_currency, [str(r.get("period_label") or str(r.get("period_end", ""))[:7]) for r in rows]
    div, suf, u = _scale([sf(r.get("revenue")) for r in rows], ccy); sym = _sym(ccy)
    rev_r = [{"p": p, "v": round(v / div, 2), "l": _fmt(v / div), "s": "L" if i == len(rows) - 1 else "P"} for i, (p, r) in enumerate(zip(ps, rows)) if (v := sf(r.get("revenue"))) is not None]
    yoy_r = [{"p": p, "v": g, "l": f"{g:+.1f}%", "s": "+" if g >= 0 else "-"} for p, r in zip(ps, rows) if (g := _pct(r, "rev_growth_yoy")) is not None]
    if not rev_r: return None
    rev_p = _vbar(rev_r, ps, f"Quarterly Revenue ({u}; Latest in Teal)", u, h=190 if yoy_r else 285, ser=["P", "L"], cols=[NAVY, TEAL], leg=False, hi_p=0.25)
    left = _vc(_vbar(yoy_r, ps, "A. Quarterly YoY Revenue Growth (%) & Revenue Scale", "YoY %", h=92, ser=["+", "-"], cols=[TEAL, CORAL], no_x=True, leg=False, fs=7.9, hi_p=0.34, lo_p=0.34), rev_p) if yoy_r else rev_p.properties(title=_tp(f"A. Quarterly Revenue ({u})"))
    adj = any(_pct(r, "adj_net_margin") is not None for r in rows); m3 = "Adj. Net Margin %" if adj else "Net Margin %"
    mr, ms, mc = _melt(ps, rows, (*_M_BASE, (m3, "adj_net_margin" if adj else "net_margin", AMBER)), pct=True)
    panels = [left] + ([_line(mr, ps, ms, mc, "B. Quarterly Margin Trajectory (%)", "Margin (%)", h=295 if yoy_r else 285, dashed={m3})] if mr else [])
    rv, yg = sf(rows[-1].get("revenue")), _pct(rows[-1], "rev_growth_yoy")
    bits = [f"Latest {ps[-1]}: {_fmt(rv / div if rv is not None else None, sym, suf)}" + (f" ({yg:+.1f}% YoY)" if yg is not None else "")]
    if (ltm := a.ltm_summary) and (lr := sf(ltm.get("revenue"))) is not None:
        bits.append(f"LTM Rev: {_fmt(lr / div, sym, suf)}" + (f" · LTM EBIT Margin: {le:.1f}%" if (le := _pct(ltm, "ebit_margin")) is not None else ""))
    qsrc_map = {
        "mixed": "Quarterly Filings & Yahoo Finance",
        "curated_overlay": "Quarterly Filing Disclosures",
        "sec_xbrl": "SEC EDGAR Form 10-Q / 10-K XBRL",
        "yfinance": "Yahoo Finance Quarterly Statements",
    }
    qsrc = qsrc_map.get(str(a.quarterly_anatomy_source or "").strip().lower(), a.quarterly_anatomy_source or "Quarterly Filings")
    return _finish(a, od, "01b_quarterly_momentum_ttm", "quarterly_momentum", "Quarterly Momentum & TTM Trajectory", panels, sub="  |  ".join(bits), src=qsrc, pad_r=56)

def _r02(a: CA, od: Path) -> D | None:
    rows, ps, ccy = _ann(a, 7)
    if len(rows) < 2: return None
    sp = (("CFO", "cfo", NAVY), ("CapEx", "capex", AMBER), ("Statement FCF", "statement_fcf", TEAL), ("True FCF (ex-SBC)", "true_fcf_ex_sbc", CORAL))
    div, _, u = _scale([sf(r.get(k)) for r in rows for _, k, _ in sp], ccy)
    cf, cs, cc = _melt(ps, rows, sp, div=div, abs_k={"capex"})
    rr, rs, rc = _melt(ps, rows, (("Operating ROIC %", "roic", NAVY), ("3Y R&D-Cap. Adj. ROIC %", "roic_intangible_adj", TEAL)), pct=True)
    if not cf and not rr: return None
    panels = ([_vbar(cf, ps, f"A. Cash Flow Bridge & SBC Drag ({u})", u, w=445 if rr else 760, ser=cs, cols=cc, grp=True, fs=7.6, lrows=cf if len(cf) <= 16 else [x for x in cf if x["p"] == ps[-1]])] if cf else []) + ([_line(rr, ps, rs, rc, "B. Operating vs 3Y R&D-Capitalized ROIC (%)", "ROIC (%)", w=400 if cf else 720, dashed={"3Y R&D-Cap. Adj. ROIC %"})] if rr else [])
    bits = [f"{ps[0]}–{ps[-1]}"] + ([f"Median Operating ROIC: {m:.1f}%"] if (m := _pct(a.roic_tree, "median_roic")) is not None else []) + ([f"Cumul. CFO/EBITDA: {ce * 100:.0f}%"] if (ce := sf(a.qoe.get("cumulative_cfo_to_ebitda"))) is not None else [])
    return _finish(a, od, "02_roic_cash_and_capital", _HT, "Cash Conversion & Capital Efficiency", panels, sub="  |  ".join(bits), pad_r=56)

def _r02b(a: CA, od: Path) -> D | None:
    rows, ps, ccy = _ann(a, 8)
    wc_rows, wc_ps = list(rows), list(ps)
    fr_lat = (a.financial_ratios or {}).get("latest") if isinstance(a.financial_ratios, Mapping) else None
    if isinstance(fr_lat, Mapping) and fr_lat.get("is_interim") and any(sf(fr_lat.get(k)) is not None for k in ("dso", "dio", "dpo", "ccc")):
        ltm_lbl = str(fr_lat.get("fy_label") or "LTM").replace("LTM ", "LTM\n") if len(str(fr_lat.get("fy_label") or "")) > 10 else str(fr_lat.get("fy_label") or "LTM")
        ltm_lbl = str(fr_lat.get("fy_label") or "LTM").replace(" 20", " '")
        if ltm_lbl not in wc_ps:
            wc_rows.append(dict(fr_lat))
            wc_ps.append(ltm_lbl)
    wc, ws, wc_c = _melt(wc_ps, wc_rows, (("DSO", "dso", NAVY), ("DIO", "dio", AMBER), ("DPO", "dpo", TEAL), ("CCC", "ccc", CORAL)), dec=1)
    ca, ks = dict(a.capital_allocation or {}), ("capex", "buybacks", "dividends_paid", "acquisitions", "rd")
    if not any(sf(ca.get(k)) for k in ks): ca.update({k: sum(vs) for k in ks if (vs := [abs(v) for r in rows if (v := sf(r.get(k))) is not None])})
    its: list[tuple[str, float, str, str]] = [
        (n, abs(v), c, tag)
        for n, k, c, tag in (
            ("CapEx", "capex", NAVY, "dep"),
            ("Buybacks", "buybacks", TEAL, "dep"),
            ("Dividends", "dividends_paid", BLUE, "dep"),
            ("Acquisitions", "acquisitions", AMBER, "dep"),
        )
        if (v := sf(ca.get(k))) is not None and abs(v) > 0
    ]
    if (ret_v := sf(ca.get("net_investments_and_cash_build"))) is not None and ret_v > 0:
        its.append(("Retained Inv. & Cash", ret_v, "#0EA5E9", "ret"))
    if (rd_v := sf(ca.get("rd"))) is not None and abs(rd_v) > 0:
        its.append(("Expensed R&D (Memo)", abs(rd_v), SLATE, "memo"))
    if len(wc) < 2 and not its: return None
    panels = [_line(wc, wc_ps, ws, wc_c, "A. Working Capital & Cash Conversion Cycle (Days)", "Days", w=415 if its else 760, h=275, suf="d", bold={"CCC"})] if len(wc) >= 2 else []
    if its:
        div, suf, u = _scale([x[1] for x in its], ccy)
        dep = sum(x[1] for x in its if x[3] == "dep") or 1.0
        tot_src = sf(ca.get("total_sources")) or (dep + max(0.0, sf(ca.get("net_investments_and_cash_build")) or 0.0)) or 1.0
        cr = []
        for n, v, _, tag in its:
            if tag == "dep":
                note = f"{v / dep * 100:.0f}% deployed"
            elif tag == "ret":
                note = f"{v / tot_src * 100:.0f}% of sources"
            else:
                note = "P&L expensed memo"
            cr.append({"k": n, "v": round(v / div, 2), "l": f"{_fmt(v / div, _sym(ccy), suf)} ({note})"})
        panels.append(_hbar(cr, [x[0] for x in its], f"B. Cumulative Capital Uses & Retention ({ca.get('years_covered') or len(rows)}Y, {u})", f"Cumulative ({u})", cols=[x[2] for x in its], w=430 if len(wc) >= 2 else 740, h=275, bh=24, x_pad=1.42))
    span_sub = f"{wc_ps[0]}–{wc_ps[-1]}" if wc_ps else ""
    src_lbl = "Annual & Interim Financial Statements" if len(wc_ps) > len(ps) else "Audited Annual Financial Statements"
    return _finish(a, od, "02b_working_capital_capalloc", _HT, "Working Capital Cycle & Capital Allocation", panels, sub=f"Operating cycle efficiency ({span_sub}) & cumulative capital deployment" if span_sub else "Cumulative capital deployment", src=src_lbl, h_gap=58)

def _r03(a: CA, od: Path) -> D | None:
    segs, kpi = list(a.segments or []), a.operating_kpi
    has_k = bool(kpi and kpi.periods and any(v is not None for v in kpi.primary_values))
    if not segs and not has_k: return None
    ccy, panels = a.identity.financial_currency, []
    if segs:
        lp = max(s.period for s in segs); cur = sorted([s for s in segs if s.period == lp], key=lambda s: s.revenue, reverse=True)
        div, suf, u = _scale([s.revenue for s in cur], ccy); tot, os_ = sum(max(s.revenue, 0.0) for s in cur) or 1.0, [_trunc(s.name, 26) for s in cur]
        m_str = lambda s: f" · GM {s.gross_margin_pct:.1f}%" if s.gross_margin_pct is not None else (f" · EBIT {s.operating_margin_pct:.1f}%" if s.operating_margin_pct is not None else "")
        sr = [{"k": nm, "v": round(s.revenue / div, 2), "l": f"{_fmt(s.revenue / div, _sym(ccy), suf)} ({s.revenue / tot * 100:.0f}%){m_str(s)}", "g": "C" if i == 0 else "O"} for i, (nm, s) in enumerate(zip(os_, cur))]
        panels.append(_hbar(sr, os_, f"A. Segment Revenue & Margin ({lp})", f"Revenue ({u})", cf="g", cdom=["C", "O"], cols=[NAVY, TEAL], w=425 if has_k else 740, h=285, bh=26))
    if has_k and kpi:
        ps, wk = list(kpi.periods), (420 if segs else 740)
        pr = [{"p": p, "v": float(v), "l": _fmt(float(v))} for p, v in zip(ps, kpi.primary_values) if v is not None]
        sk = [{"p": p, "v": float(v), "l": _fmt(float(v), suf=kpi.secondary_unit)} for p, v in zip(ps, kpi.secondary_values) if v is not None]
        low = _vbar(pr, ps, kpi.primary_label or "Volume", f"{kpi.primary_label} ({kpi.primary_unit})".strip(" ()"), w=wk, h=172 if sk else 285, cols=[NAVY], leg=False, hi_p=0.26)
        if sk:
            sd, xt = _dom([r["v"] for r in sk], zero=any(r["v"] < 0 for r in sk), hi_p=0.36, lo_p=0.22), X("p:N", sort=ps, title=None, axis=_NO_AX)
            up = alt.layer(_ch(sk).mark_line(color=TEAL, strokeWidth=2.5, point=alt.OverlayMarkDef(color=TEAL, size=48, filled=True)).encode(x=xt, y=Y("v:Q", title=f"{kpi.secondary_label} ({kpi.secondary_unit})".strip(" ()"), scale=_sc(sd))), _ch(sk).mark_text(dy=-9, fontSize=8.2, fontWeight="bold", color=TEAL, clip=False).encode(x=xt, y=Y("v:Q", scale=_sc(sd)), text="l:N")).properties(width=wk, height=102, title=_tp(f"B. {kpi.title}", kpi.secondary_label))
            panels.append(alt.vconcat(up, low, spacing=10))
        else: panels.append(low.properties(title=_tp(f"B. {kpi.title}")))
    return _finish(a, od, "03_segment_and_kpi_trends", _HT, "Segment Economics & Core Operating KPI", panels, sub=(kpi.subtitle if kpi and kpi.subtitle else "Revenue mix by business line & core operational engine"), src=kpi.source if kpi and kpi.source else None)

def _r04(a: CA, od: Path) -> D | None:
    if not (g := a.geography) or (not g.regional_share and not g.operating_split): return None
    panels = []
    if g.regional_share:
        reg = sorted(g.regional_share, key=lambda r: r.share_pct, reverse=True); or_ = [_trunc(r.region, 24) for r in reg]
        rows = [{"k": nm, "v": r.share_pct, "l": f"{r.share_pct:.1f}%" + (f"  ({m})" if (m := _sep(r.rank, r.volume_label)) else ""), "g": "T" if i == 0 else "O"} for i, (nm, r) in enumerate(zip(or_, reg))]
        panels.append(_hbar(rows, or_, g.map_title or "A. Regional Market Share (%)", "Market Share (%)", cf="g", cdom=["T", "O"], cols=[TEAL, NAVY], w=420 if g.operating_split else 740, h=max(245, 38 * len(rows))))
    if g.operating_split:
        dims, segs, sr = [], [], []
        for row in g.operating_split:
            dims.append(dm := _trunc(row.dimension, 28))
            ps_s = [(nm, v) for s in row.segments for nm in (str(s.get("label") or s.get("region") or s.get("name") or "Other").strip(),) if (v := sf(next((s[k] for k in ("pct", "share_pct", "value") if s.get(k) is not None), None))) is not None and v > 0]
            tot, cur = sum(v for _, v in ps_s) or 100.0, 0.0
            for nm, v in ps_s:
                if nm not in segs: segs.append(nm)
                p = v / tot * 100.0; sr.append({"d": dm, "s": nm, "x0": round(cur, 2), "x1": round(cur + p, 2), "m": round(cur + p / 2, 2), "l": f"{p:.0f}%" if p >= 9.0 else ""}); cur += p
        if sr:
            ye = Y("d:N", sort=dims, title=None)
            panels.append(alt.layer(_ch(sr).mark_bar(height=28).encode(y=ye, x=X("x0:Q", title="Share of Operating Total (%)", scale=_sc([0, 100])), x2="x1:Q", color=CL("s:N", scale=_sc(segs, (PAL * 3)[: len(segs)]), legend=_leg(min(len(segs), 3)))), _ch([r for r in sr if r["l"]]).mark_text(align="center", baseline="middle", fontSize=8.8, fontWeight="bold", color=WHITE).encode(y=ye, x="m:Q", text="l:N")).properties(width=435 if g.regional_share else 740, height=max(245, 46 * len(dims)), title=_tp(g.split_title or "B. Geographic Operating Split (100% Stacked)")))
    return _finish(a, od, "04_geographic_distribution", "geographic_distribution", "Geographic Footprint & Revenue Distribution", panels, sub=f"Period: {g.period}" if g.period else "Regional market position & operating mix", src=g.source, pad_r=32) if panels else None

def _r05(a: CA, od: Path) -> D | None:
    if not (ars := [ar for ar in (a.competition.arenas if a.competition else []) if ar.entries][:2]): return None
    w = 425 if len(ars) == 2 else 740
    panels = [_hbar([{"k": nm, "v": e.share_pct, "l": f"{e.share_pct:.1f}%" + (f" ({e.yoy_pp:+.1f}pp)" if e.yoy_pp is not None else ""), "g": "Target" if e.is_target else "Peer"} for nm, e in zip(oe, es)], oe, f"{'AB'[i]}. {ar.title}" + (f" ({ar.period})" if ar.period else ""), "Market Share (%)", cf="g", cdom=["Target", "Peer"], cols=[TEAL, SLATE], w=w, h=max(230, 38 * len(es)), x_pad=1.45, leg=True) for i, ar in enumerate(ars) for es in (sorted(ar.entries, key=lambda e: e.share_pct, reverse=True),) for oe in ([_trunc(e.name, 22) for e in es],)]
    return _finish(a, od, "05_competitor_market_share", _CC, "Competitive Market Share", panels, sub="Target highlighted in Teal vs primary competitors", src=(a.competition.arenas_source or a.competition.source) if a.competition else "", h_gap=48)

def _r06(a: CA, od: Path) -> D | None:
    if not (cp := a.competition) or len(cp.peers) < 2: return None
    prs = sorted(list(cp.peers)[:6], key=lambda p: (not p.is_target, _display_name(p.name, short=True) or p.ticker))
    if len(ps := sorted({p for pr in prs for p in pr.periods})) < 2: return None
    has_ltm_pt = sum(1 for pr in prs if pr.ltm_method == "four_quarter_sum" and pr.ltm_indexed_revenue is not None) >= 2
    plot_ps = [*ps, "LTM"] if has_ltm_pt else list(ps)
    ls, cols = _peer_labels(prs), [TEAL if pr.is_target else [NAVY, AMBER, BLUE, CORAL, SLATE][i % 5] for i, pr in enumerate(prs)]
    tgts = {l for l, pr in zip(ls, prs) if pr.is_target}
    target_name = ", ".join(sorted(tgts)) or _display_name(a.identity.company_name, short=True) or _display_name(a.identity.company_name)
    fx_ccy = next((pr.comparison_currency.strip().upper() for pr in prs if (pr.fx_translation_method or "").strip().lower() == "ias21_period_avg" and pr.comparison_currency and pr.comparison_currency.strip()), "")
    comp_ccy = next((pr.comparison_currency.strip().upper() for pr in prs if pr.comparison_currency and pr.comparison_currency.strip()), "")
    native_ccys = {(pr.currency or "").strip().upper() for pr in prs if pr.currency and pr.currency.strip()}
    span_lbl = f"{ps[0]}–LTM" if has_ltm_pt else f"{ps[0]}–{ps[-1]}"
    if fx_ccy:
        pa_t = f"A. FX-Adjusted Indexed Revenue ({fx_ccy}, Base = 100)"
        sub = f"Calendar {span_lbl} | IAS 21 Avg FX -> {fx_ccy} | Target ({target_name}) in bold Teal"
    elif len(native_ccys) <= 1:
        ccy = comp_ccy or (next(iter(native_ccys)) if native_ccys else a.identity.financial_currency)
        pa_t = f"A. Calendarized Indexed Revenue ({ccy}, Base = 100)"
        sub = f"Calendar {span_lbl} | Same-currency ({ccy}) | Target ({target_name}) in bold Teal"
    else:
        pa_t = "A. Calendarized Indexed Revenue (Native CCY, Base = 100)"
        sub = f"Calendar {span_lbl} | Local-currency basis (FX rates unavailable) | Target ({target_name}) in bold Teal"
    rev = [{"p": p, "s": l, "v": round(float(v), 1)} for l, pr in zip(ls, prs) for p, v in zip(pr.periods, pr.indexed_revenue) if v is not None]
    eb = [{"p": p, "s": l, "v": round(float(v), 1)} for l, pr in zip(ls, prs) for p, v in zip(pr.periods, pr.ebit_margin_pct) if v is not None]
    if has_ltm_pt:
        for l, pr in zip(ls, prs):
            if pr.ltm_method == "four_quarter_sum":
                if pr.ltm_indexed_revenue is not None:
                    rev.append({"p": "LTM", "s": l, "v": round(float(pr.ltm_indexed_revenue), 1)})
                if pr.ltm_ebit_margin_pct is not None:
                    eb.append({"p": "LTM", "s": l, "v": round(float(pr.ltm_ebit_margin_pct), 1)})
    if not rev and not eb: return None
    panels = ([_line(rev, plot_ps, ls, cols, pa_t, "Index (Base = 100)", w=405 if eb else 720, h=280, suf="", bold=tgts, ref=100.0, pre_lbl=True, pre_trunc=19)] if rev else []) + ([_line(eb, plot_ps, ls, cols, "B. Calendarized Operating Margin (EBIT %)", "EBIT Margin (%)", w=405 if rev else 720, h=280, bold=tgts, pre_lbl=True, pre_trunc=19)] if eb else [])
    peer_src = cp.peers_source or f"Calendarized peer filings & IAS 21 ECB/Frankfurter FX ({fx_ccy or comp_ccy or a.identity.financial_currency} basis)"
    return _finish(a, od, "06_peer_comp_trends", _CC, "Peer Operating Comparison (Calendarized)", panels, sub=sub, src=peer_src, h_gap=112, pad_r=120)

def _bs_snap(r: M, label: str, pe: str) -> D | None:
    cash = sf(r.get("cash"))
    cd, ltd, ls = (abs(v) if (v := sf(r.get(k))) is not None else 0.0 for k in ("current_debt", "long_term_debt", "lease_liabilities"))
    td = abs(v) if (v := sf(r.get("total_debt"))) is not None else (cd + ltd + ls if (cd or ltd or ls) else None)
    if cash is None and td is None: return None
    incl_flag = r.get("leases_included_in_total_debt")
    if incl_flag is None:
        incl_leases = bool(td is not None and ls > 0 and td >= cd + ls * 0.95)
    else:
        incl_leases = bool(incl_flag)
    te = td if td is not None else (cd + ltd + ls)
    tot_debt_all = te if incl_leases else (te + ls)
    ltd_ex_lease = max(0.0, tot_debt_all - cd - ls) if incl_leases else max(ltd, max(0.0, te - cd))
    return {"label": label, "pe": pe, "cash": cash or 0.0, "cd": cd, "ltd": ltd_ex_lease, "td": tot_debt_all, "ls": ls, "eq": sf(r.get("equity")), "nc": (cash or 0.0) - tot_debt_all}

def _r07(a: CA, od: Path) -> D | None:
    cs, (rows, ps_a, ccy) = a.capital_structure, _ann(a, 6)
    snaps = [s for p, r in zip(ps_a, rows) if (s := _bs_snap(r, p, str(r.get("fy_end") or "")))]
    lpe = snaps[-1]["pe"] if snaps else ""
    if cs and (ib := cs.latest_interim_bs) and ib.period_end > lpe:
        if s := _bs_snap(ib.model_dump(mode="python"), ib.label, ib.period_end): s["bc"] = ib.broad_cash_resources; snaps.append(s)
    elif a.quarterly_summary:
        ql = _chrono(a.quarterly_summary, "period_end", "period_label")[-1]
        if (qpe := str(ql.get("period_end") or "")) > lpe and (s := _bs_snap(ql, str(ql.get("period_label") or qpe[:7]), qpe)): snaps.append(s)
    if len(snaps) < 2: return None
    ps, sym = [s["label"] for s in snaps], _sym(ccy)
    div, suf, u = _scale([s["cash"] for s in snaps] + [s["td"] for s in snaps] + [s["nc"] for s in snaps], ccy)
    up = _vbar([{"p": s["label"], "v": round(s["nc"] / div, 2), "l": _fmt(s["nc"] / div), "s": "+" if s["nc"] >= 0 else "-"} for s in snaps], ps, f"A. Net Cash / (Net Debt) & Balance Sheet Stack ({u})", f"Net ({suf or ccy})", h=90, ser=["+", "-"], cols=[TEAL, CORAL], no_x=True, leg=False, fs=7.8, hi_p=0.35, lo_p=0.35)
    stk, tops = [], []
    for s in snaps:
        p, cv = s["label"], round(s["cash"] / div, 2); stk.append({"p": p, "g": "Cash", "s": "Cash & STI", "y0": 0.0, "y1": cv})
        dr, dt = _cum_stk((("Current Debt", s["cd"]), ("Long-Term Debt", s["ltd"]), ("Lease Liabilities", s["ls"])), p, div, {"g": "Debt"})
        stk.extend(dr); tops.extend([{"p": p, "s": "Cash", "v": cv, "l": _fmt(cv)}, {"p": p, "s": "Debt", "v": dt, "l": _fmt(dt)}])
    left = _vc(up, _stack(stk, tops, ps, ["Cash & STI", "Current Debt", "Long-Term Debt", "Lease Liabilities"], [TEAL, AMBER, NAVY, SLATE], "", u, g_ord=["Cash", "Debt"], w=430, h=205, fs=7.5))

    if cs and (mb := cs.maturity_buckets):
        md, _, mu = _scale([v for b in mb for v in b.series.values() if v is not None], ccy); ms, mr, mt = [], [], []
        for b in mb:
            its = [(k, fv) for k, v in b.series.items() if (fv := sf(v)) and fv > 0]
            ms.extend(k for k, _ in its if k not in ms); rb, tb = _cum_stk(its, b.period, md); mr.extend(rb); mt.append({"p": b.period, "v": tb, "l": _fmt(tb)})
        right: Any = _stack(mr, mt, [b.period for b in mb], ms, (PAL * 2)[: len(ms)], f"B. Debt Maturity Wall ({mu})", mu, w=420, h=305, fs=8.2)
    else:
        lat, trs = snaps[-1], (cs.tranches if cs else []); td_l = lat["td"]
        cl: list[tuple[str, float, str, str]] = [("Cash & STI", lat["cash"], TEAL, "c")]
        if (bc := lat.get("bc") or (cs.broad_cash_resources if cs else None)) and bc > lat["cash"]: cl.append(("Broad Cash Resources", bc, "#14B8A6", "c"))
        if trs: cl.extend((f"{_trunc(t.name, 29)} [{_SEN.get(t.seniority, (t.seniority, NAVY))[0]}]", abs(t.amount_reporting_ccy if t.amount_reporting_ccy is not None else t.amount), _SEN.get(t.seniority, ("", NAVY))[1], "d") for t in trs[:6])
        else: cl.extend((n, v, c, "d") for n, v, c in (("Current Debt", lat["cd"], AMBER), ("Long-Term Debt", lat["ltd"], NAVY)) if v > 0)
        if lat["ls"] > 0 and not any(t.seniority == "lease" for t in trs): cl.append(("Lease Liabilities", lat["ls"], SLATE, "d"))
        if (eq := lat["eq"]) and eq > 0: cl.append(("Shareholders' Equity", eq, BLUE, "e"))
        cd, csuf, cu = _scale([x[1] for x in cl], ccy)
        listed_cap = sum(v for _, v, _, k in cl if k != "c")
        cap_t = max(listed_cap, td_l + (lat["eq"] or 0.0)) or 1.0
        cr = [{"k": nm, "v": round(v / cd, 2), "l": f"{_fmt(v / cd, sym, csuf)}  ({f'{v / td_l:.2f}x Debt' if k == 'c' and td_l > 0 else f'{v / cap_t * 100:.1f}% Cap'})"} for nm, v, _, k in cl]
        right = _hbar(cr, [x[0] for x in cl], f"B. Claims Hierarchy & Subordination ({lat['label']})", cu, cols=[x[2] for x in cl], h=305, bh=22, fs=8.2)
    lat_nc = snaps[-1]["nc"]
    bits = (["Ratings: " + _sep(*cs.credit_ratings)] if cs and cs.credit_ratings else []) + (cs.summary_badges[:2] if cs and cs.summary_badges else []) + [f"Latest {snaps[-1]['label']} {'Net Cash' if lat_nc >= 0 else 'Net Debt'}: {_fmt(abs(lat_nc) / div, sym, suf)}"]
    return _finish(a, od, "07_capital_structure", "capital_structure", "Capital Structure & Liquidity", [left, right], sub="  |  ".join(bits), src=cs.source if cs and cs.source else None)

def _r07b(a: CA, od: Path) -> D | None:
    aa, fr = a.asset_anatomy, a.financial_ratios or {}
    cur_items = [x for x in (aa.current_assets_breakdown if aa else []) if sf(x.carrying_amount) is not None and x.carrying_amount > 0]
    nc_items = [x for x in (aa.non_current_breakdown if aa else []) if sf(x.carrying_amount) is not None and x.carrying_amount > 0]
    if aa and not cur_items and not nc_items:
        nc_items = [x for x in aa.ppe_breakdown if sf(x.carrying_amount) is not None and x.carrying_amount > 0]
    has_aa, fr_years = bool(cur_items or nc_items), _chrono(fr.get("years") or [], "fy_end", "fy_label")[-8:]
    has_fr = len(fr_years) >= 2
    if not has_aa and not has_fr: return None

    panels: list[Any] = []
    sub_bits: list[str] = []
    ccy = ((aa.currency if aa and aa.currency else "") or a.identity.financial_currency or "USD").strip().upper()
    sym = _sym(ccy)

    if has_aa and aa:
        tagged = [("cur", x) for x in sorted(cur_items, key=lambda x: x.carrying_amount, reverse=True)[:8]] + [("nc", x) for x in sorted(nc_items, key=lambda x: x.carrying_amount, reverse=True)[:6]]
        tot_a = sf(aa.total_assets) or sum(x.carrying_amount for _, x in tagged) or 1.0
        div, suf, u = _scale([x.carrying_amount for _, x in tagged], ccy)
        cat_pal = {"Cash & STI": TEAL, "Working Cap.": BLUE, "PP&E & Op.": NAVY, "Investments": AMBER, "Intangibles / Other": SLATE}
        ord_k, rows, seen_k, used_cats = [], [], set(), []
        for grp, x in tagged:
            bk = _trunc(x.name, 36)
            k = bk if bk not in seen_k else _trunc(f"{x.name} ({'Curr' if grp == 'cur' else 'NC'})", 36)
            seen_k.add(k); ord_k.append(k)
            cat = ("Cash & STI" if _CASH_RE.search(x.name) else "Working Cap.") if grp == "cur" else ("PP&E & Op." if _PPE_RE.search(x.name) else ("Investments" if _INV_RE.search(x.name) else "Intangibles / Other"))
            if cat not in used_cats: used_cats.append(cat)
            ratio = x.carrying_amount / tot_a if tot_a > 0 else None
            pct_v = _norm_pct(x.pct_of_total_assets, ratio)
            if pct_v is None and ratio is not None: pct_v = ratio * 100.0
            vs = _fmt(x.carrying_amount / div, sym, suf)
            rows.append({"k": k, "v": round(x.carrying_amount / div, 2), "l": f"{vs} ({pct_v:.1f}%)" if pct_v is not None else vs, "g": cat})
        pa_bits: list[str] = []
        gp = sf(aa.gross_ppe)
        if gp is not None and gp > 0:
            gd, gs, _ = _scale([gp], ccy); pa_bits.append(f"Gross PP&E {_fmt(gp / gd, sym, gs)}")
        dep_ref = (abs(ad) / gp) if gp and gp > 0 and (ad := sf(aa.accumulated_depreciation)) is not None else None
        if (dp := _norm_pct(aa.ppe_depreciated_pct, dep_ref)) is not None: pa_bits.append(f"{dp:.1f}% Depr.")
        elif dep_ref is not None: pa_bits.append(f"{dep_ref * 100.0:.1f}% Depr.")
        cip_val = next((x.carrying_amount for x in (aa.ppe_breakdown or []) if re.search(r"construction|cip", x.name, re.I)), None)
        cip_ref = (cip_val / gp) if cip_val is not None and gp and gp > 0 else None
        if (cp_v := _norm_pct(aa.cip_pct_of_gross_ppe, cip_ref)) is not None: pa_bits.append(f"CIP {cp_v:.1f}%")
        elif cip_ref is not None: pa_bits.append(f"CIP {cip_ref * 100.0:.1f}%")
        inv_pos = [x for x in (aa.inventory_breakdown or []) if x.carrying_amount > 0]
        raw_inv = next((x for x in inv_pos if "raw" in x.name.lower()), None)
        fg_inv = next((x for x in inv_pos if "finished" in x.name.lower()), None)
        inv_net = next((x.carrying_amount for x in cur_items if x.name.lower() == "inventory"), None)
        if raw_inv and fg_inv and inv_net and inv_net > 0:
            pa_bits.append(f"Inv Raw {raw_inv.carrying_amount / inv_net * 100:.0f}%/FG {fg_inv.carrying_amount / inv_net * 100:.0f}%")
        cdom = [c for c in cat_pal if c in used_cats]
        panels.append(_hbar(rows, ord_k, f"A. Balance-Sheet Asset Composition ({u})", f"Carrying Value ({u})", cf="g", cdom=cdom, cols=[cat_pal[c] for c in cdom], w=435 if has_fr else 740, h=max(280, 30 * len(ord_k)), bh=19, x_pad=1.36, leg=True, leg_cols=3, fs=8.2, sub=_sep(*pa_bits)))
        if aa.as_of: sub_bits.append(f"Balance Sheet As Of {aa.as_of}")
        if (ta := sf(aa.total_assets)) is not None and ta > 0:
            td, ts, _ = _scale([ta], ccy); sub_bits.append(f"Total Assets {_fmt(ta / td, sym, ts)}")

    if has_fr:
        ps = [str(r.get("fy_label") or str(r.get("fy_end", ""))[:4]) for r in fr_years]
        ann_by_lbl = {str(r.get("fy_label") or str(r.get("fy_end", ""))[:4]): r for r in a.annual_summary}
        ann_by_end = {str(r.get("fy_end") or ""): r for r in a.annual_summary}
        mrows: list[D] = []
        for p, r in zip(ps, fr_years):
            rm = {**(ann_by_end.get(str(r.get("fy_end") or "")) or ann_by_lbl.get(p) or {}), **r}
            if rm.get("roe") is None and rm.get("roe_pct") is None and rm.get("dupont_roe") is not None: rm["roe"] = rm["dupont_roe"]
            mrows.append(rm)
        lr, ls, lc = _melt(ps, mrows, (("ROE %", "roe", NAVY), ("Total-Cap ROIC %", "roic", TEAL), ("EBIT Margin %", "ebit_margin", AMBER)), pct=True)
        if lr:
            lat = dict(fr.get("latest") or {}) if isinstance(fr.get("latest"), Mapping) else (mrows[-1] if mrows else {})
            lfy = dict(fr.get("latest_fy") or {}) if isinstance(fr.get("latest_fy"), Mapping) else {}
            has_basis_break = bool(lat.get("is_interim")) and any(d.drift_type == "ebit_basis_divergence" for d in (a.drift_events or []))
            pick = lambda *ks: next((v for k in ks if (v := sf(lat.get(k))) is not None), None)
            pick_fy = lambda *ks: next((v for k in ks if (v := sf(lfy.get(k))) is not None), None)
            pb_bits: list[str] = []
            if (v := pick("current_ratio")) is not None: pb_bits.append(f"Curr {v:.2f}x")
            if (v := pick("quick_ratio")) is not None: pb_bits.append(f"Quick {v:.2f}x")
            if (v := pick("debt_to_ebitda", "gross_debt_to_ebitda", "total_debt_to_ebitda")) is not None: pb_bits.append(f"Debt/EBITDA {v:.1f}x")
            elif (v := pick("short_term_debt_pct")) is not None: pb_bits.append(f"ST Debt {v:.0f}%")
            if (v := pick("capex_to_da", "capex_da_ratio")) is not None: pb_bits.append(f"CapEx/D&A {v:.1f}x")
            elif (v := pick_fy("capex_to_da", "capex_da_ratio")) is not None: pb_bits.append(f"FY CapEx/D&A {v:.1f}x")
            if (zv := pick("altman_z_double_prime", "altman_z2", "altman_z_prime2", "altman_zpp")) is not None:
                zn_raw = str(lat.get("altman_zone") or lat.get("altman_z2_zone") or lat.get("altman_z_zone") or "").strip()
                zn = zn_raw.split("(")[0].strip() if zn_raw else ("Safe" if zv > 2.6 else ("Grey" if zv >= 1.1 else "Distress"))
                pb_bits.append(f"Altman Z'' {zv:.1f} ({zn})")
            if has_basis_break:
                pb_bits.append("Note: LTM uses IFRS EBIT vs Core FY")
            pb_chart = _line(lr, ps, ls, lc, ("B. " if panels else "") + "DuPont Return & Operating Efficiency (%)", "Percent (%)", w=430 if panels else 740, h=280, dashed={"EBIT Margin %"}, bold={"ROE %"}, sub=_sep(*pb_bits))
            if has_basis_break and len(ps) >= 2:
                br_rule = _ch([{"p": ps[-1]}]).mark_rule(color=CORAL, strokeDash=[4, 3], strokeWidth=1.4).encode(x=X("p:N", sort=ps))
                br_txt = _ch([{"p": ps[-1], "l": "IFRS Basis"}]).mark_text(align="right", dx=-4, dy=10, fontSize=7.4, fontWeight="bold", color=CORAL).encode(x=X("p:N", sort=ps), y=alt.value(8), text="l:N")
                pb_chart = alt.layer(pb_chart, br_rule, br_txt)
            panels.append(pb_chart)
            sub_bits.append(f"Multi-Year & LTM Ratios ({ps[0]}–{ps[-1]})" if lat.get("is_interim") else f"Multi-Year Ratios ({ps[0]}–{ps[-1]})")

    if not panels: return None
    return _finish(a, od, "07b_asset_and_balance_sheet_ratios", "capital_structure", "Asset Anatomy & Balance-Sheet Ratios", panels, sub="  |  ".join(sub_bits) or "Balance-sheet asset composition & multi-year ratio health", src=(aa.source if aa and aa.source else None), h_gap=52, pad_r=56)

def _r09(a: CA, od: Path) -> D | None:
    og, gv, hs = a.ownership_graph, a.governance, []
    if og and og.edges:
        nm_m = {n.entity_id: n for n in og.nodes}
        sh = [e for e in og.edges if (e.voting_pct is not None or e.economic_pct is not None) and ((s := nm_m.get(e.source_id)) is None or s.entity_type in {"person", "shareholder", "public_float"})] or [e for e in og.edges if e.voting_pct is not None]
        by_s: dict[str, D] = {}
        for e in sh:
            nm, sc = f"{nm_m[e.source_id].name if e.source_id in nm_m else e.source_id}" + (f" ({e.share_class})" if e.share_class else ""), max(e.voting_pct or 0.0, e.economic_pct or 0.0)
            if e.source_id not in by_s or sc > by_s[e.source_id]["sc"]: by_s[e.source_id] = {"n": _trunc(nm, 44), "vt": e.voting_pct, "ec": e.economic_pct, "c": e.is_controller, "sc": sc}
        hs = sorted(by_s.values(), key=lambda x: x["sc"], reverse=True)[:7]
    ex = sorted(gv.executives, key=lambda e: e.tenure_years, reverse=True)[:8] if gv and gv.executives else []
    if not hs and not ex: return None
    panels = []
    if hs:
        hr = [{"k": h["n"], "m": m, "v": round(v, 1), "l": f"{v:.1f}%"} for h in hs for m, v in (("Voting Power %", h["vt"]), ("Economic Stake %", h["ec"])) if v is not None]
        wd, rt = (og.wvr_control_wedge_pp, og.vote_to_econ_ratio) if og else (None, None)
        both_ve = [h for h in hs if h["vt"] is not None and h["ec"] is not None]
        if wd is None and (ct := next((h for h in both_ve if h["c"]), both_ve[0] if both_ve else None)):
            wd, rt = ct["vt"] - ct["ec"], (ct["vt"] / ct["ec"] if ct["ec"] > 0 else None)
        panels.append(_hbar(hr, [h["n"] for h in hs], "A. Voting Power vs Economic Ownership (%)", "Share (%)", cf="m", cdom=["Voting Power %", "Economic Stake %"], cols=[NAVY, TEAL], w=390 if ex else 720, h=max(245, 52 * len(hs)), x_pad=1.28, x_cap=108.0, leg=True, grp=True, fs=8.2, sub=_wvr(wd, rt, "One-Share-One-Vote Alignment")))
    if ex:
        eo = [_trunc(f"{e.name} ({e.role})", 28) for e in ex]
        er = [{"k": nm, "v": round(e.tenure_years, 1), "l": f"{e.tenure_years:.1f}y" + (f"  |  {_trunc(d, 38)}" if (d := _sep(e.pedigree, e.mandate)) else ""), "g": "Founder" if e.is_founder else "External / Promoted"} for nm, e in zip(eo, ex)]
        panels.append(_hbar(er, eo, "B. C-Suite Tenure & Pedigree", "Tenure (Years)", cf="g", cdom=["Founder", "External / Promoted"], cols=[NAVY, TEAL], w=340 if hs else 620, h=max(245, 36 * len(ex)), bh=20, x_pad=1.28, leg=True, fs=8.0, sub=_sep(*gv.metadata_badges[:3]) if gv and gv.metadata_badges else "Leadership continuity & operational pedigree"))
    return _finish(a, od, "09_management_governance", "management_governance", "Governance, Control & Leadership", panels, sub="Control wedge vs economic alignment & C-suite institutional tenure", src=(gv.source if gv and gv.source else "") or (og.source if og and og.source else "Proxy / Annual Report"), h_gap=44, pad_r=175 if ex else 40)


# Chart 08: Legal/VIE Ownership Graph & Operating Organization (Matplotlib)

def _r08(a: CA, od: Path) -> D | None:
    og, org = a.ownership_graph, a.operating_org
    ho, hr = bool(og and og.nodes), bool(org and (org.divisions or org.apex_title))
    if not ho and not hr: return None
    import matplotlib; matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch as FBP

    box = lambda ax, x, y, w, h, fc, ec, ls="-", lw=1.3, p=0.3, r=1.4: ax.add_patch(FBP((x, y), w, h, boxstyle=f"round,pad={p},rounding_size={r}", facecolor=fc, edgecolor=ec, linestyle=ls, linewidth=lw, zorder=3))
    arr = lambda ax, x0, y0, x1, y1, c, ls="-", lw=1.2: ax.annotate("", (x1, y1), (x0, y0), arrowprops={"arrowstyle": "-|>,head_length=0.42,head_width=0.25", "color": c, "lw": lw, "ls": ls}, zorder=2)
    tx = lambda ax, x, y, s, sz, c=CHARCOAL, b=False, ha="center", va="center", z=4, bbx=None: ax.text(x, y, s, fontsize=sz, fontweight="bold" if b else "normal", color=c, ha=ha, va=va, zorder=z, **({"bbox": bbx} if bbx else {}))
    bb = lambda fc, ec="none", p=0.22: {"boxstyle": f"round,pad={p}", "facecolor": fc, "edgecolor": ec, "linewidth": 0.8}
    def pane(rect: list[float], hd: str) -> Any:
        ax = fig.add_axes(rect); ax.set_xlim(0, 100); ax.set_ylim(0, 100); ax.axis("off"); tx(ax, 0.5, 97.5, hd, 10.8, NAVY, True, "left", "top"); return ax

    both = ho and hr
    fig = plt.figure(figsize=(11.8, 6.8 if both else 6.0), facecolor=WHITE)
    title = f"{_display_name(a.identity.company_name)} — Legal Control & Operating Architecture"
    fig.text(0.025, 0.955, title, fontsize=13.5, fontweight="bold", color=NAVY)
    subs = ([w] if og and (w := _wvr(og.wvr_control_wedge_pp, og.vote_to_econ_ratio)) else []) + ([f"{len(org.divisions)} Operating Divisions"] if org and org.divisions else [])
    fig.text(0.025, 0.922, "  |  ".join(subs) or "Legal entity ownership hierarchy & executive operating structure", fontsize=9.2, color=SLATE)

    if ho and og:
        ax = pane([0.02, 0.075, 0.535 if both else 0.95, 0.81], f"{'A. ' if both else ''}{og.title}")
        tiers: dict[int, list[Any]] = defaultdict(list)
        for n in og.nodes: tiers[int(n.tier)].append(n)
        tks = sorted(tiers); ys = [84 - i * (67 / max(len(tks) - 1, 1)) for i in range(len(tks))] if len(tks) > 1 else [54]
        bh, pos = min(13.8, 52.0 / max(len(tks), 1)), {}
        for ti, tk in enumerate(tks):
            grp, ym = tiers[tk], ys[ti]; k = len(grp); bw = min(38.0, (85.0 - 2.6 * (k - 1)) / max(k, 1)); x0 = 13.5 + (85.0 - (k * bw + max(k - 1, 0) * 2.6)) / 2
            tx(ax, 0.2, ym, _trunc(next((n.tier_label for n in grp if n.tier_label), f"T{tk}"), 14), 6.6, SLATE, True, "left")
            for j, nd in enumerate(grp):
                cx = x0 + j * (bw + 2.6) + bw / 2; pos[nd.entity_id] = (cx, ym, bw, bh, tk)
                fc, ec, ls, tc, sc = _NSTY.get("person" if nd.entity_type == "shareholder" else nd.entity_type, (WHITE, BORDER, "-", CHARCOAL, SLATE))
                box(ax, cx - bw / 2, ym - bh / 2, bw, bh, fc, ec, ls, 1.4); ww = max(16, int(bw * (1.05 if both else 1.5)))
                st_raw = _sep(nd.jurisdiction or "", nd.subtitle)
                st_lines = textwrap.wrap(st_raw, width=ww + 6)[:2] if st_raw else []
                nm_lines = textwrap.wrap(nd.name, width=ww)[:2]
                tx(ax, cx, ym + (bh * 0.20 if st_lines else 0), "\n".join(nm_lines), 7.1, tc, True)
                if st_lines: tx(ax, cx, ym - bh * 0.22, "\n".join(st_lines), 5.8, sc)
        in_d: dict[str, int] = defaultdict(int); bands: dict[tuple[int, int], list[Any]] = defaultdict(list)
        for e in og.edges:
            if e.source_id in pos and e.target_id in pos: in_d[e.target_id] += 1; bands[(pos[e.source_id][4], pos[e.target_id][4])].append(e)
        for (st_tier, tt_tier), b_ed in bands.items():
            for i, e in enumerate(b_ed):
                sx, sy, sw, sh, _ = pos[e.source_id]; tx_, ty, tw, th, _ = pos[e.target_id]
                col, ls, lw = _ESTY.get("direct_equity" if e.control_type == "trust" else e.control_type, (SLATE, "-", 1.2))
                lbl = e.label.strip() or " / ".join(p for p in (f"{e.economic_pct:.1f}%E" if e.economic_pct is not None else "", f"{e.voting_pct:.1f}%V" if e.voting_pct is not None else "") if p)
                if st_tier == tt_tier:
                    # Same-tier horizontal/under-routed edge (e.g., PRC WFOE -> PRC VIE contractual control).
                    y_arc = sy - sh / 2 - (3.8 + 2.4 * i)
                    ax.plot([sx, sx, tx_], [sy - sh / 2 - 0.35, y_arc, y_arc], color=col, linestyle=ls, linewidth=lw, zorder=2)
                    arr(ax, tx_, y_arc, tx_, ty - th / 2 - 0.55, col, ls, lw)
                    if lbl:
                        tx(ax, (sx + tx_) / 2, y_arc, _trunc(lbl, 22), 5.9, col, True, z=5, bbx=bb(WHITE, col))
                else:
                    y0, y1 = sy - sh / 2 - 0.35, ty + th / 2 + 0.55; ym = y1 + (y0 - y1) * (0.28 + 0.44 * (i + 1) / (len(b_ed) + 1))
                    ax.plot([sx, sx, tx_], [y0, ym, ym], color=col, linestyle=ls, linewidth=lw, zorder=2); arr(ax, tx_, ym, tx_, y1, col, ls, lw)
                    if lbl:
                        bx, by = (sx, y0 - (y0 - y1) * 0.38) if in_d[e.target_id] > 1 else (tx_, y1 + 3)
                        tx(ax, bx, by, _trunc(lbl, 22), 5.9, col, True, z=5, bbx=bb(WHITE, col))
        for i, (lbl, col, ls) in enumerate((("Equity / Control", NAVY, "-"), ("Voting Rights", TEAL, "-"), ("VIE Contractual", AMBER, "--"), ("Affiliate", BLUE, ":"))):
            lx = 4 + i * 24; ax.plot([lx, lx + 4.5], [2.4, 2.4], color=col, linestyle=ls, linewidth=1.6); tx(ax, lx + 5.5, 2.4, lbl, 6.5, SLATE, ha="left")

    if hr and org:
        ax = pane([0.568 if both else 0.04, 0.075, 0.412 if both else 0.92, 0.81], f"{'B. ' if both else ''}{org.title}")
        ay, ah = 79.5, 13; box(ax, 2, ay, 96, ah, NAVY, NAVY, lw=1.2, p=0.35, r=1.6)
        tx(ax, 5, ay + ah * 0.68, _trunc(org.apex_title or _display_name(a.identity.company_name), 56), 8.8, WHITE, True, "left")
        if asub := _sep(org.apex_leader, org.apex_scope): tx(ax, 5, ay + ah * 0.28, _trunc(asub, 86), 6.9, BORDER, ha="left")
        divs, sp = list(org.divisions)[:7], list(org.shared_platforms)[:6]; d_bot, d_top = (18 if sp else 5), ay - 3.2
        if divs:
            ch, lcy = min(13.8, (d_top - d_bot - 2.2 * max(len(divs) - 1, 0)) / len(divs)), d_top
            for i, d in enumerate(divs):
                cy = lcy = d_top - i * (ch + 2.2) - ch / 2; hl, mb = d.highlight, d.metric_badge
                box(ax, 11, cy - ch / 2, 87, ch, TEAL_TINT if hl else LIGHT_BG, TEAL if hl else BORDER, lw=1.5 if hl else 1.1)
                arr(ax, 6.0, cy, 10.8, cy, NAVY); tx(ax, 13.5, cy + ch * 0.22, _trunc(d.name, 40 if mb else 56), 7.8, NAVY, True, "left")
                if meta := _sep(d.leader, d.scope):
                    ml = "\n".join(textwrap.wrap(meta, width=54 if mb else 76)[:2])
                    tx(ax, 13.5, cy - ch * 0.20, ml, 6.1, SLATE, ha="left")
                if mb: tx(ax, 95.8, cy + ch * 0.16, _trunc(mb, 22), 6.5, WHITE, True, "right", z=5, bbx=bb(TEAL if hl else NAVY, p=0.32))
            ax.plot([6.0, 6.0], [ay, lcy], color=NAVY, linewidth=1.3, zorder=2)
        if sp:
            tx(ax, 2, 13.4, "Shared Platforms & Enabling Infrastructure", 7.4, SLATE, True, "left")
            cols = min(len(sp), 3); cw = (96 - 2.2 * (cols - 1)) / cols
            for i, chp in enumerate(sp):
                ri, ci = divmod(i, cols); cx, cy = 2 + ci * (cw + 2.2), 6.8 - ri * 5.6
                box(ax, cx, cy, cw, 4.4, NAVY_TINT, "#94A3B8", lw=0.8, p=0.2, r=1); tx(ax, cx + cw / 2, cy + 2.2, _trunc(chp, 24), 6.6, NAVY, True)

    fig.text(0.028, 0.025, f"Source: {(og.source if og and og.source else 'Company filings & corporate registry disclosures').strip()} | Data cutoff: {a.data_cutoff_date}", fontsize=8.2, style="italic", color=SLATE)
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=240, facecolor=WHITE, edgecolor="none"); plt.close(fig)
    return _write_png(buf.getvalue(), od / "08_company_structure.png", "08_company_structure", title, "company_structure")


_RENDERERS = (_r01, _r01b, _r02, _r02b, _r03, _r04, _r05, _r06, _r07, _r07b, _r08, _r09)

def render_all_charts(anatomy: CA | M, output_dir: Path | str) -> list[D]:
    """Validate Zone-D safety and render all applicable charts directly from CompanyAnatomy."""
    assert_no_zone_d(anatomy)
    model = anatomy if isinstance(anatomy, CA) else CA.model_validate(anatomy)
    out_dir = Path(output_dir); out_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[D] = []
    for fn in _RENDERERS:
        try:
            if entry := fn(model, out_dir):
                rendered.append(entry)
        except Exception:
            continue
    return rendered
