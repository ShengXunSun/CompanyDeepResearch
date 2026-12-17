"""Deterministic structure, Zone-D, citation-presence, causal-discipline, and dossier tie-out auditor for company-deep-research v2."""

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
    audit_status: Literal["PASS", "REVIEW_NEEDED", "FAIL"] = "PASS"
    error_count: int
    warn_count: int
    checked_pillars: list[int] = []
    numeric_tieouts: list[Row] = []
    ais_summary: Row = {}
    data_integrity_summary: Row = {}
    missing_blind_spots: list[str] = []
    embedded_charts: list[Row] = []
    artifact_hashes: Row = {}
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
        return next(
            (f"Pillar {n}" for n, (_, s, e, _) in self.pillars.items() if s <= ln <= e),
            next((t[:60] for _, t, h in reversed(self.headings) if h <= ln), default),
        )


_re = re.compile
_ci = lambda p: _re(p, re.I)
_ws = lambda p: _re(p.replace(" ", r"\s+"), re.I)
_issue = lambda sev, cid, sec, msg, ln=None, ev="": AuditFinding(
    severity=sev, check_id=cid, section=sec, line=ln, message=msg, evidence=ev
)

_FENCE_RE, _HDR_RE, _HR_RE = (
    _re(r"^\s*(`{3,}|~{3,})"),
    _re(r"^\s*(#{1,6})\s+(.+?)\s*#*\s*$"),
    _re(r"^\s*(?:[-*_]\s*){3,}$"),
)
_LIST_RE = _re(r"^(?:[-*+]|\d+[.)])\s+")
_IMG_RE = _re(r"!\[(?P<alt>[^\]]*)\]\((?P<path>[^)\s]+)(?:\s+[\"'][^\"']*[\"'])?\)")
_PKW_RE = _ws(r"\bpillar\s*(10|[1-9])\b")
_PNUM_RE = _re(r"^(10|[1-9])(?:\.(?!\d)|[\)\:\-\u2013\u2014]|\s+[\-\u2013\u2014:])\s*\S")
_ANAT_RE = _ws(r"executive anatomy|1-?page|anatomy card")
_DASH_RE = _ws(r"(?:sector ceo|ceo|sector) (?:operating )?dashboard|sector ceo")
_STAG_RE = _ws(r"(?:retrospective )?credibility stagger|stagger chart|retrospective credibility|guidance vs\.? actual")
_BS_HDR_RE = _ws(r"blind[\s-]*spot register|what public data cannot see")
_TIMELINE_HDR_RE = _ws(r"\b(?:five-?year\s+business\s+timeline|business\s+timeline|what\s+changed\s+and\s+why)\b")
_OTC_HDR_RE = _ws(r"\b(?:order-?to-?cash|how\s+one\s+sale\s+becomes\s+cash)\b")
_ASSUMP_REG_HDR_RE = _ws(r"\b(?:assumptions?\s+(?:and|&)\s+adjustments?\s+register|assumptions?\s+register)\b")
_ASSET_KW_RE = _ws(r"\b(?:pp&e|property,?\s+plant|current assets|factories|stores|facilities)\b")
_RATIO_KW_RE = _ws(r"\b(?:dupont|current ratio|quick ratio|solvency|altman|debt\s*/\s*ebitda|interest coverage)\b")
_PEER_BENCH_KW_RE = _ws(r"\b(?:peer median|vs\.?\s+peer|peer benchmark|peer ratio|compared to peers|comp(?:arable)? median)\b")
_WATCHPOINT_KW_RE = _ws(r"\b(?:watchpoints?|monitoring triggers?|cfo triggers?|early[\s-]warning triggers?|pay attention|leading indicator|clear(?:s)?\s*/\s*escalate)\b")
_WATCHPOINT_NUM_RE = _ci(r"(?:>=|<=|[<>]\s*\d|\b(?:above|below|exceeds?|falls?\s+below|rebounds?\s+above|drops?\s+below)\s+(?:[A-Z]{2,3}\s*)?[\d$£€¥₩₹])")
_TREND_EVAL_KW_RE = _ws(r"\b(?:driven by|compression|inflect(?:ed|ing|ion)|operating leverage|volatile|volatility|deteriorat(?:ed|ing)|improv(?:ed|ing)|healthy|weakening|structurally benign|basis break)\b")
_SOFT_FORECAST_RE = _ws(r"\b(?:once\s+[a-z0-9/\-\s]{2,32}\s+normalizes?|as\s+(?:newly\s+commissioned\s+)?factories\s+ramp|will\s+(?:rebound|recover|stabilize|improve|normalize)\s+(?:in|by|over)|expected\s+(?:h[12]|q[1-4]|fy\d\d)\s+(?:recovery|rebound))\b")

_UNATTRIBUTED_CAUSAL_SPEC_RE = _ws(
    r"\b(?:customers?\s+(?:switched|fled|abandoned|defected)\b.{0,45}\bbecause\b"
    r"|because\s+of\s+(?:poor|weak|inferior|bad|failing)\s+(?:innovation|execution|strategy|leadership|products?)"
    r"|proving\s+(?:that\s+)?management\b)"
)
_METRIC_BECAUSE_RE = _ws(
    r"\b(?:margins?|revenue|sales|profits?|ebit|ebitda|growth|demand|volume)\s+"
    r"(?:fell|declined|dropped|compressed|expanded|rose|grew)"
    r"(?:\s+(?:by\s+)?[\+\-]?\d+(?:\.\d+)?(?:\s*(?:%|bps\b|pp\b|x\b)))?\s+because\b"
)
_PRIMARY_DRIVER_RE = _ws(r"\b(?:primarily|mainly|largely)\s+(?:driven|caused)\s+by\b")
_CAUSAL_ATTRIB_RE = _ws(
    r"\b(?:management\s+(?:attributed|stated|cited|explained|disclosed)"
    r"|per\s+(?:item\s+7|note\s+\d+|the\s+(?:filing|annual|interim))"
    r"|filing\s+(?:attributes|cites|discloses)"
    r"|according\s+to\s+(?:management|the\s+filing))\b"
)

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

_SCOPE_DISC_RE = _ws(
    r"\b(?:(?:no|zero|excludes?(?: all| any)?) (?:forecasts?|projections?|valuations?|dcf|price targets?|target prices?|ratings?|recommendations?|investment advice|buy\s*/\s*hold\s*/\s*sell|zone[\s-]?d)|not investment advice|does not include|forbidden|zone[\s-]?d|strictly excluded|non-?goals?)\b"
)
_DISC_HDR_RE = _ci(r"\b(?:epistemic|scope|guardrail|disclaimer|methodology|boundary|non-?goal|policy|no|zero|excludes?|forbidden|zone[\s-]?d)\b")
_ASC820_RE = _ws(
    r"\b(?:asc\s*820|ifrs\s*(?:9|13)|fvpl|fvtpl|fvoci|level [123] fair value)\b|\bfair value of (?:plan assets|derivatives?|hedg\w+|contingent consideration|level [123]|marketable securities|(?:long-?term )?debt|financial (?:assets?|liabilities|instruments?)|share-?based|options?|rsus?|warrants?|investments?|equity securities|loans?|goodwill|collateral)\b"
)
_MGMT_ATTRIB_FORECAST_RE = _ws(
    r"\b(?:management\s+(?:disclosed|guided|stated|targeted)|zone\s*b|initial\s+management\s+target)\b"
)

FORBIDDEN_HEADING_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (p.rstrip("?"), _ws(rf"\b{p}\b"))
    for p in "valuation|dcf|discounted cash flow|price targets?|target prices?|investment recommendations?|coverage ratings?|analyst ratings?|buy\\s*/\\s*hold\\s*/\\s*sell|bull\\s*/\\s*base\\s*/\\s*bear|financial forecasts?|earnings forecasts?|forward projections?|stock outlook".split("|")
)
_RAT = r"(?:strong )?(?:buy|sell|hold|outperform|underperform|overweight|underweight)"
ZONE_D_BODY_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("ZONE_D_RATING", "Forbidden rating", _ws(rf"\b(?:{_RAT} (?:rating|recommendation)|we recommend (?:buying|selling|holding|accumulating|shorting)|rating\s*:\s*{_RAT})\b")),
    ("ZONE_D_PRICE_TARGET", "Forbidden price target", _ws(r"\b(?:target prices?|price targets?)\b")),
    (
        "ZONE_D_VALUATION_JUDGMENT",
        "Forbidden valuation/DCF/upside",
        _ws(
            r"\b(?:undervalued|overvalued|fairly valued|(?:attractive|compelling) entry(?: point)?"
            r"|(?:intrinsic|fair) value (?:of|estimate|range|is|per share)"
            r"|(?:discounted cash flow|reverse[- ]dcf) (?:model|valuation|implies|yields)"
            r"|(?:upside|downside) (?:of|potential of) [\+\-]?\d+(?:\.\d+)?%"
            r"|(?:stock|shares?|equity)\s+(?:looks?|appears?|is|seems?)\s+(?:cheap|expensive|rich|attractively\s+priced|bargain))\b"
        ),
    ),
    (
        "ZONE_D_ANALYST_FORECAST",
        "Forbidden forecast",
        _ws(
            r"\b(?:we (?:forecast|project|estimate|expect|predict)"
            r"|projected (?:revenue|ebit|ebitda|eps|fcf|net income|margin)"
            r"|future operating cash flow"
            r"|without requiring new (?:debt|borrowing))\b"
        ),
    ),
    ("ZONE_D_FORWARD_FY_ESTIMATE", "Forbidden FY/CY estimate", _ci(r"\b(?:FY|CY)\s?20\d\dE\b")),
)
_UNATTRIB_OUTCOME_FORECAST_RE = _ws(
    r"\b(?:revenue|sales|margins?|ebit|ebitda|eps|earnings|profit|fcf|cash\s+flow|demand|growth)\s+"
    r"(?:will|should|is\s+likely\s+to|are\s+likely\s+to|is\s+set\s+to|is\s+poised\s+to|will\s+likely|is\s+expected\s+to)\s+"
    r"(?:grow|rise|expand|recover|rebound|improve|decline|fall|compress|stabilize|normalize|accelerate|slow)\b"
    r"|\bwill\s+(?:likely\s+)?(?:grow|rise|expand|recover|rebound|improve|decline|fall)\b.{0,40}\bnext\s+(?:year|quarter)\b"
)

_INLINE_CODE_STRIP_RE = _re(r"`[^`\n]+`")
_SEMANTIC_TAG_RE = _ci(r"\{\{(?:good|bad):([^{}\n]+?)\}\}")
_MALFORMED_SEMANTIC_TAG_RE = _ci(r"\{\{(?:good|bad):")
_SOURCES_HDR_RE = _ci(r"^(?:sources|references|source\s+registry|bibliography|works\s+cited)\b")
_SOURCE_TABLE_DEF_RE = _re(r"^\|\s*\[?(\d+)\]?\.?\s*\|")
_SOURCE_LINE_DEF_RE = _re(r"^(?:[-*+]\s+)?(?:\[(\d+)\]|(\d+)\.)\s+\S")
_NUM_CIT_RE = _re(r"(?<!\!)\[(\d+(?:\s*[-,]\s*\d+)*)\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))")
_VERBOSE_CIT_RE = _ci(
    r"(?<!\!)\[(?!\!)(?!\d+(?:\s*[-,]\s*\d+)*\])(?!(?:basis|ok|n/a|na|tbd|unaudited|audited)\])[^\]\n]{4,120}\](?!\s*(?:\((?:https?://|file://|#)|:\s*(?:https?://|file://|#)))"
)
_CIT_RE = _ci(rf"(?:{_NUM_CIT_RE.pattern}|{_VERBOSE_CIT_RE.pattern})")

_FX = "USD|CNY|RMB|JPY|EUR|GBP|HKD|CAD|AUD|SGD|NZD|MXN|CHF|TWD|BRL|KRW|INR|SEK|NOK|DKK|ZAR"
_OTHER_FX = "AED|ARS|BHD|CLP|COP|CZK|EGP|HUF|IDR|ILS|KWD|MYR|NGN|PEN|PHP|PKR|PLN|QAR|RON|RUB|SAR|THB|TRY|UAH|VND"
_ALL_FX = f"{_FX}|{_OTHER_FX}"
_SUF = r"(?:(?:tr|b|m)illions?|thousands?|tn|bn|mn|mm|[TBMK])"
_CCY_PREFIX_SYMS = r"(?:NT|US|HK|CA|AU|SG|NZ|MX|R|C|A|S)\$"
_CCY_SYMS = rf"(?:{_CCY_PREFIX_SYMS}|(?-i:[A-Z]{{1,2}})\$|[\$€£¥₩₹₱₪฿₫]|Rs\.\s*|Rs\s+|kr\.?\s+)"
_CCY = rf"(?:{_CCY_SYMS}|(?:{_ALL_FX})\s+)"
_QUANT_RE = _ws(
    rf"(?:{_CCY}\s*\d[\d,]*(?:\.\d+)?(?:\s*{_SUF})?"
    rf"|(?<![A-Za-z0-9])\d[\d,]*(?:\.\d+)?(?:\s*{_SUF})?\s+kr\.?(?![A-Za-z0-9_])"
    rf"|(?<![A-Za-z0-9])\d+(?:\.\d+)?\s*(?:%|bps\b|basis points?|percentage points?|\bpp\b))"
)

_SUBSEGMENT_QUALIFIER_RE = _ws(
    r"\b(?:segment|services|cloud|product|geographic|regional|north america|emea|apac|international|domestic|deferred|unearned|recurring|subscription|licensing|advertising|hardware|software|per (?:share|employee|user)|q[1-4]\b|(?:first|second|third|fourth) quarter|(?:three|six|nine) months|half-?year|h[12]\b|ttm|ltm|ytd|(?:trailing|last) twelve months|quarterly|interim)\b"
)
_INTERIM_RE = _ci(r"\b(?:q[1-4]|[1-4]q|h[12]|[12]h|6m|9m|ttm|ltm|ytd|quarterly|interim)\b")
_LTM_RE = _ws(r"\b(?:ltm|ttm|(?:trailing|last) twelve months)\b")
_REV_RE = _ws(r"\b(?:total |consolidated |net )?revenues?\b(?!\s+retention\b)|\bnet sales\b")
_LATEST_CTX_RE = _ws(r"\b(?:total|consolidated|latest fy|full[- ]year|annual)\b")
_Q_REV_EXCLUDE_RE = _ws(
    r"\b(?:ltm|ttm|(?:trailing|last) twelve months|9m|6m|ytd|h[12]\b|half-?year|(?:six|nine) months|segment|services|cloud|product|internet|smartphones?|iot|direct\s+(?:ev|nev)|ev|nev|overseas|deferred|unearned|recurring|subscription|licensing|advertising|hardware|software|per (?:share|employee|user))\b"
)
_LTM_REV_EXCLUDE_RE = _ws(
    r"\b(?:segment|services|cloud|product|internet|smartphones?|iot|direct\s+(?:ev|nev)|ev|nev|overseas|deferred|unearned|recurring|subscription|licensing|advertising|hardware|software|per (?:share|employee|user))\b"
)
_ALT_EBIT_BASIS_RE = _ws(
    r"\b(?:ifrs\s+operating\s+profit|incl\.?\s*fvtpl|including\s+fvtpl|fvtpl|fair[\s-]value|as\s+reported|summed\s+to|basis\s+break|core\s*/\s*ifrs)\b"
)

METRIC_SPECS = tuple(
    (
        k,
        lbl,
        (k, *ks.split()),
        _ws(p),
        ua,
        _ci(f"{_ws(ex).pattern}|{_SUBSEGMENT_QUALIFIER_RE.pattern}") if ex else _SUBSEGMENT_QUALIFIER_RE,
        _ws(ex) if ex else None,
    )
    for k, lbl, ks, p, ua, ex in (
        ("revenue", "Revenue", "total_revenue sales", _REV_RE.pattern, False, r"\b(?:of|%|share of)\s+(?:fy\s*20\d\d\s+|q[1-4]\s+)?revenues?\b|\brevenue\s+(?:growth|retention|margin|mix|share)\b"),
        ("ebit", "EBIT", "operating_income", r"\bebit\b(?!da)|\boperating (?:income|profit|earnings)\b", False, r"\bebit\s+margin\b|\boperating\s+(?:margin|loss)\b|\bsegment\s+operating\b"),
        ("net_income", "Net Income", "net_profit profit_for_the_year", r"\b(?:ifrs\s+|gaap\s+)?net (?:income|profit|earnings)\b|\bprofit for the (?:year|period)\b", False, r"\b(?:adjusted|adj\.?|non-?(?:gaap|ifrs)|core|underlying)\s+net\s+(?:income|profit|earnings)\b|\bnet\s+(?:income|profit)\s+margin\b"),
        ("cfo", "CFO", "operating_cash_flow", r"\bcfo\b|\boperating cash flow\b|\bcash (?:from|provided by) operating activities\b", False, r"\bcfo\s*/\s*(?:debt|ebitda)\b"),
        ("capex", "CapEx", "capital_expenditures", r"\bcapex\b|\bcapital expenditures?\b|\bpurchases? of (?:property|pp&e)\b", True, r"\bcapex\s*(?:/|%)\b"),
        ("statement_fcf", "FCF", "free_cash_flow fcf", r"\bstatement fcf\b|\bfree cash flow\b|\bfcf\b", False, r"\btrue fcf\b|\bex-?sbc\b|\bfcf\s*(?:margin|/\s*ni)\b"),
        ("cash", "Cash", "cash_and_equivalents total_cash", r"\bcash (?:and|&) (?:cash equivalents|short-?term investments|sti\b|marketable securities)\b|\btotal cash\b|\bcash balance\b|^\s*\*?\*?cash\*?\*?\s*$", False, r"\bcash flow\b|\bbroad\s+(?:total\s+)?cash\b|\brestricted cash\b|\bnet\s+(?:balance[- ]sheet\s+)?cash\b|\bexcess cash\b|\boperating cash\b"),
        ("total_debt", "Total Debt", "debt total_borrowings", r"\btotal debt\b|\bgross debt\b|\btotal borrowings\b", False, r"\bnet debt\b|\bdebt\s*/\s*(?:ebitda|equity|eq)\b"),
    )
)

_EXTRA_METRIC_WALL_RE = _ws(
    r"\b(?:"
    r"(?:adjusted|adj\.?|non-?(?:gaap|ifrs)|core|underlying)\s+net\s+(?:income|profit|earnings)"
    r"|true\s+fcf(?:\s+ex-?sbc)?|fcf\s+ex-?sbc|free\s+cash\s+flow\s+ex-?sbc"
    r"|(?:broad\s+(?:total\s+)?|restricted\s+|net\s+(?:balance[- ]sheet\s+)?|excess\s+|operating\s+)cash(?:\s+(?:and|&)\s+(?:cash\s+equivalents|short-?term\s+investments|sti\b|marketable\s+securities)|\s+(?:resources|balance))?"
    r"|(?:net|current|short-?term|long-?term|non-?current|non-?lease\s+long-?term)\s+(?:debt|borrowings)"
    r"|(?:of|%|share\s+of)\s+(?:(?:fy\s*)?20\d\d\s+|q[1-4]\s+20\d\d\s+|q[1-4]\s+|ltm\s+)?revenues?"
    r"|(?:segment|services|cloud|product|internet|overseas|direct\s+(?:ev|nev)|ev|nev|smartphones?|iot|deferred|unearned|recurring|subscription|licensing|advertising|hardware|software)\s+revenues?"
    r"|(?:segment|ev|nev|ai|division|unit)\s+operating\s+(?:income|profit|loss)"
    r"|gross\s+(?:profit|margin)|ebitda\b|ebit\s+margin|operating\s+(?:margin|loss)|net\s+(?:income\s+|profit\s+)?margin|fcf\s+margin|net\s+loss"
    r"|(?:total|current|non-?current)\s+assets|(?:total|shareholders'?|book)\s+equity"
    r"|(?:net\s+|gross\s+|raw\s+materials\s+|finished\s+goods\s+|ev\s+)?inventory"
    r"|accounts?\s+(?:receivable|payable)|deferred\s+revenue|lease\s+liabilities"
    r"|(?:operating|total)\s+(?:invested\s+capital|ic)\b"
    r"|r&d(?:\s+expenses?)?|s&m(?:\s+expenses?)?|sg&a(?:\s+expenses?)?|d&a\b|sbc\b|share-?based\s+(?:compensation|awards)"
    r"|buybacks?|repurchases?|dividends?(?:\s+paid)?|acquisitions?|tax\s+(?:payments?|provision|outflows?)|interest\s+(?:income|expense)"
    r"|capital\s+commitments?|working\s+capital|cash\s+flow\b|arr\b|rpo\b|gmv\b|asp\b"
    r")\b"
)

_PRE_MOD_FORBID_RE = _ci(
    r"[,;:()\[\]/]|->|→|\b(?:and|or|vs\.?|versus|while|whereas|but|exceeded|against|to|from|of|in|at|by|was|were|is|are|stood|reached|totaled|fell|rose|grew|declined|dropped|expanded|compressed|below|above|than)\b"
)
_POST_GAP_FORBID_RE = _ci(
    r"[,;]|->|→|\b(?:and|or|vs\.?|versus|while|whereas|exceeded|below|above|by|against|compared\s+to|than)\b"
)
_PAREN_STRIP_RE = _re(r"\([^()]*\)")
_TABLE_FORMULA_PAREN_RE = _ci(r"\([^()]*?(?:\s+[-+*/]\s+|%|\bless\b|\bminus\b|\bplus\b|\bdivided\s+by\b)[^()]*\)")
_TRAJECTORY_ARROW_RE = _re(r"(?:->|→)")
_LOCAL_CTX_SPLIT_RE = _ci(r"[;/]|\b(?:and|while|whereas|vs\.?|versus)\b|,(?![^()]*\))")

_SCALE_MAP = {
    t: m
    for m, ts in ((1e12, "t tn trillion"), (1e9, "b bn billion"), (1e6, "m mn mm million"), (1e3, "k thousand"))
    for t in ts.split()
}
_SCALE_HINTS = tuple(
    (
        _ci(
            rf"\(\s*(?:{_CCY_PREFIX_SYMS}|[\$€£¥₩₹])?\s*in\s+{w}s\s*\)"
            rf"|\(\s*(?:{_CCY_PREFIX_SYMS}|[\$€£¥₩₹])\s*{a}\s*\)"
            rf"|\bin\s+{w}s\b"
            rf"|\b(?:{_ALL_FX}|kr\.?)\s*{a}\b"
        ),
        m,
    )
    for w, a, m in (("trillion", "t", 1e12), ("billion", "bn?", 1e9), ("million", "m[nm]?", 1e6), ("thousand", "k", 1e3))
)
_NUM_RE = _ci(
    rf"(?<![A-Za-z0-9_])(?P<po>\()?(?P<s1>[-−])?(?P<ccy>{_CCY})?(?P<s2>[-−])?"
    rf"(?P<num>\d{{1,3}}(?:,\d{{3}})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    rf"(?:\s*(?P<suf>{_SUF}))?(?:\s+(?P<ccy_post>kr\.?)(?![A-Za-z0-9_]))?(?P<pc>\))?(?![A-Za-z0-9_%])"
)
_NF_PRE_RE = _ci(r"(?:fy|cy|q[1-4]|item|note|pillar|asc|asu|fasb|sec|page|pp?\.|part|section|form|rule|reg)\s*$")
_NF_POST_RE = _ws(r"^\s*(?:%|x\b|bps?\b|basis points?|years?|months?|days?|quarters?)")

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
_H_RE = _ci(rf"(?<![$€£¥₩₹0-9.])\b(h[12]|[12]h|6m|9m)[\s'/_-]*(fy\s*)?(?:(20\d\d)|(\d\d)){_UG}")
_CCY_PRE_RE = _ci(rf"(?:{_ALL_FX})\s*$")
_PROSE_QEND_RE = _ci(r"\b(?:(?:mar(?:ch|\.)?\s+31|jun(?:e|\.)?\s+30|sept?(?:ember|\.)?\s+30|dec(?:ember|\.)?\s+31),?\s+20\d\d|(?:31\s+mar(?:ch|\.)?|30\s+jun(?:e|\.)?|30\s+sept?(?:ember|\.)?|31\s+dec(?:ember|\.)?)\s+20\d\d)\b")
_FUT_RE = _ws(r"\b(?:matur(?:es?|ity|ities|ing)|due (?:in|on|by)|expir(?:es?|ing|ation)|effective (?:after|on|for|date)|loe\b|loss of exclusivity|sunset|callable|redemption|covenant step|regulatory|ruling|hearing|scheduled)\b")
_TIE_KEYS = "metric label expected status matched_value raw_match relative_diff_pct tolerance_pct line citation_present conflict_lines excerpt".split()
_CCY_HINT_RE = _ci(
    rf"(?P<sym>{_CCY_PREFIX_SYMS}|(?-i:[A-Z]{{1,2}})\$|[\$€£¥₩₹₱₪฿₫]|Rs\.(?=\s|$)|\bRs(?=\s)|\bkr\.?(?=\s|\)|$))|\b(?P<iso>{_ALL_FX})\b"
)
_DIGITS_RE = _re(r"(\d+(?:,\d{3})*(?:\.(\d+))?)")

_CCY_NORM_MAP: dict[str, str] = {
    "$": "DOLLAR_SIGN",
    "US$": "USD",
    "USD": "USD",
    "CNY": "CNY",
    "RMB": "CNY",
    "JPY": "JPY",
    "¥": "JPY_OR_CNY",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
    "HK$": "HKD",
    "HKD": "HKD",
    "CA$": "CAD",
    "C$": "CAD",
    "CAD": "CAD",
    "AU$": "AUD",
    "A$": "AUD",
    "AUD": "AUD",
    "SG$": "SGD",
    "S$": "SGD",
    "SGD": "SGD",
    "NZ$": "NZD",
    "NZD": "NZD",
    "MX$": "MXN",
    "MXN": "MXN",
    "CHF": "CHF",
    "NT$": "TWD",
    "TWD": "TWD",
    "R$": "BRL",
    "BRL": "BRL",
    "₩": "KRW",
    "KRW": "KRW",
    "₹": "INR",
    "RS.": "INR",
    "RS": "INR",
    "INR": "INR",
    "SEK": "SEK",
    "NOK": "NOK",
    "DKK": "DKK",
    "KR": "NORDIC_KR",
    "KR.": "NORDIC_KR",
    "ZAR": "ZAR",
}
_DOLLAR_CCYS = frozenset({"USD", "CAD", "AUD", "NZD", "SGD", "HKD", "TWD", "MXN"})
_NORDIC_CCYS = frozenset({"SEK", "NOK", "DKK"})

_CLAIM_STOPWORDS = frozenset(
    "that this with from were been have into over more less also only than they their there which about would could should likely reached totaled stood remained reported fiscal year period million billion thousand percent".split()
)


def _norm_ccy_tok(raw: str) -> str:
    s = (raw or "").strip().upper()
    if not s:
        return ""
    return _CCY_NORM_MAP.get(s, "UNKNOWN_CCY")


def _ccy_compatible(tok_ccy: str, ctx_ccy: str, expected_ccy: str) -> bool:
    exp = "CNY" if expected_ccy == "RMB" else expected_ccy
    if not exp:
        return True
    eff = tok_ccy or ctx_ccy
    if not eff:
        return True
    if eff == "UNKNOWN_CCY":
        return False
    if eff == "DOLLAR_SIGN":
        return exp in _DOLLAR_CCYS
    if eff == "JPY_OR_CNY":
        return exp in {"CNY", "JPY"}
    if eff == "NORDIC_KR":
        return exp in _NORDIC_CCYS
    return eff == exp


def _check_rounding_match(
    val: float,
    raw_match: str,
    scale: float,
    expected: float,
    use_abs: bool,
) -> tuple[bool, float, float]:
    dm = _DIGITS_RE.search(raw_match)
    decimals = len(dm.group(2)) if (dm and dm.group(2)) else 0
    ulp = (10.0 ** (-decimals)) * scale
    half_ulp_band = 0.5 * ulp * 1.02
    a = abs(val) if use_abs else val
    b = abs(expected) if use_abs else expected
    abs_diff = abs(a - b)
    if b == 0.0:
        abs_tol = max(half_ulp_band, 1e6)
        ok = abs_diff <= abs_tol
        return ok, (0.0 if ok else 1.0), 0.0
    rel_diff = abs_diff / abs(b)
    ok = (abs_diff <= half_ulp_band) or (rel_diff <= 0.005)
    eff_tol_rel = max(half_ulp_band / abs(b), 0.005)
    return ok, rel_diff, eff_tol_rel


_dump = lambda o: (r if isinstance(r := fn(mode="python"), dict) else {}) if callable(fn := getattr(o, "model_dump", None)) else (dict(o) if isinstance(o, Mapping) else {})
_qym = lambda yr, q, mo: (lambda y, m: (y, m + 1))(*divmod(yr * 12 + (mo - 1) - (4 - q) * 3, 12))


def _first_defined(row: Mapping[str, Any], keys: Sequence[str]) -> float | None:
    for fk in keys:
        if fk in row and row[fk] is not None:
            v = safe_float(row[fk])
            if v is not None:
                return v
    return None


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


def _extract_nums_with_spans(ln: int, cl: str, raw: str, sc: float | None, in_t: bool = False):
    out = []
    for m in _NUM_RE.finditer(cl):
        st, en, rn = *m.span(), m.group("num")
        if _NF_PRE_RE.search(cl[max(0, st - 16) : st]) or _NF_POST_RE.search(cl[en : en + 18]) or (base := safe_float(rn.replace(",", ""))) is None:
            continue
        suf = (m.group("suf") or "").lower().rstrip("s")
        ccy = (m.group("ccy") or m.group("ccy_post") or "").strip()
        if not ccy and not suf and 1900 <= base <= 2100 and "." not in rn and "," not in rn:
            continue
        mult = (
            _SCALE_MAP[suf]
            if suf
            else (
                sc
                if in_t and sc is not None
                else ((sc if sc is not None and base < 1e6 else 1.0) if ccy else (1.0 if "," in rn and base >= 1_000_000 else None))
            )
        )
        if mult is not None:
            v = base * mult
            is_neg = bool(m.group("s1") or m.group("s2") or (in_t and m.group("po") and m.group("pc")))
            signed = -abs(v) if is_neg else v
            out.append((signed, m.group(0).strip(), ln, raw.strip()[:180], _norm_ccy_tok(ccy), float(mult), st, en))
    return out


def _extract_nums(ln: int, cl: str, raw: str, sc: float | None, in_t: bool = False):
    return [item[:6] for item in _extract_nums_with_spans(ln, cl, raw, sc, in_t)]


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
            for sent in re.split(r"(?<=[.!?])\s+", txt):
                if (um := _UNATTRIB_OUTCOME_FORECAST_RE.search(sent)) and not _MGMT_ATTRIB_FORECAST_RE.search(sent):
                    hit = True
                    _add(ln, "ZONE_D_ANALYST_FORECAST", sec, f"Forbidden unattributed forecast{suf}: '{um.group(0)}'.", ev)
        return hit

    for _, t, ln in doc.headings:
        if not (_SCOPE_DISC_RE.search(t) and _DISC_HDR_RE.search(t)) and _scan(t, ln, doc.sec(ln), t[:180], True, False, " heading"):
            bad_h.add(ln)
    for ln, line in doc.body:
        if (s := line.strip()) and ln not in bad_h and not doc.in_sources(ln) and not _SCOPE_DISC_RE.search(s):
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
    if 1 in doc.pillars and doc.pillars[1][1] > 1:
        cutoff = doc.pillars[1][1] - 1
    elif doc.pillars and (first_p := min(s for _, s, _, _ in doc.pillars.values())) > 1:
        cutoff = first_p - 1
    else:
        cutoff = 40
    header_txt = "\n".join(line for ln, line in doc.body if ln <= cutoff and not doc.in_sources(ln))
    if nm:
        name_cands: list[str] = [nm]
        stem = nm
        for _ in range(3):
            nxt = _CORP_SUFFIX_RE.sub("", stem).strip(" ,.")
            if nxt == stem or not nxt:
                break
            stem = nxt
        if stem and len(stem) >= 3:
            name_cands.append(stem)
        if any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", header_txt, re.I) for c in dict.fromkeys(name_cands)):
            return []
    if tk:
        etk = re.escape(tk)
        if len(tk) <= 3 or (tk.isalpha() and len(tk) <= 4):
            tk_pat = _ci(rf"(?:\(\s*{etk}\s*(?:\)|[,;:/])|`{etk}`|\b(?:ticker|symbol)\s*(?:is\s+|[:=]\s*)?`?{etk}`?(?!\w))")
        else:
            tk_pat = _ci(rf"(?<!\w){etk}(?!\w)")
        if tk_pat.search(header_txt):
            return []
    return [_issue("ERROR", "ISSUER_IDENTITY_MISMATCH", "Report", f"Report header never names dossier issuer '{nm or tk}' ({tk or 'n/a'}).")]


def _documented_alt_fy_ebit(anatomy: Row, fyr: str | None) -> float | None:
    drifts = anatomy.get("drift_events") or []
    eb_drifts = [
        d
        for d in drifts
        if isinstance(d, Mapping)
        and d.get("drift_type") == "ebit_basis_divergence"
        and (not fyr or str(d.get("period") or "").startswith(fyr))
    ]
    if not eb_drifts:
        return None
    if fyr and isinstance(qrows := anatomy.get("quarterly_summary"), list):
        q_ebits = [
            v
            for r in qrows
            if isinstance(r, Mapping)
            and str(r.get("period_end") or "").startswith(fyr)
            and (v := _first_defined(r, ("ebit", "operating_income"))) is not None
        ]
        if len(q_ebits) == 4:
            return float(sum(q_ebits))
    for d in eb_drifts:
        if m := re.search(r"4Q\s+standalone\s+EBIT\s+sum\s*\(([\d,.\-]+)\)", str(d.get("detail") or ""), re.I):
            if (v := safe_float(m.group(1))) is not None:
                return v
    return None


def _split_clauses(text: str) -> list[str]:
    parts: list[str] = []
    start = 0
    for m in re.finditer(r"\s*;\s*|\.\s+", text):
        if m.group(0).startswith("."):
            prefix = text[max(0, m.start() - 10) : m.start()]
            if re.search(r"\b(?:rs|kr|vs|inc|corp|ltd|co|no|adj|incl|excl|approx|est|pp?)$", prefix, re.I):
                continue
        if seg := text[start : m.start()].strip():
            parts.append(seg)
        start = m.end()
    if tail := text[start:].strip():
        parts.append(tail)
    return parts or ([text.strip()] if text.strip() else [])


def _collect_clause_labels(clean_seg: str) -> list[tuple[int, int, str, str]]:
    raw_spans: list[tuple[int, int, str, str]] = []
    for m in _EXTRA_METRIC_WALL_RE.finditer(clean_seg):
        raw_spans.append((m.start(), m.end(), "WALL", m.group(0)))
    for k, _, _, lre, _, _, local_ex in METRIC_SPECS:
        for m in lre.finditer(clean_seg):
            s, e = m.span()
            l_win = clean_seg[max(0, s - 24) : s]
            if ls_hits := list(_ci(r"[,;()]|\b(?:and|vs\.?|versus)\b").finditer(l_win)):
                l_win = l_win[ls_hits[-1].end() :]
            r_win = clean_seg[e : min(len(clean_seg), e + 24)]
            if rs_hit := _ci(r"[,;()]|\b(?:and|vs\.?|versus)\b").search(r_win):
                r_win = r_win[: rs_hit.start()]
            ctx_around = f"{l_win}{m.group(0)}{r_win}"
            kind = "WALL" if (local_ex and local_ex.search(ctx_around)) else k
            raw_spans.append((s, e, kind, m.group(0)))
    raw_spans.sort(key=lambda x: (x[0], -(x[1] - x[0]), 0 if x[2] == "WALL" else 1))
    resolved: list[tuple[int, int, str, str]] = []
    for span in raw_spans:
        s, e, _, _ = span
        if resolved and s < resolved[-1][1]:
            prev = resolved[-1]
            if (e - s) > (prev[1] - prev[0]) and s == prev[0]:
                resolved[-1] = span
            continue
        resolved.append(span)
    return resolved


def _bind_clause_nums(
    seg: str,
    raw_line: str,
    ln: int,
    ctx_ccy: str,
    exp_ccy: str,
) -> list[tuple[str, tuple[int, int], tuple[Any, ...], str]]:
    if _TRAJECTORY_ARROW_RE.search(seg):
        return []
    clean_seg = seg.replace("**", "").replace("__", "").replace("`", "").replace("*", "")
    labels = _collect_clause_labels(clean_seg)
    if not labels:
        return []
    nums = [n for n in _extract_nums_with_spans(ln, clean_seg, raw_line, None, False) if _ccy_compatible(n[4], ctx_ccy, exp_ccy)]
    if not nums:
        return []
    bindings: list[tuple[str, tuple[int, int], tuple[Any, ...], str]] = []
    for idx, n in enumerate(nums):
        ns, ne = n[6], n[7]
        prev_lbl = next((lb for lb in reversed(labels) if lb[1] <= ns), None)
        next_lbl = next((lb for lb in labels if lb[0] >= ne), None)
        has_num_after = idx + 1 < len(nums) and next_lbl is not None and nums[idx + 1][6] < next_lbl[0]
        has_num_before = idx > 0 and prev_lbl is not None and nums[idx - 1][7] > prev_lbl[1]

        chosen = None
        if next_lbl is not None and not has_num_after:
            gap_right = clean_seg[ne : next_lbl[0]]
            if len(gap_right) <= 40 and not _PRE_MOD_FORBID_RE.search(gap_right):
                chosen = next_lbl
        if chosen is None and prev_lbl is not None and not has_num_before:
            gap_left = clean_seg[prev_lbl[1] : ns]
            gap_left_flat = _PAREN_STRIP_RE.sub(" ", gap_left)
            if len(gap_left) <= 65 and not _POST_GAP_FORBID_RE.search(gap_left_flat):
                if not re.search(r"\bfrom\s*(?:\(?\s*(?:fy\s*)?20\d\d\s*\)?\s*)?$", gap_left_flat, re.I):
                    chosen = prev_lbl
        if chosen is None or chosen[2] == "WALL":
            continue
        ls, le, mkey, _ = chosen
        core_s, core_e = min(ls, ns), max(le, ne)
        p_end = next((lb[1] for lb in reversed(labels) if lb[1] <= core_s), 0)
        n_start = next((lb[0] for lb in labels if lb[0] >= core_e), len(clean_seg))
        left_raw = clean_seg[p_end:core_s]
        if left_splits := list(_LOCAL_CTX_SPLIT_RE.finditer(left_raw)):
            left_raw = left_raw[left_splits[-1].end() :]
        if "(" in left_raw and ")" not in left_raw:
            left_raw = left_raw[left_raw.rfind("(") + 1 :]
        right_raw = clean_seg[core_e:n_start]
        if m_rs := _LOCAL_CTX_SPLIT_RE.search(right_raw):
            right_raw = right_raw[: m_rs.start()]
        local_ctx = f"{left_raw}{clean_seg[core_s:core_e]}{right_raw}"
        bindings.append((mkey, (ls, le), n[:6], local_ctx))
    return bindings


def _check_numeric_tieouts(doc: _Doc, periods):
    if not doc.anatomy:
        return [], [], 0, 0, None, None
    ann, fyp, lq = periods
    fyr = str(fyp[1].year) if fyp else None
    fyr_re, yr_re = (_ci(rf"\b(?:fy\s*)?{fyr}\b"), _ci(r"\b(?:fy\s*)?(20\d\d)\b")) if fyr else (None, None)
    q_re = _ci(rf"(?:{re.escape(lq[3])}|{re.escape(lq[1])})" if lq[3] else re.escape(lq[1])) if lq else None
    exp_ccy = str(_dump(doc.anatomy.get("identity")).get("financial_currency") or "").strip().upper()
    alt_fy_ebit = _documented_alt_fy_ebit(doc.anatomy, fyr)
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
        if any(x in line_cited for x in grp) or any((start_ln - 3) <= x < start_ln for x in line_cited):
            cited_lines.update(grp)

    tlbl: dict[int, str] = {}
    lccy: dict[int, str] = {}
    tbl_other_fy: set[int] = set()
    tbl_rows: set[int] = set()
    summary_card_rows: dict[int, tuple[str, str]] = {}
    cmaps: list[dict[int, list[tuple[Any, ...]]]] = [{}, {}, {}]
    transposed_cells: dict[tuple[str, int], list[tuple[Any, ...]]] = {}

    psc, tsc, pccy, tccy, in_t = None, None, "", "", False
    other_fy_tbl, interim_only_tbl, is_summary_card = False, False, False
    cidx: tuple[int | None, int | None, int | None] = (None, None, None)
    rev_col_idx: int | None = None
    rev_col_sc: float | None = None
    rev_col_ccy: str = ""
    hdr_has_alt_ebit = False
    tbl_alt_ebit_lines: set[int] = set()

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
                qc = next((i for i, c in enumerate(cs) if q_re and q_re.search(c) and not _LTM_RE.search(c)), None)
                ltmc = next((i for i, c in enumerate(cs) if _LTM_RE.search(c)), None)
                hdr_years = set(yr_re.findall(s)) if yr_re else set()
                other_fy_tbl = bool(fyr and hdr_years and fyr not in hdr_years and fyc is None)
                interim_only_tbl = bool(fyc is None and _INTERIM_RE.search(s))
                is_summary_card = (
                    (len(cs) == 2 or (len(cs) == 3 and bool(_ci(r"^(?:dimension|item|category|summary)$").match(cs[0]))))
                    and fyc is None
                    and qc is None
                    and ltmc is None
                    and not other_fy_tbl
                    and not interim_only_tbl
                )
                cidx = (fyc, qc, ltmc)
                hdr_has_alt_ebit = bool(_ALT_EBIT_BASIS_RE.search(s))
                rev_col_idx, rev_col_sc, rev_col_ccy = None, None, ""
                if cidx == (None, None, None) and len(cs) >= 2 and not is_summary_card:
                    for j in range(1, len(cs)):
                        cj = cs[j]
                        if _REV_RE.search(cj) and not _ci(r"growth|margin|%|share|yoy|index|usd").search(cj.lower() if exp_ccy != "USD" else re.sub(r"\busd\b", "", cj, flags=re.I)):
                            rev_col_idx = j
                            rev_col_sc = next((m for p, m in _SCALE_HINTS if p.search(cj)), tsc)
                            if m_ccy := _CCY_HINT_RE.search(cj):
                                rev_col_ccy = _norm_ccy_tok(m_ccy.group("iso") or m_ccy.group("sym") or "")
                            else:
                                rev_col_ccy = tccy
                            break
            elif cs and not _re(r"^[\|\s:\-]+$").match(s):
                tlbl[ln], lccy[ln] = cs[0], tccy
                tbl_rows.add(ln)
                if other_fy_tbl or interim_only_tbl:
                    tbl_other_fy.add(ln)
                if hdr_has_alt_ebit:
                    tbl_alt_ebit_lines.add(ln)
                if is_summary_card and len(cs) >= 2:
                    summary_card_rows[ln] = (cs[0], _CIT_RE.sub(" ", cs[1]))
                for idx, cm in zip(cidx, cmaps):
                    if idx is not None and idx < len(cs) and (ns := _extract_nums(ln, _CIT_RE.sub(" ", cs[idx]), s, tsc, True)):
                        cm[ln] = ns
                if rev_col_idx is not None and rev_col_idx < len(cs):
                    row_p = cs[0].replace("**", "").replace("`", "").replace("*", "")
                    if ns := _extract_nums(ln, _CIT_RE.sub(" ", cs[rev_col_idx]), s, rev_col_sc, True):
                        eff_ccy = rev_col_ccy or tccy
                        compat = [n for n in ns if _ccy_compatible(n[4], eff_ccy, exp_ccy)]
                        if compat:
                            if _LTM_RE.search(row_p):
                                transposed_cells[("ltm_revenue", ln)] = compat
                            elif q_re and q_re.search(row_p) and not _ci(r"\b(?:9m|6m|ytd|h[12])\b").search(row_p):
                                transposed_cells[("latest_quarter_revenue", ln)] = compat
                            elif fyr_re and fyr_re.search(row_p) and not _INTERIM_RE.search(row_p):
                                transposed_cells[("revenue", ln)] = compat
        else:
            in_t, other_fy_tbl, interim_only_tbl, is_summary_card = False, False, False, False
            tsc, tccy, cidx = None, "", (None, None, None)
            rev_col_idx, rev_col_sc, rev_col_ccy, hdr_has_alt_ebit = None, None, "", False
            psc = hint if hint is not None else (None if not s else psc)
            pccy = chint if chint else ("" if not s else pccy)
            lccy[ln] = pccy

    fs: list[AuditFinding] = _check_issuer_identity(doc)
    ties: list[Row] = []

    def rec(k, l, e, st, n=None, d=None, tol=None, cit=False, conflict_lines=None):
        ties.append(
            dict(
                zip(
                    _TIE_KEYS,
                    (
                        k,
                        l,
                        e,
                        st,
                        n[0] if n else None,
                        n[1] if n else None,
                        round(d * 100, 2) if d is not None else None,
                        round(tol * 100, 2) if tol is not None else None,
                        n[2] if n else None,
                        cit if n else False,
                        list(conflict_lines or []),
                        n[3] if n else "",
                    ),
                )
            )
        )

    def _is_doc_alt_ebit(k: str, n: tuple[Any, ...], ctx_txt: str, ln: int) -> bool:
        if k != "ebit" or alt_fy_ebit is None:
            return False
        if not (_ALT_EBIT_BASIS_RE.search(ctx_txt) or ln in tbl_alt_ebit_lines):
            return False
        alt_ok, _, _ = _check_rounding_match(n[0], n[1], n[5], alt_fy_ebit, False)
        return alt_ok

    def _match(k, lbl, exp, ua, cm, lre, dre=None, cre=None, sup=False, is_annual=True):
        ok_mentions: list[tuple[tuple[Any, ...], float, bool, float]] = []
        conflict_mentions: list[tuple[tuple[Any, ...], float, bool, bool, float]] = []
        target_mkey = "revenue" if k in ("latest_quarter_revenue", "ltm_revenue") else k

        for ln, raw_line, cl in clines:
            ctx_ccy = lccy.get(ln, "")
            has_cit = ln in cited_lines

            if (k, ln) in transposed_cells:
                nums = transposed_cells[(k, ln)]
                b, ok_flag, d, tol = min(
                    ((n, *_check_rounding_match(n[0], n[1], n[5], exp, ua)) for n in nums),
                    key=lambda x: (not x[1], x[2]),
                )
                if ok_flag:
                    ok_mentions.append((b, d, has_cit, tol))
                else:
                    conflict_mentions.append((b, d, True, has_cit, tol))
                continue

            if ln in cm:
                ltxt = _TABLE_FORMULA_PAREN_RE.sub(" ", tlbl.get(ln, cl)).strip()
                if not lre.search(ltxt) or (dre and dre.search(ltxt)):
                    continue
                nums = [n for n in cm[ln] if _ccy_compatible(n[4], ctx_ccy, exp_ccy)]
                if not nums:
                    continue
                b, ok_flag, d, tol = min(
                    ((n, *_check_rounding_match(n[0], n[1], n[5], exp, ua)) for n in nums),
                    key=lambda x: (not x[1], x[2]),
                )
                if ok_flag:
                    ok_mentions.append((b, d, has_cit, tol))
                elif not _is_doc_alt_ebit(k, b, f"{ltxt} {raw_line}", ln):
                    conflict_mentions.append((b, d, True, has_cit, tol))
                continue

            if ln in tbl_other_fy:
                continue
            if ln in tbl_rows and ln not in summary_card_rows:
                continue

            if ln in summary_card_rows:
                dim_lbl, fact_txt = summary_card_rows[ln]
                raw_clauses = _split_clauses(fact_txt)
                if len(raw_clauses) == 1 and not lre.search(raw_clauses[0]) and lre.search(dim_lbl):
                    raw_clauses = [f"{dim_lbl}: {raw_clauses[0]}"]
                row_has_fyr = bool(fyr_re and fyr_re.search(fact_txt))
                row_has_other_period = bool(
                    _INTERIM_RE.search(fact_txt)
                    or (yr_re and fyr and any(y != fyr for y in yr_re.findall(fact_txt)))
                )
            else:
                if not lre.search(cl):
                    continue
                raw_clauses = _split_clauses(cl) or [cl]
                row_has_fyr, row_has_other_period = False, False

            active_fyr_clause = False
            for seg in raw_clauses:
                seg_has_fyr = bool(fyr_re and fyr_re.search(seg))
                seg_has_interim = bool(_INTERIM_RE.search(seg))
                seg_years = set(yr_re.findall(seg)) if yr_re else set()
                seg_has_other_yr = bool(fyr and seg_years and fyr not in seg_years)
                if seg_has_fyr and not seg_has_interim:
                    active_fyr_clause = True
                elif seg_has_interim or seg_has_other_yr:
                    active_fyr_clause = False

                if not lre.search(seg):
                    continue
                bindings = _bind_clause_nums(seg, raw_line, ln, ctx_ccy, exp_ccy)
                for mkey, _, n, local_ctx in bindings:
                    if mkey != target_mkey:
                        continue
                    if is_annual:
                        if _INTERIM_RE.search(local_ctx):
                            continue
                        local_yrs = set(yr_re.findall(local_ctx)) if yr_re else set()
                        if fyr and local_yrs and fyr not in local_yrs:
                            continue
                        if dre and _SUBSEGMENT_QUALIFIER_RE.search(local_ctx) and not _ci(
                            r"\b(?:total|consolidated)\s+(?:revenues?|net\s+sales|ebit|operating\s+(?:income|profit)|net\s+(?:income|profit)|cfo|capex|fcf|debt)\b"
                        ).search(local_ctx):
                            continue
                        clause_is_fyr = (
                            (fyr is not None and fyr in local_yrs)
                            or (seg_has_fyr and not seg_has_interim)
                            or (ln in summary_card_rows and (active_fyr_clause or (row_has_fyr and not row_has_other_period)))
                        )
                        if not clause_is_fyr:
                            if seg_has_interim or seg_has_other_yr or ln in summary_card_rows or not _LATEST_CTX_RE.search(seg):
                                continue
                    else:
                        local_has_cre = bool(cre and cre.search(local_ctx))
                        if k == "latest_quarter_revenue":
                            if _LTM_RE.search(local_ctx) or _ci(r"\b(?:9m|6m|ytd|h[12]|fy\s*20\d\d)\b").search(local_ctx):
                                continue
                            if not local_has_cre:
                                if not (cre and cre.search(seg)) or _LTM_RE.search(seg) or _ci(r"\b(?:9m|6m|ytd|h[12])\b").search(seg):
                                    continue
                        elif k == "ltm_revenue":
                            if not local_has_cre:
                                if _ci(r"\b(?:q[1-4]|h[12]|9m|6m|ytd|fy\s*20\d\d)\b").search(local_ctx):
                                    continue
                                if not (cre and cre.search(seg)):
                                    continue
                        elif cre and not (local_has_cre or cre.search(seg)):
                            continue
                        if dre and dre.search(local_ctx):
                            continue

                    ok_flag, d, tol = _check_rounding_match(n[0], n[1], n[5], exp, ua)
                    if ok_flag:
                        ok_mentions.append((n, d, has_cit, tol))
                    elif not _is_doc_alt_ebit(k, n, local_ctx, ln):
                        strong_ctx = bool(cre) or seg_has_fyr or bool(_LATEST_CTX_RE.search(seg))
                        conflict_mentions.append((n, d, strong_ctx, has_cit, tol))

        if sup and not ok_mentions:
            rec(k, lbl, exp, "superseded_by_newer_quarter")
            return False

        if conflict_mentions:
            conflict_lines = sorted({c[0][2] for c in conflict_mentions})
            ch, d, _, has_cit, tol = min([c for c in conflict_mentions if c[2]] or conflict_mentions, key=lambda x: x[1])
            if ok_mentions:
                ok_lines = sorted({o[0][2] for o in ok_mentions})
                rec(k, lbl, exp, "contradictory", ch, d, tol, has_cit, conflict_lines=conflict_lines)
                fs.append(
                    _issue(
                        "ERROR",
                        f"NUMERIC_CONTRADICTION_{k.upper()}",
                        doc.sec(ch[2]),
                        f"{lbl} contradicts dossier/other mentions (matched on line(s) {ok_lines}, contradicted on line(s) {conflict_lines}: '{ch[1]}'={ch[0]:,.0f} vs {exp:,.0f}).",
                        ch[2],
                        ch[3],
                    )
                )
            else:
                rec(k, lbl, exp, "mismatch_error", ch, d, tol, has_cit, conflict_lines=conflict_lines)
                fs.append(
                    _issue(
                        "ERROR",
                        f"NUMERIC_MISMATCH_{k.upper()}",
                        doc.sec(ch[2]),
                        f"{lbl} mismatch {d * 100:.2f}% (tol {tol * 100:.2f}%, '{ch[1]}'={ch[0]:,.0f} vs {exp:,.0f}).",
                        ch[2],
                        ch[3],
                    )
                )
            return False

        if ok_mentions:
            b, d, has_cit, tol = min(ok_mentions, key=lambda x: (not x[2], x[1]))
            rec(k, lbl, exp, "verified", b, d, tol, has_cit)
            if not any(o[2] for o in ok_mentions):
                fs.append(
                    _issue(
                        "WARN",
                        f"NUMERIC_TIEOUT_UNCITED_{k.upper()}",
                        doc.sec(b[2]),
                        f"{lbl} matched dossier value ('{b[1]}') without an inline or table citation.",
                        b[2],
                        b[3],
                    )
                )
            return True

        rec(k, lbl, exp, "not_found")
        fs.append(
            _issue(
                "ERROR",
                f"NUMERIC_TIEOUT_NOT_FOUND_{k.upper()}",
                "Numeric Tie-Outs",
                f"{lbl} ({exp:,.0f} {exp_ccy or ''}) not found with matching metric, period, and currency.".replace(" )", ")"),
            )
        )
        return False

    av = ac = 0
    for k, lbl, fks, lre, ua, dre, _ in METRIC_SPECS:
        exp = _first_defined(ann, fks)
        if exp is None:
            rec(k, f"FY {lbl}", None, "excluded_missing_in_dossier")
            continue
        ac += 1
        av += int(_match(k, f"FY {lbl}", exp, ua, cmaps[0], lre, dre, is_annual=True))

    fdt, fmo = (fyp[1], fyp[1].month) if fyp else (None, 12)
    lqv: bool | None = None
    if lq and fdt and lq[2] > fdt:
        qv = _first_defined(lq[0], ("revenue",))
        if qv is None:
            rec("latest_quarter_revenue", f"Q Revenue ({lq[3] or lq[1]})", None, "excluded_missing_in_dossier")
        else:
            lqv = _match(
                "latest_quarter_revenue",
                f"Q Revenue ({lq[3] or lq[1]})",
                qv,
                False,
                cmaps[1],
                _REV_RE,
                dre=_Q_REV_EXCLUDE_RE,
                cre=q_re or _ci(re.escape(lq[1])),
                sup=_has_quarter(doc.body, lq[2], lq[3], fmo, newer=True),
                is_annual=False,
            )

    ltv: bool | None = None
    if isinstance(ltm := doc.anatomy.get("ltm_summary"), Mapping) and (le := _iso(ltm.get("as_of")) or ((lq[1], lq[2]) if lq else None)) and (fdt is None or le[1] > fdt):
        lv = _first_defined(ltm, ("revenue",))
        if lv is None:
            rec("ltm_revenue", f"LTM Revenue ({le[0]})", None, "excluded_missing_in_dossier")
        else:
            ltv = _match(
                "ltm_revenue",
                f"LTM Revenue ({le[0]})",
                lv,
                False,
                cmaps[2],
                _REV_RE,
                dre=_LTM_REV_EXCLUDE_RE,
                cre=_LTM_RE,
                sup=_has_quarter(doc.body, le[1], "", fmo, newer=True),
                is_annual=False,
            )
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
            fs.append(
                _issue(
                    "ERROR",
                    "SOURCES_SECTION_MISSING",
                    "Sources",
                    f"Report uses {len(referenced_first_line)} numbered inline citation(s) without a trailing '## Sources' section.",
                    first_ln,
                    first_ev,
                )
            )
        else:
            if not defined:
                fs.append(
                    _issue(
                        "ERROR",
                        "SOURCES_SECTION_EMPTY",
                        "Sources",
                        "'## Sources' section contains no numbered source entries ([1], [2], ...).",
                        doc.sources_span[0],
                    )
                )
            for cid in sorted(referenced_first_line):
                if cid not in defined:
                    dangling.append(cid)
                    ln, ev = referenced_first_line[cid]
                    fs.append(
                        _issue(
                            "ERROR",
                            "CITATION_DANGLING_NUMBER",
                            doc.sec(ln),
                            f"Inline citation [{cid}] has no matching entry in '## Sources'.",
                            ln,
                            ev,
                        )
                    )
            if len(referenced_first_line) >= 3 and verbose_leftovers:
                for ln, raw_cit, ev in verbose_leftovers[:3]:
                    fs.append(
                        _issue(
                            "WARN",
                            "CITATION_VERBOSE_LEFTOVER",
                            doc.sec(ln),
                            f"Long legacy verbose citation {raw_cit[:60]} remains in a numbered-citation report; convert to [N].",
                            ln,
                            ev,
                        )
                    )
    elif doc.sources_span is not None and not defined:
        fs.append(
            _issue(
                "WARN",
                "SOURCES_SECTION_EMPTY",
                "Sources",
                "'## Sources' section contains no numbered source entries ([1], [2], ...).",
                doc.sources_span[0],
            )
        )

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
        for sent in re.split(r"(?<=[.!?])\s+", cleaned):
            if not sent.strip():
                continue
            has_attrib = bool(_CAUSAL_ATTRIB_RE.search(sent))
            quant_count = len(_QUANT_RE.findall(_CIT_RE.sub(" ", sent)))
            if m := _UNATTRIBUTED_CAUSAL_SPEC_RE.search(sent):
                if not has_attrib:
                    fs.append(
                        _issue(
                            "WARN",
                            "CAUSAL_INFERENCE_UNATTRIBUTED",
                            doc.sec(ln),
                            f"Unsupported historical causal inference '{m.group(0)}'; attribute to a filing speaker or state alternative explanations.",
                            ln,
                            s[:180],
                        )
                    )
                    break
            if (bm := _METRIC_BECAUSE_RE.search(sent)) and not has_attrib and quant_count < 2:
                fs.append(
                    _issue(
                        "WARN",
                        "CAUSAL_INFERENCE_UNATTRIBUTED",
                        doc.sec(ln),
                        f"Unattributed causal claim '{bm.group(0)}'; cite management/filing attribution or >=2 quantitative decomposition terms.",
                        ln,
                        s[:180],
                    )
                )
                break
            if (pm := _PRIMARY_DRIVER_RE.search(sent)) and not has_attrib and quant_count < 2:
                fs.append(
                    _issue(
                        "WARN",
                        "CAUSAL_INFERENCE_UNATTRIBUTED",
                        doc.sec(ln),
                        f"Unquantified primary-driver claim '{pm.group(0)}'; supply >=2 quantitative breakdown terms or explicit filing attribution.",
                        ln,
                        s[:180],
                    )
                )
                break
    return fs, len(fs)


def _norm_ws(text: str) -> str:
    return " ".join(text.lower().split())


def _load_local_evidence_corpus(base_dir: Path | None) -> list[str]:
    if base_dir is None or not base_dir.is_dir():
        return []
    files: list[Path] = []
    slices_dir = base_dir / "evidence" / "slices"
    if slices_dir.is_dir():
        files.extend(sorted(p for p in slices_dir.glob("*.txt") if p.is_file()))
    for name in ("financial_anatomy_tables.md", "collection_brief.md", "company_anatomy.json"):
        p = base_dir / name
        if p.is_file():
            files.append(p)
    corpus: list[str] = []
    for p in files:
        try:
            corpus.append(_norm_ws(p.read_text(encoding="utf-8", errors="ignore")))
        except OSError:
            continue
    return corpus


def _claim_in_report(claim_text: str, report_body_norm: str) -> bool:
    norm_claim = _norm_ws(claim_text)
    if not norm_claim:
        return False
    if norm_claim in report_body_norm:
        return True
    body_no_commas = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", report_body_norm)
    raw_nums = re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?%?", claim_text)
    meas_nums = []
    for rn in raw_nums:
        clean_n = rn.replace(",", "")
        if re.fullmatch(r"20\d\d", clean_n):
            continue
        meas_nums.append(clean_n)
    if meas_nums:
        hits = 0
        for mn in meas_nums:
            variants = {mn}
            if "." in mn and not mn.endswith("%"):
                trimmed = mn.rstrip("0").rstrip(".")
                if trimmed:
                    variants.add(trimmed)
            elif "." in mn and mn.endswith("%"):
                trimmed = mn[:-1].rstrip("0").rstrip(".")
                if trimmed:
                    variants.add(trimmed + "%")
            if any(re.search(rf"(?<!\d){re.escape(v)}(?!\d)", body_no_commas) for v in variants):
                hits += 1
        if hits / len(meas_nums) < 0.75:
            return False
    words = [w for w in re.findall(r"[a-z]{4,}", norm_claim) if w not in _CLAIM_STOPWORDS]
    if words:
        word_hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}\b", report_body_norm))
        if word_hits / len(words) < 0.5:
            return False
    return bool(meas_nums or words)


def _check_evidence_map(
    evidence_map: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None,
    defined_source_ids: Sequence[int],
    *,
    doc: _Doc,
    base_dir: Path | None = None,
) -> tuple[list[AuditFinding], dict[str, Any]]:
    if evidence_map is None:
        return [], {
            "evidence_map_provided": False,
            "evidence_map_completeness": "not_provided",
            "evidence_map_claims_total": 0,
            "evidence_passages_located": 0,
            "evidence_claims_in_report": 0,
            "by_class": {},
            "semantic_source_verification": "not_performed_manual_review_required",
        }
    raw_claims = evidence_map.get("claims") if isinstance(evidence_map, Mapping) else evidence_map
    if not isinstance(raw_claims, Sequence) or isinstance(raw_claims, (str, bytes)):
        return [
            _issue("ERROR", "EVIDENCE_MAP_INVALID", "Evidence Map", "Evidence map must be a list of claim objects or contain a 'claims' list.")
        ], {
            "evidence_map_provided": True,
            "evidence_map_completeness": "incomplete",
            "evidence_map_claims_total": 0,
            "evidence_passages_located": 0,
            "evidence_claims_in_report": 0,
            "by_class": {},
            "semantic_source_verification": "passages_not_located_review_required",
        }
    if len(raw_claims) == 0:
        return [
            _issue("ERROR", "EVIDENCE_MAP_EMPTY", "Evidence Map", "Evidence map contains 0 claims; provide mapped material claims.")
        ], {
            "evidence_map_provided": True,
            "evidence_map_completeness": "empty",
            "evidence_map_claims_total": 0,
            "evidence_passages_located": 0,
            "evidence_claims_in_report": 0,
            "by_class": {},
            "semantic_source_verification": "passages_not_located_review_required",
        }

    fs: list[AuditFinding] = []
    by_class: dict[str, int] = {}
    defined_set = set(defined_source_ids)
    has_sources_sec = doc.sources_span is not None
    if not has_sources_sec:
        fs.append(
            _issue(
                "ERROR",
                "EVIDENCE_MAP_SOURCES_MISSING",
                "Evidence Map",
                "Evidence map cannot validate source_ref entries because report omits a '## Sources' section.",
            )
        )

    corpus = _load_local_evidence_corpus(base_dir)
    resolved_base = base_dir.resolve() if base_dir is not None else None
    passage_file_cache: dict[Path, str] = {}
    report_body_norm = _norm_ws("\n".join(line for ln, line in doc.body if not doc.in_sources(ln)))

    passages_located = 0
    claims_in_report = 0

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
        claim_text = str(entry.get("claim_text") or "").strip()
        doc_loc = str(entry.get("document_location") or "").strip()
        passage = str(entry.get("supporting_passage") or "").strip()
        for req_name, req_val in (("claim_text", claim_text), ("document_location", doc_loc), ("supporting_passage", passage)):
            if not req_val:
                fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim {cid} is missing required field '{req_name}'."))
        sref = entry.get("source_ref")
        sref_str = "" if sref is None else str(sref).strip().strip("[]")
        if not sref_str:
            fs.append(_issue("ERROR", "EVIDENCE_MAP_INCOMPLETE", "Evidence Map", f"Claim {cid} is missing required field 'source_ref'."))
        elif has_sources_sec:
            if not sref_str.isdigit() or int(sref_str) not in defined_set:
                fs.append(
                    _issue(
                        "ERROR",
                        "EVIDENCE_MAP_DANGLING_SOURCE",
                        "Evidence Map",
                        f"Claim {cid} references source_ref [{sref}] absent from '## Sources'.",
                    )
                )
        if eclass == "historical_causal_inference" and not str(entry.get("alternative_explanations") or "").strip():
            fs.append(
                _issue(
                    "ERROR",
                    "EVIDENCE_MAP_CAUSAL_ALTERNATIVES_MISSING",
                    "Evidence Map",
                    f"Causal-inference claim {cid} must record 'alternative_explanations'.",
                )
            )

        located = False
        if passage:
            norm_p = _norm_ws(passage)
            extra_texts: list[str] = []
            if (pf_raw := str(entry.get("passage_file") or "").strip()) and resolved_base is not None:
                cand_pf = (resolved_base / Path(pf_raw)).resolve()
                if cand_pf.is_relative_to(resolved_base) and cand_pf.is_file():
                    if cand_pf not in passage_file_cache:
                        try:
                            passage_file_cache[cand_pf] = _norm_ws(cand_pf.read_text(encoding="utf-8", errors="ignore"))
                        except OSError:
                            passage_file_cache[cand_pf] = ""
                    if passage_file_cache[cand_pf]:
                        extra_texts.append(passage_file_cache[cand_pf])
            located = any(norm_p in blob for blob in (*extra_texts, *corpus))
            if located:
                passages_located += 1
            elif base_dir is not None or corpus:
                fs.append(
                    _issue(
                        "WARN",
                        "EVIDENCE_MAP_PASSAGE_NOT_LOCATED",
                        "Evidence Map",
                        f"Claim {cid} supporting_passage was not located in local evidence corpus.",
                        ev=passage[:180],
                    )
                )

        if claim_text:
            if _claim_in_report(claim_text, report_body_norm):
                claims_in_report += 1
            else:
                fs.append(
                    _issue(
                        "WARN",
                        "EVIDENCE_MAP_CLAIM_NOT_IN_REPORT",
                        "Evidence Map",
                        f"Claim {cid} key tokens/numbers were not found in the report body.",
                        ev=claim_text[:180],
                    )
                )

    ev_errors = sum(1 for f in fs if f.severity == "ERROR")
    total = len(raw_claims)
    completeness = "complete" if ev_errors == 0 else "incomplete"
    semantic = (
        "passages_located_manual_judgment_required"
        if (total > 0 and ev_errors == 0 and passages_located == total and claims_in_report == total)
        else "passages_not_located_review_required"
    )
    return fs, {
        "evidence_map_provided": True,
        "evidence_map_completeness": completeness,
        "evidence_map_claims_total": total,
        "evidence_passages_located": passages_located,
        "evidence_claims_in_report": claims_in_report,
        "by_class": by_class,
        "semantic_source_verification": semantic,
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


def _check_template_sections(doc: _Doc) -> tuple[list[AuditFinding], dict[str, bool]]:
    ts = [t for _, t, _ in doc.headings]
    has_timeline = any(_TIMELINE_HDR_RE.search(t) for t in ts)
    has_otc = any(_OTC_HDR_RE.search(t) for t in ts)
    has_assump_reg = any(_ASSUMP_REG_HDR_RE.search(t) for t in ts)

    fs: list[AuditFinding] = []
    rt = doc.anatomy.get("roic_tree")
    has_roic_assumptions = isinstance(rt, Mapping) and isinstance(rt.get("assumptions"), Mapping) and bool(rt.get("assumptions"))
    if has_roic_assumptions and not has_assump_reg:
        ln = doc.pillars[3][1] if 3 in doc.pillars else None
        fs.append(
            _issue(
                "WARN",
                "ASSUMPTIONS_REGISTER_MISSING",
                "Pillar 3",
                "Anatomy includes roic_tree.assumptions, but report omits an 'Assumptions and adjustments register' section.",
                ln,
            )
        )
    if not has_timeline:
        fs.append(
            _issue(
                "INFO",
                "TIMELINE_SECTION_MISSING",
                "Executive Anatomy Card",
                "Report omits optional 'Five-year business timeline' section.",
            )
        )
    if not has_otc:
        fs.append(
            _issue(
                "INFO",
                "ORDER_TO_CASH_MISSING",
                "Pillar 2",
                "Report omits optional 'Order-to-cash walkthrough' section.",
            )
        )
    return fs, {
        "has_business_timeline": has_timeline,
        "has_order_to_cash": has_otc,
        "has_assumptions_register": has_assump_reg,
    }


def _check_integrity_table_mismatch(doc: _Doc, zd_count: int, unresolved_ties: int) -> list[AuditFinding]:
    fs: list[AuditFinding] = []
    in_integrity_sec = False
    in_integrity_tbl = False
    for ln, line in doc.body:
        if doc.in_sources(ln):
            continue
        if hm := _HDR_RE.match(line):
            in_integrity_sec = bool(_ci(r"\b(?:data\s+integrity|evidence\s+quality)\b").search(hm.group(2)))
            in_integrity_tbl = False
            continue
        s = line.strip()
        is_t = s.startswith("|") and "|" in s[1:]
        if not is_t:
            in_integrity_tbl = False
            continue
        cs = [c.strip() for c in s.strip("|").split("|")]
        if _re(r"^[\|\s:\-]+$").match(s):
            continue
        if not in_integrity_tbl:
            if in_integrity_sec or (cs and _ci(r"\b(?:data\s+quality|evidence\s+quality|integrity\s+indicator)\b").search(cs[0])):
                in_integrity_tbl = True
                continue
        if not in_integrity_tbl or len(cs) < 2:
            continue
        c0 = cs[0].replace("*", "").replace("`", "").strip()
        c1 = cs[1].replace("*", "").replace("`", "").strip()
        claimed: int | None = None
        if m := re.match(r"^\s*(\d+)\b", c1):
            claimed = int(m.group(1))
        elif re.match(r"^\s*none\b", c1, re.I):
            claimed = 0
        if claimed is None:
            continue
        if _ci(r"\bzone[\s-]?d\b").search(c0) and _ci(r"\b(?:violation|forecast|valuation)\b").search(c0):
            if claimed == 0 and zd_count > 0:
                fs.append(
                    _issue(
                        "ERROR",
                        "INTEGRITY_TABLE_MISMATCH",
                        doc.sec(ln),
                        f"Data integrity table claims 0 Zone-D violations, but auditor detected {zd_count}.",
                        ln,
                        s[:180],
                    )
                )
        elif _ci(r"\bunresolved\b").search(c0) and _ci(r"\b(?:tie-?out|discrepanc|missing)\b").search(c0):
            if claimed == 0 and unresolved_ties > 0:
                fs.append(
                    _issue(
                        "ERROR",
                        "INTEGRITY_TABLE_MISMATCH",
                        doc.sec(ln),
                        f"Data integrity table claims 0 unresolved tie-outs, but auditor detected {unresolved_ties}.",
                        ln,
                        s[:180],
                    )
                )
    return fs


def render_data_integrity_markdown(res: AuditResult) -> str:
    di = res.data_integrity_summary
    verified = di.get("dossier_tieouts_verified", 0)
    checked = di.get("dossier_tieouts_checked", 0)
    excluded = di.get("dossier_tieouts_excluded", 0)
    unresolved = di.get("unresolved_tieout_discrepancies", 0)
    contradictory = di.get("dossier_tieouts_contradictory", 0)
    missing = di.get("dossier_tieouts_missing", 0)
    qc = di.get("quant_paragraphs_with_citation", 0)
    qt = di.get("quant_paragraphs_total", 0)
    assump = di.get("assumption_dependent_items", 0)
    causal = di.get("unsupported_causal_flags", 0)
    zd = di.get("zone_d_violations", 0)
    ev_comp = di.get("evidence_map_completeness", "not_provided")
    ev_loc = di.get("evidence_passages_located", 0)
    ev_in_rep = di.get("evidence_claims_in_report", 0)
    ev_tot = di.get("evidence_map_claims_total", 0)
    ev_cov = di.get("evidence_coverage_ratio", f"{ev_in_rep}/{qt}")
    sem = di.get("semantic_source_verification", "not_performed_manual_review_required")
    lines = [
        "### Data integrity and evidence quality statement",
        "",
        "| Data quality indicator | Observed result |",
        "| :--- | :--- |",
        f"| Audit status | `{res.audit_status}` (`{res.error_count}` errors, `{res.warn_count}` warnings) |",
        f"| Dossier tie-outs verified (rounding-aware) | `{verified}/{checked}` checked headline metrics tied to `company_anatomy.json` (`{excluded}` excluded as missing in dossier) |",
        f"| Unresolved tie-out discrepancies or missing | `{unresolved}` (`{contradictory}` contradictory/mismatch, `{missing}` missing; `0` required for clean pass) |",
        f"| Quantitative paragraphs with inline citation | `{qc}/{qt}` paragraphs carry numbered `[N]` links to `## Sources` |",
        f"| Assumption-dependent calculations | `{assump}` items (see Assumptions and Adjustments Register) |",
        f"| Unsupported causal-inference flags | `{causal}` |",
        f"| Zone-D forecast or valuation violations | `{zd}` |",
        f"| Evidence map completeness and passage checks | `{ev_comp}` (`{ev_loc}/{ev_tot}` passages located locally; `{ev_in_rep}/{ev_tot}` claims in report; ratio `{ev_cov}`) |",
        f"| Semantic source verification | `{sem}` |",
        "",
    ]
    return "\n".join(lines)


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
    contradictory_ties = sum(1 for t in ties if t.get("status") in ("contradictory", "mismatch_error"))
    excluded_ties = sum(1 for t in ties if t.get("status") == "excluded_missing_in_dossier")
    cited_ties = sum(1 for t in ties if t.get("status") == "verified" and t.get("citation_present"))
    return fs, ties, {
        "audit_scope": "format_and_dossier_tieout_only",
        "citation_presence_checked": True,
        "semantic_source_verification": "not_performed_manual_review_required",
        "total_citations": tot,
        "pillars_with_citations": len(doc.pillars) - mp,
        "quant_paragraphs_total": qc + qu,
        "quant_paragraphs_cited": qc,
        "uncited_quant_paragraphs": qu,
        "annual_facts_verified": av,
        "annual_facts_checked": ac,
        "tieouts_missing": missing_ties,
        "tieouts_contradictory": contradictory_ties,
        "tieouts_excluded": excluded_ties,
        "tieouts_with_citation": cited_ties,
        "latest_quarter_verified": lqv,
        "ltm_verified": ltv,
        "provenance_links_available": len(prov) if isinstance(prov, Mapping) else 0,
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
    fs: list[AuditFinding] = []
    _, fyp, _ = periods
    fy_dt = fyp[1] if fyp else None

    drifts = doc.anatomy.get("drift_events") or []
    eb_drifts = [d for d in drifts if isinstance(d, Mapping) and d.get("drift_type") == "ebit_basis_divergence"]
    if eb_drifts:
        p3_p8 = "\n".join(doc.pillars[n][3] for n in (3, 8) if n in doc.pillars)
        if not re.search(r"\b(?:fvtpl|fair[\s-]value|ex[\s-]fv|basis|non[\s-]operating|operating profit as reported|reconcil)\b", p3_p8, re.I):
            ln = doc.pillars[3][1] if 3 in doc.pillars else (doc.pillars[8][1] if 8 in doc.pillars else None)
            fs.append(_issue("WARN", "EBIT_BASIS_UNRECONCILED", "Pillar 3 / Pillar 8", f"Anatomy flagged {len(eb_drifts)} EBIT basis divergence event(s), but Pillars 3 and 8 omit explicit EBIT-basis reconciliation.", ln))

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

    fr = doc.anatomy.get("financial_ratios")
    if isinstance(fr, Mapping) and fr.get("latest_is_interim") and 8 in doc.pillars:
        lat = fr.get("latest") if isinstance(fr.get("latest"), Mapping) else {}
        bs_dt = str(lat.get("bs_as_of") or "").strip()
        p8 = doc.pillars[8][3]
        if not (re.search(r"\b(?:ltm|ttm)\b", p8, re.I) or (bs_dt and bs_dt[:10] in p8)):
            fs.append(_issue("WARN", "INTERIM_FIRST_RATIO_GAP", "Pillar 8", f"Financial ratios include interim/LTM period ({lat.get('fy_label') or 'LTM'}), but Pillar 8 omits LTM/interim ratio analysis.", doc.pillars[8][1]))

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

    if isinstance(fr, Mapping) and isinstance(td := fr.get("trend_diagnostics"), Mapping) and (td.get("operating_trends") or td.get("ratio_trends")):
        if 3 in doc.pillars and not _TREND_EVAL_KW_RE.search(doc.pillars[3][3]):
            fs.append(_issue("WARN", "TREND_DIAGNOSIS_MISSING", "Pillar 3", "Anatomy includes trend_diagnostics, but Pillar 3 omits causal trend evaluation and driver attribution.", doc.pillars[3][1]))
        if 8 in doc.pillars:
            p8 = doc.pillars[8][3]
            if not (_WATCHPOINT_KW_RE.search(p8) and _WATCHPOINT_NUM_RE.search(p8)):
                fs.append(_issue("WARN", "DIAGNOSTIC_WATCHPOINTS_MISSING", "Pillar 8", "Anatomy includes trend_diagnostics, but Pillar 8 omits Zone-C CEO/CFO watchpoints with concrete numeric trigger thresholds.", doc.pillars[8][1]))

    for ln, line in doc.body:
        s = line.strip()
        if s and not doc.in_sources(ln) and not _SCOPE_DISC_RE.search(s) and (m := _SOFT_FORECAST_RE.search(s)):
            fs.append(_issue("WARN", "SOFT_FORECAST_PHRASING", doc.sec(ln), f"Soft predictive phrasing '{m.group(0)}'; rewrite as a neutral two-way Zone-C monitoring trigger.", ln, s[:180]))
    return fs


def _strip_semantic_tags(text: str) -> str:
    return _SEMANTIC_TAG_RE.sub(lambda m: m.group(1).strip(), text)


def audit_report_markdown(
    markdown_text: str,
    *,
    anatomy: CompanyAnatomy | Mapping[str, Any] | None = None,
    coverage: Sequence[SourceCoverage | Mapping[str, Any]] | None = None,
    evidence_map: Sequence[Mapping[str, Any]] | Mapping[str, Any] | None = None,
    base_dir: Path | str | None = None,
    require_charts: bool = False,
) -> AuditResult:
    """Run deterministic structure, Zone-D, citation-presence, numeric tie-out, causal-discipline, chart, and blind-spot gates."""
    lines, body, bad_tags, in_f, fch = [], [], [], False, ""
    for ln, raw_line in enumerate(markdown_text.splitlines(), 1):
        if m := _FENCE_RE.match(raw_line):
            c = m.group(1)[0]
            in_f, fch = (True, c) if not in_f else ((False, "") if c == fch else (True, fch))
            lines.append(raw_line)
        elif not in_f:
            plain_line = _strip_semantic_tags(raw_line)
            if _MALFORMED_SEMANTIC_TAG_RE.search(_INLINE_CODE_STRIP_RE.sub(" ", plain_line)):
                bad_tags.append((ln, raw_line.strip()[:180]))
            lines.append(plain_line)
            body.append((ln, plain_line))
        else:
            lines.append(raw_line)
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
        lines,
        body,
        hdrs,
        pillars,
        [(m.group("alt").strip(), m.group("path").strip(), ln, t.strip()[:180]) for ln, t in body for m in _IMG_RE.finditer(t)],
        _dump(anatomy),
        sources_span=sources_span,
    )
    resolved_base = Path(base_dir) if base_dir is not None else None
    periods = _latest_periods(doc.anatomy)
    _, fyp, lq = periods
    st_f, checked = _check_structure(doc)
    zd_f, dirty = _check_zone_d(doc)
    ais_f, ties, ais_s = _check_ais_attribution(doc, periods)
    def_src_ids = ais_s.pop("defined_source_ids", [])
    ev_f, ev_meta = _check_evidence_map(evidence_map, def_src_ids, doc=doc, base_dir=resolved_base)
    cs_f, causal_flags = _check_causal_inference(doc)
    fr_f = (
        []
        if (lq is None or fyp is None or lq[1] <= fyp[0] or _has_quarter(doc.body, lq[2], lq[3], fyp[1].month, iso_s=lq[1]))
        else [_issue("ERROR", "QUARTERLY_FRESHNESS_MISSING", "Quarterly Freshness", f"Omits interim newer than FY ({fyp[0]}); anatomy has {lq[3] or lq[1]} ({lq[1]}).")]
    )
    ch_f, emb = _check_charts(doc, resolved_base, dirty, require_charts)
    bs_f, miss = _check_blind_spots(doc, coverage)
    bd_f = _check_balance_sheet_depth(doc)
    inv_f = _check_accounting_invariants(doc, periods)
    sec_f, sec_flags = _check_template_sections(doc)

    checked_ties = [t for t in ties if t.get("status") != "excluded_missing_in_dossier"]
    verified_ties = sum(1 for t in checked_ties if t.get("status") == "verified")
    excluded_ties = len(ties) - len(checked_ties)
    missing_ties = sum(1 for t in checked_ties if t.get("status") == "not_found")
    contradictory_ties = sum(1 for t in checked_ties if t.get("status") in ("contradictory", "mismatch_error"))
    unresolved_ties = missing_ties + contradictory_ties

    tag_f = [
        _issue("WARN", "MALFORMED_COLOR_TAG", doc.sec(ln, "Formatting"), "Unclosed or malformed semantic color tag; use {{good:...}} or {{bad:...}}.", ln, ev)
        for ln, ev in bad_tags
    ]
    tbl_f = _check_integrity_table_mismatch(doc, len(zd_f), unresolved_ties)
    fs = [*st_f, *zd_f, *ais_f, *ev_f, *cs_f, *fr_f, *ch_f, *bs_f, *bd_f, *inv_f, *sec_f, *tbl_f, *tag_f]
    errs = sum(1 for f in fs if f.severity == "ERROR")
    warns = sum(1 for f in fs if f.severity == "WARN")

    ais_s["semantic_source_verification"] = ev_meta["semantic_source_verification"]
    ais_s["unsupported_causal_flags"] = causal_flags
    ais_s.update(sec_flags)

    quant_total = ais_s.get("quant_paragraphs_total", 0)
    integrity = {
        "dossier_tieouts_verified": verified_ties,
        "dossier_tieouts_checked": len(checked_ties),
        "dossier_tieouts_missing": missing_ties,
        "dossier_tieouts_contradictory": contradictory_ties,
        "dossier_tieouts_excluded": excluded_ties,
        "unresolved_tieout_discrepancies": unresolved_ties,
        "quant_paragraphs_with_citation": ais_s.get("quant_paragraphs_cited", 0),
        "quant_paragraphs_total": quant_total,
        "assumption_dependent_items": _count_assumption_items(doc.anatomy),
        "unsupported_causal_flags": causal_flags,
        "zone_d_violations": len(zd_f),
        "evidence_map_provided": ev_meta["evidence_map_provided"],
        "evidence_map_completeness": ev_meta["evidence_map_completeness"],
        "evidence_passages_located": ev_meta["evidence_passages_located"],
        "evidence_claims_in_report": ev_meta["evidence_claims_in_report"],
        "evidence_map_claims_total": ev_meta["evidence_map_claims_total"],
        "evidence_coverage_ratio": f"{ev_meta['evidence_claims_in_report']}/{quant_total}",
        "evidence_map_by_class": ev_meta["by_class"],
        "semantic_source_verification": ev_meta["semantic_source_verification"],
    }
    audit_status: Literal["PASS", "REVIEW_NEEDED", "FAIL"] = (
        "FAIL"
        if errs > 0
        else (
            "REVIEW_NEEDED"
            if (warns > 0 or integrity["semantic_source_verification"] != "passages_located_manual_judgment_required")
            else "PASS"
        )
    )
    return AuditResult(
        passed=(errs == 0),
        audit_status=audit_status,
        error_count=errs,
        warn_count=warns,
        checked_pillars=checked,
        numeric_tieouts=ties,
        ais_summary=ais_s,
        data_integrity_summary=integrity,
        missing_blind_spots=miss,
        embedded_charts=emb,
        artifact_hashes={},
        findings=fs,
    )
