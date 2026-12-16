"""Deterministic AIS claim-level attribution and epistemic auditor for company-deep-research v2."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from typing import Any, Literal

from .io_utils import safe_float
from .model import CdrModel, CompanyAnatomy, SourceCoverage

Row = dict[str, Any]


class AuditFinding(CdrModel):
    severity: Literal["ERROR", "WARN", "INFO"]
    check_id: str
    section: str
    line: int | None = None
    message: str
    evidence: str = ""


class AuditResult(CdrModel):
    passed: bool
    error_count: int
    warn_count: int
    checked_pillars: list[int] = []
    numeric_tieouts: list[Row] = []
    ais_summary: Row = {}
    data_integrity_summary: Row = {}
    missing_blind_spots: list[str] = []
    embedded_charts: list[Row] = []
    findings: list[AuditFinding] = []


@dataclass(frozen=True)
class _Doc:
    lines: list[str]
    body: list[tuple[int, str]]
    headings: list[tuple[int, str, int]]
    pillars: dict[int, tuple[str, int, int, str]]
    images: list[tuple[str, str, int, str]]
    anatomy: Row
    sources_span: tuple[int, int] | None = None

    def in_sources(self, ln: int) -> bool:
        return self.sources_span is not None and self.sources_span[0] <= ln <= self.sources_span[1]

    def sec(self, ln: int | None, default: str = "Report") -> str:
        if ln is None:
            return default
        if self.in_sources(ln):
            return "Sources"
        return next((f"Pillar {n}" for n, (_, s, e, _) in self.pillars.items() if s <= ln <= e), next((t[:60] for _, t, h in reversed(self.headings) if h <= ln), default))


_re = re.compile
_ci = lambda p: _re(p, re.I)
_ws = lambda p: _re(p.replace(" ", r"\s+"), re.I)
_issue = lambda sev, cid, sec, msg, ln=None, ev="": AuditFinding(severity=sev, check_id=cid, section=sec, line=ln, message=msg, evidence=ev)

_FENCE_RE, _HDR_RE, _HR_RE = _re(r"^\s*(`{3,}|~{3,})"), _re(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$"), _re(r"^\s*(?:[-*_]\s*){3,}$")
_LIST_RE, _IMG_RE = _re(r"^(?:[-*+]|\d+[.)])\s+"), _re(r"!\[(?P<alt>[^\]]*)\]\((?P<path>[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_PKW_RE, _PNUM_RE = _ws(r"\bpillar\s*(10|[1-9])\b"), _re(r"^(10|[1-9])(?:\.(?!\d)|[\)\:\-\u2013\u2014]|\s+[\-\u2013\u2014:])\s*\S")
_ANAT_RE, _DASH_RE = _ws(r"executive anatomy|1-?page|anatomy card"), _ws(r"(?:sector ceo|ceo|sector) (?:operating )?dashboard|sector ceo")
_STAG_RE, _BS_HDR_RE = _ws(r"(?:retrospective )?credibility stagger|stagger chart|retrospective credibility|guidance vs\.? actual"), _ws(r"blind[\s-]*spot register|what public data cannot see")
_ASSET_KW_RE = _ws(r"\b(?:pp&e|property,?\s+plant|current assets|factories|stores|facilities)\b")
_RATIO_KW_RE = _ws(r"\b(?:dupont|current ratio|quick ratio|solvency|altman|debt\s*/\s*ebitda|interest coverage)\b")
_PEER_BENCH_KW_RE = _ws(r"\b(?:peer median|vs\.?\s+peer|peer benchmark|peer ratio|compared to peers|comp(?:arable)? median)\b")
_WATCHPOINT_KW_RE = _ws(r"\b(?:watchpoints?|monitoring triggers?|cfo triggers?|early[\s-]warning triggers?|pay attention|leading indicator|clear(?:s)?\s*/\s*escalate)\b")
_WATCHPOINT_NUM_RE = _ci(r"(?:>=|<=|[<>]\s*\d|\b(?:above|below|exceeds?|falls?\s+below|rebounds?\s+above|drops?\s+below)\s+(?:[A-Z]{2,3}\s*)?[\d$£€¥])")
_TREND_EVAL_KW_RE = _ws(r"\b(?:driven by|compression|inflect(?:ed|ing|ion)|operating leverage|volatile|volatility|deteriorat(?:ed|ing)|improv(?:ed|ing)|healthy|weakening|structurally benign|basis break)\b")
_SOFT_FORECAST_RE = _ws(r"\b(?:once\s+[a-z0-9/\-\s]{2,32}\s+normalizes?|as\s+(?:newly\s+commissioned\s+)?factories\s+ramp|will\s+(?:rebound|recover|stabilize|improve|normalize)\s+(?:in|by|over)|expected\s+(?:h[12]|q[1-4]|fy\d\d)\s+(?:recovery|rebound))\b")
_UNATTRIBUTED_CAUSAL_SPEC_RE = _ws(
    r"\b(?:customers?\s+(?:switched|fled|abandoned|defected)\b.{0,45}\bbecause\b"
    r"|because\s+of\s+(?:poor|weak|inferior|bad|failing)\s+(?:innovation|execution|strategy|leadership|products?)"
    r"|proving\s+(?:that\s+)?management\b)"
)
_PRIMARY_DRIVER_RE = _ws(r"\b(?:primarily|mainly|largely)\s+(?:driven|caused)\s+by\b")
_ATTRIB_SPEAKER_RE = _ws(r"\b(?:management|the\s+company|filings?|item\s+7|note\s+\d+|per\s+the|disclosed|attributed|stated|reported)\b")
_VALID_EVIDENCE_CLASSES = frozenset({
    "reported_fact",
    "derived_calculation",
    "management_attributed",
    "assumption_dependent",
    "historical_causal_inference",
})
_CORP_SUFFIX_RE = _ci(r",?\s*\b(?:inc\.?|corp\.?|corporation|company|co\.?|ltd\.?|limited|plc|nv|sa|ag|se|holdings?)\b\.?$")
_WEAK_METRIC_PATS: dict[str, re.Pattern[str]] = {
    "roic_operating": _ci(r"\b(?:operating\s+roic|roic)\b"),
    "roic": _ci(r"\broic\b"),
    "roe": _ci(r"\broe\b|return on equity"),
    "roa": _ci(r"\broa\b|return on assets"),
    "gross_margin": _ci(r"gross margin|\bgm\b"),
    "ebit_margin": _ci(r"ebit margin|operating margin"),
    "fcf_margin": _ci(r"fcf margin|free cash flow margin"),
    "asset_turnover": _ci(r"asset turnover"),
    "defensive_interval_days": _ci(r"defensive interval"),
    "dso": _ci(r"\bdso\b|days sales"),
    "dio": _ci(r"\bdio\b|days inventory"),
    "ccc": _ci(r"\bccc\b|cash conversion cycle"),
    "fixed_asset_turnover": _ci(r"fixed asset turnover|pp&e turn"),
    "debt_to_equity": _ci(r"debt\s*/\s*equity|debt\s*/\s*eq"),
    "debt_to_ebitda": _ci(r"debt\s*/\s*ebitda"),
    "net_debt_to_ebitda": _ci(r"net debt\s*/\s*ebitda"),
    "cfo_to_debt": _ci(r"cfo\s*/\s*debt|cfo to debt"),
    "ffo_to_debt": _ci(r"ffo\s*/\s*debt|ffo to debt"),
    "interest_coverage_ebit": _ci(r"interest coverage|ebit\s*/\s*interest"),
    "sloan_accrual_ratio": _ci(r"sloan"),
    "altman_z_double_prime": _ci(r"altman"),
}

# Narrow scope-disclaimer and ASC 820 / IFRS 9 carveouts.
_SCOPE_DISC_RE = _ws(r"\b(?:(?:no|zero|excludes?(?: all| any)?) (?:forecasts?|projections?|valuations?|dcf|price targets?|target prices?|ratings?|recommendations?|investment advice|buy\s*/\s*hold\s*/\s*sell|zone[\s-]?d)|not investment advice|does not include|forbidden|zone[\s-]?d|strictly excluded|non-?goals?)\b")
_DISC_HDR_RE = _ci(r"\b(?:epistemic|scope|guardrail|disclaimer|methodology|boundary|non-?goal|policy|no|zero|excludes?|forbidden|zone[\s-]?d)\b")
_ASC820_RE = _ws(r"\b(?:asc\s*820|ifrs\s*(?:9|13)|fvpl|fvtpl|fvoci|level [123] fair value)\b|\bfair value of (?:plan assets|derivatives?|hedg\w+|contingent consideration|level [123]|marketable securities|(?:long-?term )?debt|financial (?:assets?|liabilities|instruments?)|share-?based|options?|rsus?|warrants?|investments?|equity securities|loans?|goodwill|collateral)\b")

FORBIDDEN_HEADING_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (p.rstrip("?"), _ws(rf"\b{p}\b"))
    for p in "valuation|dcf|discounted cash flow|price targets?|target prices?|investment recommendations?|coverage ratings?|analyst ratings?|buy\\s*/\\s*hold\\s*/\\s*sell|bull\\s*/\\s*base\\s*/\\s*bear|financial forecasts?|earnings forecasts?|forward projections?|stock outlook".split("|")
)
_RAT = r"(?:strong )?(?:buy|sell|hold|outperform|underperform|overweight|underweight)"
ZONE_D_BODY_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("ZONE_D_RATING", "Forbidden rating", _ws(rf"\b(?:{_RAT} (?:rating|recommendation)|we recommend (?:buying|selling|holding|accumulating|shorting)|rating\s*:\s*{_RAT})\b")),
    ("ZONE_D_PRICE_TARGET", "Forbidden price target", _ws(r"\b(?:target prices?|price targets?)\b")),
    ("ZONE_D_VALUATION_JUDGMENT", "Forbidden valuation/DCF/upside", _ws(r"\b(?:undervalued|overvalued|fairly valued|(?:attractive|compelling) entry(?: point)?|(?:intrinsic|fair) value (?:of|estimate|range|is|per share)|(?:discounted cash flow|reverse[- ]dcf) (?:model|valuation|implies|yields)|(?:upside|downside) (?:of|potential of) [\+\-]?\d+(?:\.\d+)?%)\b")),
    ("ZONE_D_ANALYST_FORECAST", "Forbidden forecast", _ws(r"\b(?:we (?:forecast|project|estimate|expect|predict)|projected (?:revenue|ebit|ebitda|eps|fcf|net income|margin)|future operating cash flow|without requiring new (?:debt|borrowing))\b")),
    ("ZONE_D_FORWARD_FY_ESTIMATE", "Forbidden FY/CY estimate", _ci(r"\b(?:FY|CY)\s?20\d\dE\b")),
)

_INLINE_CODE_STRIP_RE = _re(r"`[^`\n]+`")
_SOURCES_HDR_RE = _ci(r"^(?:sources|references|source\s+registry|bibliography|works\s+cited)\b")
_SOURCE_TABLE_DEF_RE = _re(r"^\|\s*\[?(\d+)\]?\.?\s*\|")
_SOURCE_LINE_DEF_RE = _re(r"^(?:[-*+]\s+)?(?:\[(\d+)\]|(\d+)\.)\s+\S")
_NUM_CIT_RE = _re(r"(?<!\!)\[(\d+(?:\s*[-,]\s*\d+)*)\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))")
_VERBOSE_CIT_RE = _ci(
    r"(?<!\!)\[(?!\!)(?!\d+(?:\s*[-,]\s*\d+)*\])(?!(?:basis|ok|n/a|na|tbd|unaudited|audited)\])[^\]\n]{4,120}\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))"
)
_CIT_RE = _ci(rf"(?:{_NUM_CIT_RE.pattern}|{_VERBOSE_CIT_RE.pattern})")
_FX = "USD|EUR|GBP|JPY|HKD|CAD|CHF|CNY|RMB"
_SUF = r"(?:(?:tr|b|m)illions?|thousands?|tn|bn|mn|mm|[TBMK])"
_CCY = rf"(?:(?:US|HK|CA|AU|SG|NZ|C|A)?[\$€£¥]|(?:{_FX})\s+)"
_QUANT_RE = _ws(rf"(?:{_CCY}\s*\d[\d,]*(?:\.\d+)?(?:\s*{_SUF})?|(?<![A-Za-z0-9])\d+(?:\.\d+)?\s*(?:%|bps\b|basis points?|percentage points?|\bpp\b))")
_SUBSEGMENT_QUALIFIER_RE = _ws(r"\b(?:segment|services|cloud|product|geographic|regional|north america|emea|apac|international|domestic|deferred|unearned|recurring|subscription|licensing|advertising|hardware|software|per (?:share|employee|user)|q[1-4]\b|(?:first|second|third|fourth) quarter|(?:three|six|nine) months|half-?year|h[12]\b|ttm|ltm|ytd|(?:trailing|last) twelve months|quarterly|interim)\b")
_INTERIM_RE = _ci(r"\b(?:q[1-4]|[1-4]q|h[12]|[12]h|6m|9m|ttm|ltm|ytd|quarterly|interim)\b")
_LTM_RE, _REV_RE, _LATEST_CTX_RE = _ws(r"\b(?:ltm|ttm|(?:trailing|last) twelve months)\b"), _ws(r"\b(?:total |consolidated |net )?revenues?\b(?!\s+retention\b)|\bnet sales\b"), _ws(r"\b(?:total|consolidated|latest fy|full[- ]year|annual)\b")

METRIC_SPECS = tuple(
    (k, lbl, (k, *ks.split()), _ws(p), ua, _ci(f"{_ws(ex).pattern}|{_SUBSEGMENT_QUALIFIER_RE.pattern}") if ex else _SUBSEGMENT_QUALIFIER_RE)
    for k, lbl, ks, p, ua, ex in (
        ("revenue", "Revenue", "total_revenue sales", _REV_RE.pattern, False, ""),
        ("ebit", "EBIT", "operating_income", r"\bebit\b(?!da)|\boperating (?:income|profit|earnings)\b", False, ""),
        ("cfo", "CFO", "operating_cash_flow", r"\bcfo\b|\boperating cash flow\b|\bcash (?:from|provided by) operating activities\b", False, ""),
        ("capex", "CapEx", "capital_expenditures", r"\bcapex\b|\bcapital expenditures?\b|\bpurchases? of (?:property|pp&e)\b", True, ""),
        ("statement_fcf", "FCF", "free_cash_flow fcf", r"\bstatement fcf\b|\bfree cash flow\b|\bfcf\b", False, ""),
        ("cash", "Cash", "cash_and_equivalents total_cash", r"\bcash (?:and|&) (?:cash equivalents|short-?term investments|sti\b|marketable securities)\b|\btotal cash\b|\bcash balance\b|^\s*\*?\*?cash\*?\*?\s*$", False, r"\bcash flow\b"),
        ("total_debt", "Total Debt", "debt total_borrowings", r"\btotal debt\b|\bgross debt\b|\btotal borrowings\b", False, r"\bnet debt\b"),
    )
)

_SCALE_MAP = {t: m for m, ts in ((1e12, "t tn trillion"), (1e9, "b bn billion"), (1e6, "m mn mm million"), (1e3, "k thousand")) for t in ts.split()}
_SCALE_HINTS = tuple((_ci(rf"\(\s*[\$€£¥]?\s*in\s+{w}s\s*\)|\(\s*[\$€£¥]\s*{a}\s*\)|\bin\s+{w}s\b|\b(?:{_FX})\s*{a}\b"), m) for w, a, m in (("trillion", "t", 1e12), ("billion", "bn?", 1e9), ("million", "m[nm]?", 1e6), ("thousand", "k", 1e3)))
_NUM_RE = _ci(rf"(?<![A-Za-z0-9_])(?P<po>\()?(?P<s1>[-−])?(?P<ccy>{_CCY})?(?P<s2>[-−])?(?P<num>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)(?:\s*(?P<suf>{_SUF}))?(?P<pc>\))?(?![A-Za-z0-9_%])")
_NF_PRE_RE, _NF_POST_RE = _ci(r"(?:fy|cy|q[1-4]|item|note|pillar|asc|asu|fasb|sec|page|pp?\.|part|section|form|rule|reg)\s*$"), _ws(r"^\s*(?:%|x\b|bps?\b|basis points?|years?|months?|days?|quarters?)")

# Mutually non-colliding letter-boundary patterns for all 7 visual families.
_SEP = r"[\s_-]?"
CHART_CATEGORY_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (cat, lbl, _ci(f"(?<![a-z])(?:{raw.replace('~', _SEP)})(?![a-z])"))
    for cat, lbl, raw in (
        ("historical_trends", "Historical Trends", r"historical|operating~(?:trends?|performance)|financial~trends?|revenue~trends?|roic|cash~flow|margins?|segments?|kpis?|working~capital|capalloc|capital~allocation"),
        ("quarterly_momentum", "Quarterly Momentum", r"quarterly|quarters?|ttm|ltm|interim~momentum|q[1-4]~20\d\d|ytd~trends?"),
        ("geographic_distribution", "Geographic Distribution", r"geo|geographic(?:al)?|region(?:al|s)?|countr(?:y|ies)|maps?"),
        ("competitor_and_comp_trends", "Competitor & Comp Trends", r"comps?|competitors?|peers?|market[\s._-]?share|battlefield"),
        ("capital_structure", "Capital Structure", r"capital~structure|debt~maturity|funding~stack|claims~hierarchy|leverage|liquidity~stack|asset~anatomy|balance~sheet~ratios|dupont|financial~ratios"),
        ("company_structure", "Company Structure", r"company~structure|legal~entity|org~chart|operating~structure|subsidiar(?:y|ies)?|vie~structure|corporate~structure"),
        ("management_governance", "Management & Governance", r"management|leadership|governance|voting~power|executive~tenure|c~suite|board"),
    )
)

# Negative lookahead prevents "Blind-Spot Register" heading false-matches.
BLINDSPOT_KEYWORD_MAP: dict[str, re.Pattern[str]] = {
    sid: _ws(rf"\b(?:{pat})\b")
    for sid, pat in (
        ("earnings_call_qa_transcripts", r"transcripts?|q\s*&\s*a|earnings calls?"), ("uk_companies_house", r"companies house|uk\b"),
        ("jp_edinet", r"edinet|japan|yuho"), ("uspto_odp", r"uspto|patents?|ip filings?"),
        ("courtlistener", r"courtlistener|dockets?|litigation|lawsuits?"), ("customs_bills_of_lading", r"customs|bills? of lading|shipments?"),
        ("employee_culture_platforms", r"glassdoor|blind(?!-?\s*spot)|teamblind|linkedin|levels\.fyi|culture|employee reviews?|workplace"),
        ("customer_review_platforms", r"g2|trustpilot|gartner|customer reviews?"), ("state_courts_and_warn", r"chancery|state courts?|warn act"),
        ("fdic", r"fdic|bankfind|call reports?"), ("openfda", r"fda|openfda"),
        ("clinicaltrials", r"clinicaltrials|clinical trials?"), ("epa_echo", r"epa|environmental"),
    )
}
_BS_STOP = frozenset("and the for with from api data source sources tier public free optional key platforms platform feeds feed records filings".split())
_QEND_MO = {"mar": 3, "jun": 6, "sep": 9, "dec": 12}
_ISO_RE, _ISO_QEND_RE = _re(r"^(\d{4})-(\d{2})-(\d{2})(?:\b|T)"), _re(r"\b(20\d\d)[-/](03[-/]31|06[-/]30|09[-/]30|12[-/]31)\b")
_UG = r"(?![a-z0-9.%])(?!\s*(?:%|bps\b|[mb]illion\b|thousand\b|[mb]n\b))"
_Q_RE = _ci(rf"\b(?:q([1-4])|([1-4])q)[\s'/_-]*(fy\s*)?(?:(20\d\d)|(\d\d)){_UG}")
_H_RE = _ci(rf"(?<![$€£¥0-9.])\b(h[12]|[12]h|6m|9m)[\s'/_-]*(fy\s*)?(?:(20\d\d)|(\d\d)){_UG}")
_CCY_PRE_RE = _ci(rf"(?:{_FX})\s*$")
_PROSE_QEND_RE = _ci(r"\b(?:(?:mar(?:ch|\.)?\s+31|jun(?:e|\.)?\s+30|sept?(?:ember|\.)?\s+30|dec(?:ember|\.)?\s+31),?\s+20\d\d|(?:31\s+mar(?:ch|\.)?|30\s+jun(?:e|\.)?|30\s+sept?(?:ember|\.)?|31\s+dec(?:ember|\.)?)\s+20\d\d)\b")
_FUT_RE = _ws(r"\b(?:matur(?:es?|ity|ities|ing)|due (?:in|on|by)|expir(?:es?|ing|ation)|effective (?:after|on|for|date)|loe\b|loss of exclusivity|sunset|callable|redemption|covenant step|regulatory|ruling|hearing|scheduled)\b")
_TIE_KEYS = "metric label expected status matched_value raw_match relative_diff_pct tolerance_pct line citation_present excerpt".split()
_CCY_HINT_RE = _ci(rf"(?:\b(?P<iso>{_FX})\b|(?P<sym>(?:US|HK|CA|AU|SG|NZ|C|A)?[\$€£¥]))")
_DIGITS_RE = _re(r"(\d+(?:,\d{3})*(?:\.(\d+))?)")


def _norm_ccy_tok(raw: str) -> str:
    s = (raw or "").strip().upper()
    if not s:
        return ""
    if s in {"$", "US$", "USD"}:
        return "USD"
    if s in {"CNY", "RMB"}:
        return "CNY"
    if s in {"€", "EUR"}:
        return "EUR"
    if s in {"£", "GBP"}:
        return "GBP"
    if s in {"HK$", "HKD"}:
        return "HKD"
    if s in {"C$", "CA$", "CAD"}:
        return "CAD"
    if s in {"A$", "AU$", "AUD"}:
        return "AUD"
    if s in {"SG$", "SGD"}:
        return "SGD"
    if s in {"NZ$", "NZD"}:
        return "NZD"
    if s == "¥":
        return "JPY_OR_CNY"
    if s in {"JPY", "CHF"}:
        return s
    return ""


def _rounding_tolerance(raw_match: str, scale: float, expected: float) -> float:
    exp_abs = abs(expected)
    if exp_abs <= 0:
        return 0.005
    dm = _DIGITS_RE.search(raw_match)
    decimals = len(dm.group(2)) if (dm and dm.group(2)) else 0
    half_ulp = 0.5 * (10.0 ** (-decimals)) * scale
    half_ulp_rel = half_ulp / exp_abs
    return min(0.02, max(half_ulp_rel * 1.15, 0.005))


def _ccy_compatible(tok_ccy: str, ctx_ccy: str, expected_ccy: str) -> bool:
    exp = "CNY" if expected_ccy == "RMB" else expected_ccy
    if not exp:
        return True
    eff = tok_ccy or ctx_ccy
    if not eff:
        return True
    if eff == "JPY_OR_CNY":
        return exp in {"CNY", "JPY"}
    return eff == exp


_dump = lambda o: (r if isinstance(r := fn(mode="python"), dict) else {}) if callable(fn := getattr(o, "model_dump", None)) else (dict(o) if isinstance(o, Mapping) else {})
_qym = lambda yr, q, mo: (lambda y, m: (y, m + 1))(*divmod(yr * 12 + (mo - 1) - (4 - q) * 3, 12))
_rdiff = lambda c, e, ua: (lambda a, b: (0.0 if a == 0.0 else 1.0) if b == 0.0 else abs(a - b) / abs(b))(abs(c) if ua else c, abs(e) if ua else e)


def _iso(raw: Any):
    if raw is None or not (m := _ISO_RE.match(str(raw).strip())):
        return None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{y:04d}-{mo:02d}-{d:02d}", date(y, mo, d)
    except ValueError:
        return None


def _latest_row(anat: Row, field: str, keys: str):
    rows = [dict(r) for r in raw if isinstance(r, Mapping)] if isinstance(raw := anat.get(field), list) else []
    if dated := [(p, r) for r in rows if (p := next((v for k in keys.split() if (v := _iso(r.get(k)))), None))]:
        p, r = max(dated, key=lambda x: (x[0][0], bool(x[1].get("period_label") or x[1].get("label"))))
        return r, p
    return (rows[0], None) if rows else ({}, None)


def _latest_periods(anat: Row):
    ann, fyp = _latest_row(anat, "annual_summary", "fy_end period_end end_date")
    if not fyp and ann and (ym := next((m for k in ("fy_label", "fiscal_year", "year", "fy") if ann.get(k) and (m := re.search(r"(20\d\d)", str(ann[k])))), None)):
        fyp = _iso(f"{ym.group(1)}-12-31")
    qr, qp = _latest_row(anat, "quarterly_summary", "period_end end_date date")
    return ann, fyp, ((qr, qp[0], qp[1], str(qr.get("period_label") or qr.get("label") or "").strip()) if qp else None)


def _has_quarter(body, dt: date, lbl: str, fmo: int, *, newer: bool = False, iso_s: str = "") -> bool:
    tym, max_y, dmo = (dt.year, dt.month), dt.year + 1, 12
    if fmo != 12 and lbl and (ml := _Q_RE.search(lbl)) and ml.group(4) and _qym(int(ml.group(4)), int(ml.group(1) or ml.group(2)), fmo) == tym:
        dmo = fmo
    yr = lambda a, b: int(a) if a else (2000 + int(b) if b and 20 <= int(b) <= 45 else 0)
    fut = lambda ln, p: bool(_FUT_RE.search(ln[max(0, p - 48) : p]))
    ok = lambda ym, ln, p: ym[0] <= max_y and not fut(ln, p) and ((ym > tym) if newer else (ym >= tym))
    exact = []
    if not newer and iso_s:
        mo = rf"(?:{dt.strftime('%B')}|sept\.?|{dt.strftime('%b')}\.?)" if dt.month == 9 else rf"(?:{dt.strftime('%B')}|{dt.strftime('%b')}\.?)"
        exact = [_re(rf"\b(?:{re.escape(iso_s)}|{re.escape(iso_s.replace('-', '/'))})\b"), _ci(rf"\b(?:{mo}\s+0?{dt.day},?\s+{dt.year}|0?{dt.day}\s+{mo}\s+{dt.year})\b")]
        if lbl and not _Q_RE.search(lbl) and (ts := [re.escape(t) for t in re.split(r"[\s/_-]+", lbl) if t]):
            exact.append(_ci(r"\b" + r"[\s/_-]+".join(ts) + r"\b(?![a-z0-9.%])"))
    for _, ln in body:
        if (
            any(not fut(ln, m.start()) for p in exact for m in p.finditer(ln))
            or any((y := yr(m.group(4), m.group(5))) and ok(_qym(y, int(m.group(1) or m.group(2)), fmo if m.group(3) else dmo), ln, m.start()) for m in _Q_RE.finditer(ln))
            or any(ok((int(m.group(1)), int(m.group(2)[:2])), ln, m.start()) for m in _ISO_QEND_RE.finditer(ln))
            or any((mm := re.search(r"mar|jun|sep|dec", m.group(0), re.I)) and ok((int(m.group(0)[-4:]), _QEND_MO[mm.group(0).lower()]), ln, m.start()) for m in _PROSE_QEND_RE.finditer(ln))
            or any(not ((t := m.group(1).lower()) in ("6m", "9m") and _CCY_PRE_RE.search(ln[max(0, m.start() - 12) : m.start()])) and (y := yr(m.group(3), m.group(4))) and ok(_qym(y, 2 if t in ("h1", "1h", "6m") else (3 if t == "9m" else 4), fmo if m.group(2) else dmo), ln, m.start()) for m in _H_RE.finditer(ln))
        ):
            return True
    return False


def _extract_nums(ln: int, cl: str, raw: str, sc: float | None, in_t: bool = False):
    out = []
    for m in _NUM_RE.finditer(cl):
        st, en, rn = *m.span(), m.group("num")
        if _NF_PRE_RE.search(cl[max(0, st - 16) : st]) or _NF_POST_RE.search(cl[en : en + 18]) or (base := safe_float(rn.replace(",", ""))) is None:
            continue
        suf, ccy = (m.group("suf") or "").lower().rstrip("s"), (m.group("ccy") or "").strip()
        if not ccy and not suf and 1900 <= base <= 2100 and "." not in rn and "," not in rn:
            continue
        if (mult := _SCALE_MAP[suf] if suf else (sc if in_t and sc is not None else ((sc if sc is not None and base < 1e6 else 1.0) if ccy else (1.0 if "," in rn and base >= 1_000_000 else None)))) is not None:
            v = base * mult
            out.append((-abs(v) if (m.group("s1") or m.group("s2") or (m.group("po") and m.group("pc"))) else v, m.group(0).strip(), ln, raw.strip()[:180], _norm_ccy_tok(ccy), float(mult)))
    return out


def _check_structure(doc: _Doc):
    btxt, ts = "\n".join(t for _, t in doc.body), [t for _, t, _ in doc.headings]
    p9, p10 = (doc.pillars[9][3] if 9 in doc.pillars else ""), (doc.pillars[10][3] if 10 in doc.pillars else "")
    reqs = (
        ("ANATOMY_CARD", "Executive Anatomy Card", any(_ANAT_RE.search(t) for t in ts)),
        ("CEO_DASHBOARD", "Sector CEO Operating Dashboard", any(_DASH_RE.search(t) for t in ts) or bool(_DASH_RE.search(btxt))),
        ("STAGGER_CHART", "Pillar 9", any(_STAG_RE.search(t) for t in ts) or bool(_STAG_RE.search(p9))),
        ("BLINDSPOT_REGISTER", "Pillar 10", any(_BS_HDR_RE.search(t) for t in ts) or bool(_BS_HDR_RE.search(p10))),
    )
    return [
        *(_issue("ERROR", f"STRUCTURE_MISSING_PILLAR_{n}", f"Pillar {n}", f"Missing Pillar {n}.") for n in range(1, 11) if n not in doc.pillars),
        *(_issue("ERROR", f"STRUCTURE_MISSING_{c}", s, f"Missing {s}.") for c, s, ok in reqs if not ok),
    ], sorted(doc.pillars)


def _check_zone_d(doc: _Doc):
    fs, bad_h, dirty, seen = [], set(), set(), set()

    def _add(ln, cid, sec, msg, ev):
        if (ln, cid) not in seen:
            seen.add((ln, cid))
            fs.append(_issue("ERROR", cid, sec, msg, ln, ev))

    def _scan(txt, ln, sec, ev, hdr=False, body=True, suf=""):
        hit = False
        if hdr and (lbl := next((l for l, p in FORBIDDEN_HEADING_RULES if p.search(txt)), None)):
            hit = True
            _add(ln, "ZONE_D_FORBIDDEN_HEADING", sec, f"Forbidden{suf} ('{lbl}'): {txt}", ev)
        if body:
            for cid, desc, pat in ZONE_D_BODY_RULES:
                if (m := pat.search(txt)) and not (cid == "ZONE_D_VALUATION_JUDGMENT" and "fair value" in m.group(0).lower() and _ASC820_RE.search(txt)):
                    hit = True
                    _add(ln, cid, sec, f"{desc}{suf}: '{m.group(0)}'.", ev)
        return hit

    for _, t, ln in doc.headings:
        if not (_SCOPE_DISC_RE.search(t) and _DISC_HDR_RE.search(t)) and _scan(t, ln, doc.sec(ln), t[:180], True, False, " heading"):
            bad_h.add(ln)
    for ln, line in doc.body:
        if (s := line.strip()) and ln not in bad_h and not _SCOPE_DISC_RE.search(s):
            _scan(s, ln, doc.sec(ln), s[:180])
    for alt, _, ln, ex in doc.images:
        if (c := alt.strip()) and not _SCOPE_DISC_RE.search(c) and _scan(c, ln, doc.sec(ln, "Charts"), ex, True, True, " in caption"):
            dirty.add(ln)
    return fs, dirty


def _check_issuer_identity(doc: _Doc) -> list[AuditFinding]:
    ident = _dump(doc.anatomy.get("identity"))
    tk = str(ident.get("ticker") or "").strip()
    nm = str(ident.get("company_name") or "").strip()
    if not tk and not nm:
        return []
    body_txt = "\n".join(line for ln, line in doc.body if not doc.in_sources(ln))
    cands: list[str] = []
    if tk:
        cands.append(tk)
    if nm:
        cands.append(nm)
        stem = nm
        for _ in range(3):
            nxt = _CORP_SUFFIX_RE.sub("", stem).strip(" ,.")
            if nxt == stem or not nxt:
                break
            stem = nxt
        if stem and len(stem) >= 3:
            cands.append(stem)
    if any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", body_txt, re.I) for c in dict.fromkeys(cands)):
        return []
    return [_issue("ERROR", "ISSUER_IDENTITY_MISMATCH", "Report", f"Report never names dossier issuer '{nm or tk}' ({tk or 'n/a'}).")]


def _check_numeric_tieouts(doc: _Doc, periods):
    if not doc.anatomy:
        return [], [], 0, 0, None, None
    ann, fyp, lq = periods
    fyr = str(fyp[1].year) if fyp else None
    fyr_re, yr_re = (_ci(rf"\b(?:fy\s*)?{fyr}\b"), _ci(r"\b(?:fy\s*)?(20\d\d)\b")) if fyr else (None, None)
    q_re = _ci(rf"(?:{re.escape(lq[3])}|{re.escape(lq[1])})" if lq[3] else re.escape(lq[1])) if lq else None
    exp_ccy = str(_dump(doc.anatomy.get("identity")).get("financial_currency") or "").strip().upper()
    clines = [(ln, line, _CIT_RE.sub(" ", line)) for ln, line in doc.body if not doc.in_sources(ln)]

    line_cited = {ln for ln, line, _ in clines if _CIT_RE.search(_INLINE_CODE_STRIP_RE.sub(" ", line))}
    table_groups: list[list[int]] = []
    cur_tbl: list[int] = []
    prev_ln = -10
    for ln, line, _ in clines:
        s = line.strip()
        if s.startswith("|") and "|" in s[1:] and (not cur_tbl or ln == prev_ln + 1):
            cur_tbl.append(ln)
        else:
            if cur_tbl:
                table_groups.append(cur_tbl)
                cur_tbl = []
            if s.startswith("|") and "|" in s[1:]:
                cur_tbl = [ln]
        prev_ln = ln
    if cur_tbl:
        table_groups.append(cur_tbl)
    cited_lines = set(line_cited)
    for grp in table_groups:
        start_ln = grp[0]
        nearby_cited = any(x in line_cited for x in grp) or any(
            (start_ln - 3) <= x < start_ln for x in line_cited
        )
        if nearby_cited:
            cited_lines.update(grp)

    tlbl, lccy, tbl_other_fy, tbl_rows, cmaps = {}, {}, set(), set(), [{}, {}, {}]
    psc, tsc, pccy, tccy, in_t, other_fy_tbl, cidx = None, None, "", "", False, False, (None, None, None)
    for ln, line, cl in clines:
        s = line.strip()
        is_t = s.startswith("|") and "|" in s[1:]
        hint = next((m for p, m in _SCALE_HINTS if p.search(s)), None)
        chint = ""
        if hint is not None and (cm_ccy := _CCY_HINT_RE.search(s)):
            chint = _norm_ccy_tok(cm_ccy.group("iso") or cm_ccy.group("sym") or "")
        if is_t:
            cs = [c.strip() for c in s.strip("|").split("|")]
            tsc = hint if hint is not None else (tsc if in_t else psc)
            tccy = chint if chint else (tccy if in_t else pccy)
            if not in_t:
                in_t = True
                fyc = next((i for i, c in enumerate(cs) if fyr_re and fyr_re.search(c) and not _INTERIM_RE.search(c)), None)
                hdr_years = set(yr_re.findall(s)) if yr_re else set()
                other_fy_tbl = bool(fyr and hdr_years and fyr not in hdr_years and fyc is None)
                cidx = (fyc, next((i for i, c in enumerate(cs) if q_re and q_re.search(c)), None), next((i for i, c in enumerate(cs) if _LTM_RE.search(c)), None))
            elif cs and not _re(r"^[\|\s:\-]+$").match(s):
                tlbl[ln], lccy[ln] = cs[0], tccy
                tbl_rows.add(ln)
                if other_fy_tbl:
                    tbl_other_fy.add(ln)
                for idx, cm in zip(cidx, cmaps):
                    if idx is not None and idx < len(cs) and (ns := _extract_nums(ln, _CIT_RE.sub(" ", cs[idx]), s, tsc, True)):
                        cm[ln] = ns
        else:
            in_t, other_fy_tbl, tsc, tccy, cidx = False, False, None, "", (None, None, None)
            psc = hint if hint is not None else (None if not s else psc)
            pccy = chint if chint else ("" if not s else pccy)
            lccy[ln] = pccy

    fs: list[AuditFinding] = _check_issuer_identity(doc)
    ties: list[Row] = []
    rec = lambda k, l, e, st, n=None, d=None, tol=None, cit=False: ties.append(
        dict(
            zip(
                _TIE_KEYS,
                (
                    k, l, e, st,
                    n[0] if n else None,
                    n[1] if n else None,
                    round(d * 100, 2) if d is not None else None,
                    round(tol * 100, 2) if tol is not None else None,
                    n[2] if n else None,
                    cit if n else False,
                    n[3] if n else "",
                ),
            )
        )
    )

    def _match(k, lbl, exp, ua, cm, lre, dre=None, cre=None, sup=False):
        bok, cands = None, []
        for ln, raw_line, cl in clines:
            in_col = ln in cm
            ctx_ccy = lccy.get(ln, "")
            has_cit = ln in cited_lines
            if in_col:
                ltxt = tlbl.get(ln, cl)
                if not lre.search(ltxt) or (dre and dre.search(ltxt)):
                    continue
                nums = [n for n in cm[ln] if _ccy_compatible(n[4], ctx_ccy, exp_ccy)]
                if not nums:
                    continue
                b, d = min(((n, _rdiff(n[0], exp, ua)) for n in nums), key=lambda x: x[1])
                tol = _rounding_tolerance(b[1], b[5], exp)
                if d <= tol:
                    cand_rank = (not has_cit, d)
                    if bok is None or cand_rank < bok[2]:
                        bok = (b, d, cand_rank, has_cit, tol)
                else:
                    cands.append((b, d, True, has_cit, tol))
                continue

            if ln in tbl_other_fy or not lre.search(cl):
                continue
            clauses = [seg.strip() for seg in re.split(r"\s*;\s*|\.\s+", cl) if seg.strip()] or [cl]
            for seg in clauses:
                if not lre.search(seg):
                    continue
                if cre and not cre.search(seg):
                    continue
                if dre and dre.search(seg):
                    continue
                hl = bool(fyr_re and fyr_re.search(seg))
                if dre and yr_re and fyr and not hl:
                    ys = set(yr_re.findall(seg))
                    if (ys and fyr not in ys) or ln in tbl_rows or not _LATEST_CTX_RE.search(seg):
                        continue
                seg_nums = _extract_nums(ln, seg, raw_line, None, False)
                nums = [n for n in seg_nums if _ccy_compatible(n[4], ctx_ccy, exp_ccy)]
                if not nums:
                    continue
                b, d = min(((n, _rdiff(n[0], exp, ua)) for n in nums), key=lambda x: x[1])
                tol = _rounding_tolerance(b[1], b[5], exp)
                if d <= tol:
                    cand_rank = (not has_cit, d)
                    if bok is None or cand_rank < bok[2]:
                        bok = (b, d, cand_rank, has_cit, tol)
                else:
                    cands.append((b, d, bool(cre) or hl or bool(_LATEST_CTX_RE.search(seg)), has_cit, tol))
        if bok is not None:
            b, d, _, has_cit, tol = bok
            rec(k, lbl, exp, "verified", b, d, tol, has_cit)
            if not has_cit:
                fs.append(_issue("WARN", f"NUMERIC_TIEOUT_UNCITED_{k.upper()}", doc.sec(b[2]), f"{lbl} matched dossier value ('{b[1]}') without an inline or table citation.", b[2], b[3]))
            return True
        if sup:
            rec(k, lbl, exp, "superseded_by_newer_quarter")
            return False
        if not cands:
            rec(k, lbl, exp, "not_found")
            fs.append(_issue("WARN", f"NUMERIC_TIEOUT_NOT_FOUND_{k.upper()}", "Numeric Tie-Outs", f"{lbl} ({exp:,.0f} {exp_ccy or ''}) not found with matching metric, period, and currency.".replace(" )", ")")))
            return False
        ch, d, _, has_cit, tol = min([c for c in cands if c[2]] or cands, key=lambda x: x[1])
        rec(k, lbl, exp, "mismatch_error", ch, d, tol, has_cit)
        fs.append(_issue("ERROR", f"NUMERIC_MISMATCH_{k.upper()}", doc.sec(ch[2]), f"{lbl} mismatch {d * 100:.2f}% (tol {tol * 100:.2f}%, '{ch[1]}'={ch[0]:,.0f} vs {exp:,.0f}).", ch[2], ch[3]))
        return False

    av = ac = 0
    for k, lbl, fks, lre, ua, dre in METRIC_SPECS:
        if exp := next((v for fk in fks if (v := safe_float(ann.get(fk)))), None):
            ac += 1
            av += int(_match(k, f"FY {lbl}", exp, ua, cmaps[0], lre, dre))
    fdt, fmo = (fyp[1], fyp[1].month) if fyp else (None, 12)
    lqv = _match("latest_quarter_revenue", f"Q Revenue ({lq[3] or lq[1]})", qv, False, cmaps[1], _REV_RE, cre=q_re or _ci(re.escape(lq[1])), sup=_has_quarter(doc.body, lq[2], lq[3], fmo, newer=True)) if (lq and fdt and lq[2] > fdt and (qv := safe_float(lq[0].get("revenue")))) else None
    ltv = _match("ltm_revenue", f"LTM Revenue ({le[0]})", lv, False, cmaps[2], _REV_RE, cre=_LTM_RE, sup=_has_quarter(doc.body, le[1], "", fmo, newer=True)) if (isinstance(ltm := doc.anatomy.get("ltm_summary"), Mapping) and (lv := safe_float(ltm.get("revenue"))) and (le := _iso(ltm.get("as_of")) or ((lq[1], lq[2]) if lq else None)) and (fdt is None or le[1] > fdt)) else None
    return fs, ties, av, ac, lqv, ltv


def _expand_num_cit_tokens(raw: str) -> list[int]:
    out: list[int] = []
    for tok in (t.strip() for t in raw.split(",") if t.strip()):
        if "-" in tok:
            parts = [p.strip() for p in tok.split("-", 1)]
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                a, b = int(parts[0]), int(parts[1])
                if 0 < a <= b and (b - a) <= 50:
                    out.extend(range(a, b + 1))
                else:
                    out.extend([a, b])
                continue
        if tok.isdigit():
            out.append(int(tok))
    return out


def _check_sources_and_citations(doc: _Doc) -> tuple[list[AuditFinding], dict[str, Any]]:
    fs: list[AuditFinding] = []
    defined: set[int] = set()
    if doc.sources_span is not None:
        s_start, s_end = doc.sources_span
        for ln, line in doc.body:
            if not (s_start < ln <= s_end):
                continue
            st = line.strip()
            if not st or _re(r"^[\|\s:\-]+$").match(st):
                continue
            if tm := _SOURCE_TABLE_DEF_RE.match(st):
                defined.add(int(tm.group(1)))
            elif lm := _SOURCE_LINE_DEF_RE.match(st):
                defined.add(int(lm.group(1) or lm.group(2)))

    referenced_first_line: dict[int, tuple[int, str]] = {}
    verbose_leftovers: list[tuple[int, str, str]] = []
    for ln, line in doc.body:
        if doc.in_sources(ln) or _HDR_RE.match(line) or _IMG_RE.match(line.strip()):
            continue
        cleaned = _INLINE_CODE_STRIP_RE.sub(" ", line)
        for m in _NUM_CIT_RE.finditer(cleaned):
            for cid in _expand_num_cit_tokens(m.group(1)):
                if cid not in referenced_first_line:
                    referenced_first_line[cid] = (ln, line.strip()[:180])
        for m in _VERBOSE_CIT_RE.finditer(cleaned):
            if len(m.group(0)) > 45:
                verbose_leftovers.append((ln, m.group(0), line.strip()[:180]))

    dangling: list[int] = []
    if referenced_first_line:
        if doc.sources_span is None:
            first_ln, first_ev = min(referenced_first_line.values(), key=lambda x: x[0])
            fs.append(_issue(
                "ERROR",
                "SOURCES_SECTION_MISSING",
                "Sources",
                f"Report uses {len(referenced_first_line)} numbered inline citation(s) without a trailing '## Sources' section.",
                first_ln,
                first_ev,
            ))
        else:
            if not defined:
                fs.append(_issue(
                    "ERROR",
                    "SOURCES_SECTION_EMPTY",
                    "Sources",
                    "'## Sources' section contains no numbered source entries ([1], [2], ...).",
                    doc.sources_span[0],
                ))
            for cid in sorted(referenced_first_line):
                if cid not in defined:
                    dangling.append(cid)
                    ln, ev = referenced_first_line[cid]
                    fs.append(_issue(
                        "ERROR",
                        "CITATION_DANGLING_NUMBER",
                        doc.sec(ln),
                        f"Inline citation [{cid}] has no matching entry in '## Sources'.",
                        ln,
                        ev,
                    ))
            if len(referenced_first_line) >= 3 and verbose_leftovers:
                for ln, raw_cit, ev in verbose_leftovers[:3]:
                    fs.append(_issue(
                        "WARN",
                        "CITATION_VERBOSE_LEFTOVER",
                        doc.sec(ln),
                        f"Long legacy verbose citation {raw_cit[:60]} remains in a numbered-citation report; convert to [N].",
                        ln,
                        ev,
                    ))
    elif doc.sources_span is not None and not defined:
        fs.append(_issue(
            "WARN",
            "SOURCES_SECTION_EMPTY",
            "Sources",
            "'## Sources' section contains no numbered source entries ([1], [2], ...).",
            doc.sources_span[0],
        ))

    return fs, {
        "numbered_citations_used": len(referenced_first_line),
        "sources_defined_count": len(defined),
        "defined_source_ids": sorted(defined),
        "dangling_citation_ids": dangling,
    }


def _check_causal_inference(doc: _Doc) -> tuple[list[AuditFinding], int]:
    fs: list[AuditFinding] = []
    for ln, line in doc.body:
        if doc.in_sources(ln) or _HDR_RE.match(line):
            continue
        s = line.strip()
        if not s or _SCOPE_DISC_RE.search(s):
            continue
        cleaned = _INLINE_CODE_STRIP_RE.sub(" ", s)
        if m := _UNATTRIBUTED_CAUSAL_SPEC_RE.search(cleaned):
            if not _ATTRIB_SPEAKER_RE.search(cleaned):
                fs.append(_issue("WARN", "CAUSAL_INFERENCE_UNATTRIBUTED", doc.sec(ln), f"Unsupported historical causal inference '{m.group(0)}'; attribute to a filing speaker or state alternative explanations.", ln, s[:180]))
                continue
        if (pm := _PRIMARY_DRIVER_RE.search(cleaned)) and not _ATTRIB_SPEAKER_RE.search(cleaned) and not _QUANT_RE.search(_CIT_RE.sub(" ", cleaned)):
            fs.append(_issue("WARN", "CAUSAL_INFERENCE_UNATTRIBUTED", doc.sec(ln), f"Unquantified primary-driver claim '{pm.group(0)}'; supply quantitative decomposition or filing attribution.", ln, s[:180]))
    return fs, len(fs)


def _check_evidence_map(
    evidence_map: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None,
    defined_source_ids: Sequence[int],
) -> tuple[list[AuditFinding], dict[str, Any]]:
    if evidence_map is None:
        return [], {
            "evidence_map_provided": False,
            "evidence_map_claims_total": 0,
            "by_class": {},
            "semantic_source_verification": "not_performed_manual_review_required",
        }
    raw_claims = evidence_map.get("claims") if isinstance(evidence_map, Mapping) else evidence_map
    if not isinstance(raw_claims, Sequence) or isinstance(raw_claims, (str, bytes)):
        return [_issue("ERROR", "EVIDENCE_MAP_INVALID", "Evidence Map", "Evidence map must be a list of claim objects or contain a 'claims' list.")], {
            "evidence_map_provided": True,
            "evidence_map_claims_total": 0,
            "by_class": {},
            "semantic_source_verification": "evidence_map_invalid",
        }
    fs: list[AuditFinding] = []
    by_class: dict[str, int] = {}
    defined_set = set(defined_source_ids)
    for idx, entry in enumerate(raw_claims, 1):
        if not isinstance(entry, Mapping):
            fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim #{idx} must be a JSON object."))
            continue
        cid = str(entry.get("claim_id") or f"#{idx}").strip()
        eclass = str(entry.get("evidence_class") or "").strip()
        if eclass not in _VALID_EVIDENCE_CLASSES:
            fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim {cid} has invalid evidence_class '{eclass}'."))
        else:
            by_class[eclass] = by_class.get(eclass, 0) + 1
        for req in ("claim_text", "document_location", "supporting_passage"):
            if not str(entry.get(req) or "").strip():
                fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim {cid} is missing required field '{req}'."))
        sref = entry.get("source_ref")
        if sref is None or str(sref).strip() == "":
            fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim {cid} is missing required field 'source_ref'."))
        elif defined_set and str(sref).strip().isdigit() and int(str(sref).strip()) not in defined_set:
            fs.append(_issue("ERROR", "EVIDENCE_MAP_DANGLING_SOURCE", "Evidence Map", f"Claim {cid} references source_ref [{sref}] absent from '## Sources'."))
        if eclass == "historical_causal_inference" and not str(entry.get("alternative_explanations") or "").strip():
            fs.append(_issue("ERROR", "EVIDENCE_MAP_CAUSAL_ALTERNATIVES_MISSING", "Evidence Map", f"Causal-inference claim {cid} must record 'alternative_explanations'."))
    return fs, {
        "evidence_map_provided": True,
        "evidence_map_claims_total": len(raw_claims),
        "by_class": by_class,
        "semantic_source_verification": "claim_map_validated_passages_recorded" if not fs else "claim_map_has_errors",
    }


def _count_assumption_items(anatomy: Row) -> int:
    count = 0
    rt = anatomy.get("roic_tree")
    if isinstance(rt, Mapping):
        assump = rt.get("assumptions")
        if isinstance(assump, Mapping):
            if assump.get("operating_cash_rule"):
                count += 1
            if assump.get("fallback_21pct_years"):
                count += len(assump["fallback_21pct_years"])
            if assump.get("clamped_tax_years"):
                count += len(assump["clamped_tax_years"])
            if assump.get("missing_lt_investments_years"):
                count += len(assump["missing_lt_investments_years"])
        if rt.get("latest_roic_intangible_adj") is not None:
            count += 1
    fr = anatomy.get("financial_ratios")
    if isinstance(fr, Mapping) and isinstance(pb := fr.get("peer_benchmarks"), Mapping):
        for m in pb.get("metrics") or []:
            if isinstance(m, Mapping) and m.get("target_is_fy_fallback"):
                count += 1
    return count


def _check_ais_attribution(doc: _Doc, periods):
    non_src_body = [(ln, t) for ln, t in doc.body if not doc.in_sources(ln)]
    fs, tot, mp = [], sum(len(_CIT_RE.findall(_INLINE_CODE_STRIP_RE.sub(" ", t))) for _, t in non_src_body), 0
    if tot < 10:
        fs.append(_issue("ERROR", "CITATION_INSUFFICIENT_TOTAL", "Report", f"Only {tot} citations (min: 10)."))
    for n, (title, st, en, _) in sorted(doc.pillars.items()):
        if not any(_CIT_RE.search(_INLINE_CODE_STRIP_RE.sub(" ", t)) for ln, t in non_src_body if st <= ln <= en):
            mp += 1
            fs.append(_issue("WARN", f"CITATION_MISSING_PILLAR_{n}", f"Pillar {n}", f"Pillar {n} has 0 citations.", st, title[:180]))
    buf, sln, prev, qc, qu = [], None, -10, 0, 0
    for ln, line in [*non_src_body, (-1, "")]:
        s = line.strip()
        brk = not s or ln != prev + 1 or _HDR_RE.match(line) or _HR_RE.match(line) or s.startswith(("|", ">")) or _IMG_RE.match(s)
        if brk or _LIST_RE.match(s):
            if buf and sln and len(p := " ".join(buf)) >= 35 and not _SCOPE_DISC_RE.search(p) and len(_QUANT_RE.findall(_CIT_RE.sub(" ", p))) >= 2:
                if _CIT_RE.search(_INLINE_CODE_STRIP_RE.sub(" ", p)):
                    qc += 1
                else:
                    qu += 1
                    fs.append(_issue("WARN", "AIS_UNCITED_QUANT_PARAGRAPH", doc.sec(sln), "Paragraph has >=2 quantitative claims without inline citation ([N] or [Source]).", sln, p[:180]))
            buf, sln = ([s], ln) if (not brk and _LIST_RE.match(s)) else ([], None)
        else:
            sln, buf = (ln if sln is None else sln), buf + [s]
        prev = ln
    src_fs, src_meta = _check_sources_and_citations(doc)
    fs.extend(src_fs)
    t_fs, ties, av, ac, lqv, ltv = _check_numeric_tieouts(doc, periods)
    fs.extend(t_fs)
    prov = doc.anatomy.get("provenance")
    missing_ties = sum(1 for t in ties if t.get("status") == "not_found")
    cited_ties = sum(1 for t in ties if t.get("status") == "verified" and t.get("citation_present"))
    return fs, ties, {
        "audit_scope": "format_and_dossier_tieout_only",
        "citation_presence_checked": True,
        "semantic_source_verification": "not_performed_manual_review_required",
        "total_citations": tot, "pillars_with_citations": len(doc.pillars) - mp, "quant_paragraphs_total": qc + qu,
        "quant_paragraphs_cited": qc, "uncited_quant_paragraphs": qu, "annual_facts_verified": av, "annual_facts_checked": ac,
        "tieouts_missing": missing_ties, "tieouts_with_citation": cited_ties,
        "latest_quarter_verified": lqv, "ltm_verified": ltv, "provenance_links_available": len(prov) if isinstance(prov, Mapping) else 0,
        **src_meta,
    }


def _check_charts(doc: _Doc, base_dir: Path | None, dirty: set[int], req: bool):
    fs, emb, cov = [], [], set()
    for alt, ps, ln, ex in doc.images:
        res = (base_dir / raw) if (base_dir is not None and not (raw := Path(ps)).is_absolute()) else Path(ps)
        ok = res.is_file()
        cats = [c for c, _, pat in CHART_CATEGORY_PATTERNS if ok and pat.search(f"{res.name} {alt}")]
        cov.update(cats)
        if not ok:
            fs.append(_issue("ERROR", "CHART_MISSING_FILE", doc.sec(ln, "Charts"), f"Chart '{ps}' missing ({res}).", ln, ex))
        emb.append({"path": ps, "alt_text": alt, "line": ln, "exists": ok, "categories": cats, "zone_d_clean": ln not in dirty})
    if req or doc.images:
        sev, pfx = ("ERROR", "CHART_MISSING_CATEGORY") if req else ("WARN", "CHART_COVERAGE_GAP")
        fs.extend(_issue(sev, f"{pfx}_{c.upper()}", "Charts", f"Missing '{c}' ({l}).") for c, l, _ in CHART_CATEGORY_PATTERNS if c not in cov)
    return fs, emb


def _check_blind_spots(doc: _Doc, cov_ov):
    raw = cov_ov if cov_ov is not None else next((doc.anatomy[k] for k in ("coverage", "source_manifest") if isinstance(doc.anatomy.get(k), list)), [])
    g = lambda e, *ks: str(next((e[k] for k in ks if e.get(k)), "")).strip()
    unc = list({sid: (sid, g(e, "label"), st or g(e, "tier")) for it in raw if (sid := g(e := _dump(it), "source_id", "id")) and ((st := g(e, "state")) in ("skipped_no_key", "unavailable_tier_c", "error") or g(e, "tier") == "C_unavailable")}.values())
    if not unc:
        return [], []
    reg = "\n\n".join(([doc.pillars[10][3]] if 10 in doc.pillars else []) + ["\n".join(doc.lines[st - 1 : next((nl - 1 for nv, _, nl in doc.headings[i + 1 :] if nv <= lvl), len(doc.lines))]) for i, (lvl, t, st) in enumerate(doc.headings) if _BS_HDR_RE.search(t)])
    miss, fs, hits, p10 = [], [], 0, (doc.pillars[10][1] if 10 in doc.pillars else None)
    for sid, lbl, st in unc:
        nid = sid.lower()
        pat = BLINDSPOT_KEYWORD_MAP.get(nid) or _ci(r"\b(?:" + "|".join(dict.fromkeys([re.escape(t) for s in (nid, lbl.lower()) for t in re.split(r"[^a-z0-9]+", s) if len(t) >= 3 and t not in _BS_STOP] + [re.escape(nid.replace("_", " "))])) + r")\b")
        if reg and pat.search(reg):
            hits += 1
        else:
            miss.append(sid)
            fs.append(_issue("WARN", "BLINDSPOT_UNMENTIONED_SOURCE", "Pillar 10", f"Uncovered '{sid}' ({st}) not disclosed.", p10))
    if len(unc) >= 2 and hits == 0:
        fs.insert(0, _issue("ERROR", "BLINDSPOT_ZERO_DISCLOSURES", "Pillar 10", f"Discloses 0/{len(unc)} uncovered sources.", p10))
    return fs, miss


def _check_balance_sheet_depth(doc: _Doc):
    fs: list[AuditFinding] = []
    aa = doc.anatomy.get("asset_anatomy")
    if isinstance(aa, Mapping) and any(aa.get(k) for k in ("total_assets", "gross_ppe", "net_ppe", "current_assets_breakdown", "non_current_breakdown", "ppe_breakdown", "facilities")) and 1 in doc.pillars and not _ASSET_KW_RE.search(doc.pillars[1][3]):
        fs.append(_issue("WARN", "ASSET_ANATOMY_MISSING", "Pillar 1", "Anatomy includes asset_anatomy, but Pillar 1 omits PP&E, current assets, or physical facility disclosures.", doc.pillars[1][1]))
    fr = doc.anatomy.get("financial_ratios")
    if isinstance(fr, Mapping) and bool(fr.get("latest")) and 8 in doc.pillars and not _RATIO_KW_RE.search(doc.pillars[8][3]):
        fs.append(_issue("WARN", "RATIO_ANALYSIS_MISSING", "Pillar 8", "Anatomy includes financial_ratios.latest, but Pillar 8 omits DuPont, liquidity, solvency, or coverage ratio analysis.", doc.pillars[8][1]))
    return fs


def _check_accounting_invariants(doc: _Doc, periods) -> list[AuditFinding]:
    """DQC-style accounting-invariant checks: EBIT basis reconciliation and interim-first pillar alignment."""
    fs: list[AuditFinding] = []
    _, fyp, _ = periods
    fy_dt = fyp[1] if fyp else None

    # 1. If compiler detected EBIT basis divergence (>15% 4Q sum vs FY EBIT), require explicit reconciliation in Pillar 3 or Pillar 8.
    drifts = doc.anatomy.get("drift_events") or []
    eb_drifts = [d for d in drifts if isinstance(d, Mapping) and d.get("drift_type") == "ebit_basis_divergence"]
    if eb_drifts:
        p3_p8 = "\n".join(doc.pillars[n][3] for n in (3, 8) if n in doc.pillars)
        if not re.search(r"\b(?:fvtpl|fair[\s-]value|ex[\s-]fv|basis|non[\s-]operating|operating profit as reported|reconcil)\b", p3_p8, re.I):
            ln = doc.pillars[3][1] if 3 in doc.pillars else (doc.pillars[8][1] if 8 in doc.pillars else None)
            fs.append(_issue("WARN", "EBIT_BASIS_UNRECONCILED", "Pillar 3 / Pillar 8", f"Anatomy flagged {len(eb_drifts)} EBIT basis divergence event(s), but Pillars 3 and 8 omit explicit EBIT-basis reconciliation.", ln))

    # 2. If asset_anatomy carries an interim BS newer than latest FY, Pillar 1 should cite that interim date or half/quarter.
    aa = doc.anatomy.get("asset_anatomy")
    if isinstance(aa, Mapping) and (as_of := str(aa.get("as_of") or "").strip()) and fy_dt is not None and 1 in doc.pillars:
        try:
            aa_dt = date.fromisoformat(as_of[:10])
        except ValueError:
            aa_dt = None
        if aa_dt is not None and (aa_dt - fy_dt).days > 15:
            q_num = (aa_dt.month - 1) // 3 + 1
            h_lbl = "H1" if aa_dt.month <= 6 else "H2"
            p1 = doc.pillars[1][3]
            if not (as_of[:10] in p1 or re.search(rf"\b(?:Q{q_num}|{h_lbl})\s*20?{str(aa_dt.year)[-2:]}\b", p1, re.I)):
                fs.append(_issue("WARN", "INTERIM_FIRST_ASSET_GAP", "Pillar 1", f"Asset anatomy uses interim BS ({as_of}), but Pillar 1 does not cite {as_of} or {h_lbl}/Q{q_num} {aa_dt.year}.", doc.pillars[1][1]))

    # 3. If financial_ratios carries an interim/LTM row as latest, Pillar 8 should reference LTM/TTM or interim ratio period.
    fr = doc.anatomy.get("financial_ratios")
    if isinstance(fr, Mapping) and fr.get("latest_is_interim") and 8 in doc.pillars:
        lat = fr.get("latest") if isinstance(fr.get("latest"), Mapping) else {}
        bs_dt = str(lat.get("bs_as_of") or "").strip()
        p8 = doc.pillars[8][3]
        if not (re.search(r"\b(?:ltm|ttm)\b", p8, re.I) or (bs_dt and bs_dt[:10] in p8)):
            fs.append(_issue("WARN", "INTERIM_FIRST_RATIO_GAP", "Pillar 8", f"Financial ratios include interim/LTM period ({lat.get('fy_label') or 'LTM'}), but Pillar 8 omits LTM/interim ratio analysis.", doc.pillars[8][1]))

    # 4. If financial_ratios carries peer_benchmarks, Pillar 8 must benchmark ratios against peer medians/named peers and address weaker metrics.
    if isinstance(fr, Mapping) and isinstance(pb := fr.get("peer_benchmarks"), Mapping) and pb.get("metrics") and 8 in doc.pillars:
        p8 = doc.pillars[8][3]
        pnames = [str(n).strip() for n in (pb.get("peer_names") or []) if str(n).strip()]
        named_hits = 0
        for raw_n in pnames:
            stem = raw_n
            for _ in range(3):
                nxt = _CORP_SUFFIX_RE.sub("", stem).strip(" ,.")
                if nxt == stem or not nxt:
                    break
                stem = nxt
            cands = {raw_n, stem} if stem else {raw_n}
            if any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", p8, re.I) for c in cands if c):
                named_hits += 1
        if not (_PEER_BENCH_KW_RE.search(p8) or named_hits >= min(2, len(pnames))):
            fs.append(_issue("WARN", "PEER_RATIO_BENCHMARK_MISSING", "Pillar 8", "Anatomy includes peer_benchmarks, but Pillar 8 omits peer-median or named-peer ratio benchmarking.", doc.pillars[8][1]))
        weak_ms = [
            str(m.get("metric") or "")
            for m in (pb.get("metrics") or [])
            if isinstance(m, Mapping) and m.get("comparison_signal") == "weaker_than_median" and str(m.get("metric") or "") in _WEAK_METRIC_PATS
        ]
        if weak_ms:
            missing_weak = [mk for mk in weak_ms if not _WEAK_METRIC_PATS[mk].search(p8)]
            if len(missing_weak) > max(1, len(weak_ms) // 2):
                fs.append(_issue("WARN", "PEER_WEAKSPOT_UNADDRESSED", "Pillar 8", f"Pillar 8 omits discussion of {len(missing_weak)}/{len(weak_ms)} peer-relative weaker metrics: {', '.join(missing_weak[:5])}.", doc.pillars[8][1]))

    # 5. If financial_ratios carries trend_diagnostics, Pillar 3 must evaluate trends causally and Pillar 8 must include numeric Zone-C watchpoints.
    if isinstance(fr, Mapping) and isinstance(td := fr.get("trend_diagnostics"), Mapping) and (td.get("operating_trends") or td.get("ratio_trends")):
        if 3 in doc.pillars and not _TREND_EVAL_KW_RE.search(doc.pillars[3][3]):
            fs.append(_issue("WARN", "TREND_DIAGNOSIS_MISSING", "Pillar 3", "Anatomy includes trend_diagnostics, but Pillar 3 omits causal trend evaluation and driver attribution.", doc.pillars[3][1]))
        if 8 in doc.pillars:
            p8 = doc.pillars[8][3]
            if not (_WATCHPOINT_KW_RE.search(p8) and _WATCHPOINT_NUM_RE.search(p8)):
                fs.append(_issue("WARN", "DIAGNOSTIC_WATCHPOINTS_MISSING", "Pillar 8", "Anatomy includes trend_diagnostics, but Pillar 8 omits Zone-C CEO/CFO watchpoints with concrete numeric trigger thresholds.", doc.pillars[8][1]))

    # 6. Soft-forecast wording guard (prefer neutral two-way Zone-C triggers over predictive phrasing).
    for ln, line in doc.body:
        s = line.strip()
        if s and not _SCOPE_DISC_RE.search(s) and (m := _SOFT_FORECAST_RE.search(s)):
            fs.append(_issue("WARN", "SOFT_FORECAST_PHRASING", doc.sec(ln), f"Soft predictive phrasing '{m.group(0)}'; rewrite as a neutral two-way Zone-C monitoring trigger.", ln, s[:180]))
    return fs


def audit_report_markdown(
    markdown_text: str,
    *,
    anatomy: CompanyAnatomy | Mapping[str, Any] | None = None,
    coverage: Sequence[SourceCoverage | Mapping[str, Any]] | None = None,
    evidence_map: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    base_dir: Path | str | None = None,
    require_charts: bool = False,
) -> AuditResult:
    """Run deterministic epistemic, citation-presence, numeric tie-out, causal-inference, chart, and blind-spot gates."""
    lines, body, in_f, fch = markdown_text.splitlines(), [], False, ""
    for ln, line in enumerate(lines, 1):
        if m := _FENCE_RE.match(line):
            c = m.group(1)[0]
            in_f, fch = (True, c) if not in_f else ((False, "") if c == fch else (True, fch))
        elif not in_f:
            body.append((ln, line))
    hdrs = [(len(m.group(1)), m.group(2).strip(), ln) for ln, t in body if (m := _HDR_RE.match(t))]
    found: dict[int, tuple[int, str, int]] = {}
    for lvl, t, ln in hdrs:
        if (m := (_PKW_RE.search(t) if lvl <= 3 else None) or (_PNUM_RE.match(t) if lvl == 2 else None)) and 1 <= (n := int(m.group(1))) <= 10 and n not in found:
            found[n] = (lvl, t, ln)
    sources_span: tuple[int, int] | None = None
    for hi, (lvl, t, ln) in enumerate(hdrs):
        if lvl == 2 and _SOURCES_HDR_RE.match(t.strip()):
            next_h2 = next((nl - 1 for nlvl, _, nl in hdrs[hi + 1 :] if nlvl <= 2), len(lines))
            sources_span = (ln, next_h2)
            break
    op = sorted(found.items(), key=lambda x: x[1][2])
    pillars = {}
    for i, (n, (_, t, st)) in enumerate(op):
        en = op[i + 1][1][2] - 1 if i + 1 < len(op) else len(lines)
        if sources_span is not None and st < sources_span[0] <= en:
            en = sources_span[0] - 1
        pillars[n] = (t, st, en, "\n".join(lines[st - 1 : en]))
    doc = _Doc(
        lines, body, hdrs, pillars,
        [(m.group("alt").strip(), m.group("path").strip(), ln, t.strip()[:180]) for ln, t in body for m in _IMG_RE.finditer(t)],
        _dump(anatomy),
        sources_span=sources_span,
    )
    periods = _latest_periods(doc.anatomy)
    _, fyp, lq = periods
    st_f, checked = _check_structure(doc)
    zd_f, dirty = _check_zone_d(doc)
    ais_f, ties, ais_s = _check_ais_attribution(doc, periods)
    def_src_ids = ais_s.pop("defined_source_ids", [])
    ev_f, ev_meta = _check_evidence_map(evidence_map, def_src_ids)
    cs_f, causal_flags = _check_causal_inference(doc)
    fr_f = [] if (lq is None or fyp is None or lq[1] <= fyp[0] or _has_quarter(doc.body, lq[2], lq[3], fyp[1].month, iso_s=lq[1])) else [_issue("ERROR", "QUARTERLY_FRESHNESS_MISSING", "Quarterly Freshness", f"Omits interim newer than FY ({fyp[0]}); anatomy has {lq[3] or lq[1]} ({lq[1]}).")]
    ch_f, emb = _check_charts(doc, Path(base_dir) if base_dir is not None else None, dirty, require_charts)
    bs_f, miss = _check_blind_spots(doc, coverage)
    bd_f = _check_balance_sheet_depth(doc)
    inv_f = _check_accounting_invariants(doc, periods)
    fs = [*st_f, *zd_f, *ais_f, *ev_f, *cs_f, *fr_f, *ch_f, *bs_f, *bd_f, *inv_f]
    errs = sum(1 for f in fs if f.severity == "ERROR")
    ais_s["semantic_source_verification"] = ev_meta["semantic_source_verification"]
    ais_s["unsupported_causal_flags"] = causal_flags
    verified_ties = sum(1 for t in ties if t.get("status") == "verified")
    unresolved_ties = sum(1 for t in ties if t.get("status") in ("mismatch_error", "not_found"))
    integrity = {
        "dossier_tieouts_verified": verified_ties,
        "dossier_tieouts_checked": len(ties),
        "unresolved_tieout_discrepancies": unresolved_ties,
        "quant_paragraphs_with_citation": ais_s.get("quant_paragraphs_cited", 0),
        "quant_paragraphs_total": ais_s.get("quant_paragraphs_total", 0),
        "assumption_dependent_items": _count_assumption_items(doc.anatomy),
        "unsupported_causal_flags": causal_flags,
        "zone_d_violations": len(zd_f),
        "evidence_map_provided": ev_meta["evidence_map_provided"],
        "evidence_map_claims_total": ev_meta["evidence_map_claims_total"],
        "evidence_map_by_class": ev_meta["by_class"],
        "semantic_source_verification": ev_meta["semantic_source_verification"],
    }
    return AuditResult(
        passed=(errs == 0),
        error_count=errs,
        warn_count=sum(1 for f in fs if f.severity == "WARN"),
        checked_pillars=checked,
        numeric_tieouts=ties,
        ais_summary=ais_s,
        data_integrity_summary=integrity,
        missing_blind_spots=miss,
        embedded_charts=emb,
        findings=fs,
    )
