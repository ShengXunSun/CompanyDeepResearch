from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import re, unicodedata
from typing import Any

S, R = str | None, dict[str, Any]
_LEGAL = frozenset("inc incorporated corp corporation ltd limited plc nv sa ag se co company holdings holding group llc lp kabushiki kaisha kk gmbh bv".split())
_CORP = frozenset("technologies technology communications systems international global financial bank pharma biotech industries solutions services motors electronics software cloud energy retail media payments usa us uk eu".split())
_CTRY = {"united states": "US", "usa": "US", "china": "CN", "prc": "CN", "hong kong": "HK", "united kingdom": "GB", "uk": "GB", "great britain": "GB", "japan": "JP", "canada": "CA", "germany": "DE", "france": "FR", "netherlands": "NL", "switzerland": "CH", "ireland": "IE"}
_ACR, _SEP = re.compile(r"(?<![a-z0-9])(?:[a-z]\.){2,}"), re.compile(r"[^a-z0-9]+")

@dataclass(frozen=True)
class EntityMatch:
    matched: bool
    score: float
    reasons: tuple[str, ...]

def _toks(s: S) -> list[str]:
    low = unicodedata.normalize("NFKC", s or "").lower().translate({39: None, 8217: None, 96: None})
    return [t for t in _SEP.split(_ACR.sub(lambda m: m.group(0).replace(".", ""), low)) if t]

def normalize_entity_name(name: S) -> list[str]:
    t = _toks(name)
    return [x for x in t if x not in _LEGAL] or t

def _nid(v: S, cik: bool = False) -> S:
    if not v: return None
    s = "".join(v.upper().split())
    return (d if (d := s.removeprefix("CIK").lstrip("0")).isdigit() else None) if cik else (s if len(s) >= 10 else None)

def _nc(v: S) -> S:
    s = " ".join((v or "").lower().split())
    return _CTRY.get(s, s.upper()) if s else None

def resolve_entity_match(
    target_name: str, candidate_name: str, *, target_lei: S = None, candidate_lei: S = None,
    target_cik: S = None, candidate_cik: S = None, target_country: S = None, candidate_country: S = None,
    target_city: S = None, candidate_city: S = None, threshold: float = 0.72,
) -> EntityMatch:
    if (tl := _nid(target_lei)) and tl == _nid(candidate_lei): return EntityMatch(True, 1.0, ("exact_lei",))
    if (tc := _nid(target_cik, True)) and tc == _nid(candidate_cik, True): return EntityMatch(True, 1.0, ("exact_cik",))
    tt, craw, ct = normalize_entity_name(target_name), _toks(candidate_name), normalize_entity_name(candidate_name)
    if not tt or not ct: return EntityMatch(False, 0.0, ("empty",))
    ts, cs = set(tt), set(ct)
    k = len(ts & cs)
    if tt == ct: base, r = 0.92, "exact_seq"
    elif ts == cs: base, r = 0.88, "exact_set"
    elif ts <= cs: base, r = 0.82 - 0.16 * (1 - k / len(ct)) - 0.05 * max(0, len(ct) - k - 2), "subset"
    elif cs <= ts: base, r = 0.78 * k / len(tt), "rev_subset"
    elif k: base, r = 1.52 * k / (len(ts) + len(cs)), "partial"
    else: base, r = 0.0, "no_overlap"
    sc, rs, rset = base, [r], set(craw)
    leg = bool(rset & _LEGAL)
    if ("/" in candidate_name and not leg) or (not (leg or rset & _CORP) and ts != cs and 2 <= len(craw) <= 4 and all(x.isalpha() for x in craw)): sc -= 0.35; rs.append("person_penalty")
    if (t2 := _nc(target_country)) and (c2 := _nc(candidate_country)):
        if t2 == c2 and base > 0: sc += 0.08; rs.append("country_match")
        elif t2 != c2 and not leg: sc -= 0.25; rs.append("country_conflict")
    if base > 0 and (tc3 := " ".join(_toks(target_city))) and tc3 == " ".join(_toks(candidate_city)): sc += 0.08; rs.append("city_match")
    s = round(max(0.0, min(1.0, sc)), 4)
    return EntityMatch(s >= threshold, s, tuple(rs))

def filter_registry_records(records: Iterable[R], name_getter: Callable[[R], S], target_identity: Any, *, country_getter: Callable[[R], S] | None = None, city_getter: Callable[[R], S] | None = None, lei_getter: Callable[[R], S] | None = None, threshold: float = 0.72) -> tuple[list[R], list[R]]:
    g = lambda *ks: next((v for k in ks if (v := target_identity.get(k) if isinstance(target_identity, Mapping) else getattr(target_identity, k, None)) is not None), None)
    ap = lambda f, r: f(r) if f else None
    kw = dict(target_lei=g("lei"), target_cik=g("sec_cik", "cik"), target_country=g("country_raw", "country", "home_jurisdiction"), target_city=g("hq_city", "city"), threshold=threshold)
    tn, acc, rej = str(g("company_name", "name") or ""), [], []
    for r in records:
        c = str(name_getter(r) or "")
        m = resolve_entity_match(tn, c, candidate_lei=ap(lei_getter, r), candidate_country=ap(country_getter, r), candidate_city=ap(city_getter, r), **kw)
        if m.matched: acc.append(r)
        elif len(rej) < 25: rej.append({"candidate_name": c, "score": m.score, "reasons": list(m.reasons)})
    return acc, rej
