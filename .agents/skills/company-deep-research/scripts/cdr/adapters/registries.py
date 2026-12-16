"""Entity-resolved Tier-A registry adapters and Tier-B/C coverage builders."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date, timedelta
import os, re
from typing import Any
from urllib.parse import quote, urlparse

from ..blueprints import resolve_active_enrichers
from ..entity_resolution import _LEGAL, filter_registry_records, normalize_entity_name
from ..io_utils import DiskCache, HttpClient, RateLimiter, USPTO_ODP_LOCK, redact_secrets, safe_float, utc_now_iso
from ..model import FetchTier

D = dict[str, Any]
_UA = "CompanyDeepResearch/2.5"
_STOP = frozenset("the a an in on at for of to with by from and or vs v into about after before is are was were be has have had will can announces launches reports releases sues settles agrees pays files cuts raises hires acquires ships updates beats misses warns how why ask show hn using guide api sdk gpu cpu driver cloud ai llm app q1 q2 q3 q4 fy revenue earnings stock shares ceo cfo sec doj ftc fda eu uk us".split())
_PRE = _STOP | frozenset("justice department federal court judge antitrust probe case suit settlement order ruling indictment charges complaint report news blog release".split())
_WRE, _VS = re.compile(r"[A-Za-z0-9][A-Za-z0-9&'.-]*"), re.compile(r"\s+(?:v\.?|vs\.?|versus)\s+", re.I)
_m = lambda x: x if isinstance(x, Mapping) else {}
_ms = lambda xs: [x for x in (xs or []) if isinstance(x, Mapping)]


@dataclass(frozen=True)
class RegistrySpec:
    source_id: str; label: str; tier: FetchTier; env_var: str | None = None; url: str | None = None


@dataclass
class _Ctx:
    identity: Any; blueprint: Any; http: HttpClient; cache: DiskCache | None; hints: D
    caps: dict[str, int] = field(default_factory=lambda: {"courtlistener": 5})
    def get(self, *ks):
        for k in ks:
            if (v := self.hints.get(k)) not in (None, ""): return v
            if (v := self.identity.get(k) if isinstance(self.identity, Mapping) else getattr(self.identity, k, None)) not in (None, ""): return v
    ticker = property(lambda s: str(s.get("ticker") or "").upper())
    name = property(lambda s: str(s.get("company_name", "name") or s.ticker))
    domain = property(lambda s: urlparse(r if "://" in r else f"https://{r}").netloc.lower().removeprefix("www.") or None if (r := str(s.get("website") or "").strip()) else None)
    def cached(self, k, fn):
        if self.cache is not None and (h := self.cache.get_json(k)) is not None: return h, None
        d, e = fn()
        if e is None and d is not None and self.cache is not None: self.cache.set_json(k, d)
        return d, e
    def jget(self, k, u, **kw): return self.cached(k, lambda: self.http.get_json(u, **kw))
    def jmap(self, k, u, **kw): d, e = self.jget(k, u, **kw); return (d, None) if not e and isinstance(d, Mapping) else (None, e or "bad JSON")


def _slugs(c, hk):
    o = [str(h).strip().lower()] if (h := c.get(hk)) else []
    if c.domain and (r := c.domain.split(".")[0]): o.append(r)
    if t := normalize_entity_name(c.name): o.extend([t[0], "".join(t[:2]), "-".join(t[:2])] if len(t) > 1 else [t[0]])
    return list(dict.fromkeys(s for s in o if s))


def _party(case, tgt):
    ps = [p.strip(" ,;") for p in _VS.split((case or "").strip()) if p.strip(" ,;")]
    return ps[0] if len(ps) == 1 else (max(ps, key=lambda p: (len(set(normalize_entity_name(tgt)) & set(normalize_entity_name(p))), -len(p))) if ps else "")


def _headline(txt, tgt):
    raw, core = (txt or "").strip(), normalize_entity_name(tgt)
    if not raw or not core: return raw[:80]
    ws, n = _WRE.findall(raw), len(core); ls = [w.lower().strip(".'") for w in ws]
    i = next((j for j in range(len(ls) - n + 1) if ls[j : j + n] == core), None)
    if i is None: i, n = next((j for j, w in enumerate(ls) if w == core[0]), None), 1
    if i is None: return raw[:80]
    s, e = i, i + n
    if s > 0 and ws[s - 1][0].isupper() and ls[s - 1] not in _PRE and ls[s - 1].isalpha(): s -= 1
    if e < len(ws) and (ls[e] in _LEGAL or (ls[e] not in _STOP and not ls[e].isdigit())): e += 1
    return " ".join(ws[s:e])


def _cd(s, l, t, st, n=0, ev=None, d="", u=None, now=None):
    return {
        "source_id": s,
        "label": l,
        "tier": t,
        "state": st,
        "records_count": n,
        "env_var": ev,
        "detail": redact_secrets(d),
        "url": redact_secrets(u) if u else None,
        "fetched_at": now or utc_now_iso(),
    }
def _cov(sp, st, n=0, det="", u=None): return _cd(sp.source_id, sp.label, sp.tier, st, n, sp.env_var, det, u or sp.url)
def _err(sp, msg, u=None): return None, _cov(sp, "error", 0, redact_secrets(msg), redact_secrets(u) if u else None), None
def _prov(sid, u, ex=""):
    pid = f"prov:reg:{sid}"
    return pid, {
        "prov_id": pid,
        "source_type": "registry_api",
        "source_id": sid,
        "source_url": redact_secrets(u) if u else None,
        "excerpt": redact_secrets(ex)[:150] or None,
    }
def _sig(sp, recs, rn=0, rs=None, sm="", pid=None): return {"source_id": sp.source_id, "matched_count": len(recs), "rejected_count": max(0, rn), "min_confidence": 0.72, "summary": sm or f"{len(recs)} verified ({rn} rej)", "records": recs, "rejected_samples": (rs or [])[:5], "prov_id": pid}
def _ok(sp, rec, u, sm, n=1, rn=0, rs=None, ex=""): pid, pr = _prov(sp.source_id, u, ex or sm); return _sig(sp, [rec], rn, rs, sm, pid), _cov(sp, "fetched", n, sm, u), pr
def _no(sp, sm, det, u=None, rn=0, rs=None): return _sig(sp, [], rn, rs, sm), _cov(sp, "partial", 0, det, u), None
def _flt(rows, nf, c, **kw): its = list(rows); acc, rej = filter_registry_records(its, nf, c.identity, **kw); return acc, max(0, len(its) - len(acc)), rej[:5]


def _fin(sp, u, rows, c, *, nf=None, cf=None, noun="records", lim=15, empty="fetched", smf=None, **fkw):
    raw = [dict(r) for r in _ms(rows)]
    acc, rn, rs = _flt(raw, nf, c, **fkw) if nf else (raw, 0, [])
    recs = [cf(r) for r in acc[:lim]] if cf else acc[:lim]
    sm = smf(recs, rn) if smf else (f"{len(recs)} {noun}" + (f" ({rn} rej)" if nf else ""))
    pid, pr = _prov(sp.source_id, u, f"{sp.label}: {sm}"); st = "fetched" if recs else empty
    return _sig(sp, recs, rn, rs, sm, pid), _cov(sp, st, len(recs), sm, u), pr if (recs or st == "fetched") else None


def _dig(o, p):
    for k in p.split("."):
        if isinstance(o, Mapping): o = o.get(k)
        elif isinstance(o, list) and k.isdigit() and int(k) < len(o): o = o[int(k)]
        else: return None
    return o


def _xrows(d, p):
    if p == "$list": return d if isinstance(d, list) else list(_m(d).get("data") or [])
    if p == "studies":
        return [{"nct_id": _dig(ps, "identificationModule.nctId"), "title": _dig(ps, "identificationModule.briefTitle"), "status": _dig(ps, "statusModule.overallStatus"), "phases": _dig(ps, "designModule.phases") or [], "sponsor": _dig(ps, "sponsorCollaboratorsModule.leadSponsor.name")} for s in _ms(_m(d).get("studies")) if (ps := _m(s.get("protocolSection"))) is not None]
    ps = p.split(":", 1); rs = next((v for q in ps[0].split("|") if isinstance(v := _dig(d, q), list)), [])
    return [dict(_m(r.get(ps[1])) or r) for r in _ms(rs)] if len(ps) == 2 else rs


def _nfn(ns, c):
    if ns.startswith("h:"): return lambda r: str(r.get("entity_name") or "") or _headline(r.get(ns[2:]), c.name)
    if ns.startswith("p:"): return lambda r: str(r.get("party_name") or "") or _party(r.get(ns[2:]), c.name)
    ks = ns.split("|")
    return lambda r: next((str(v) for k in ks if (v := (_dig(r, k) if "." in k else r.get(k))) not in (None, "")), "")


def _pfn(ps):
    if not ps: return None
    pairs = [tuple(p.split("=", 1)) if "=" in p else (p, p) for p in ps.split()]
    return lambda r: {d: (str(r.get(s) or "")[:120] if d == "reason" else next((r.get(c) for c in s.split("|") if r.get(c) not in (None, "")), None)) for d, s in pairs}


def _simple(tmpl, rp, ns, ps, noun, lim, o):
    cf = _pfn(ps)
    def _h(sp, c, key=""):
        ok = os.environ.get("OPENFDA_API_KEY", "") if o.get("fda") else ""
        u = tmpl.format(q=quote(c.name), key=quote(key), fk=f"&api_key={quote(ok)}" if ok else "")
        pub = redact_secrets(u, extra_secrets=tuple(x for x in (key, ok) if x))
        kw = {"headers": {o["hdr"]: f"{o.get('hp', '')}{key}"}} if o.get("hdr") else {}
        def _req():
            if sp.source_id in c.caps:
                if c.caps[sp.source_id] <= 0: return None, f"{sp.source_id} cap"
                c.caps[sp.source_id] -= 1
            if o.get("post"): return c.http.request("POST", u, json=o["post"](c.name), **kw)
            if o.get("lock"):
                with USPTO_ODP_LOCK: return c.http.get_json(u, **kw)
            return c.http.get_json(u, **kw)
        d, e = c.cached(f"{sp.source_id}:{c.ticker}", _req)
        if e and o.get("ok404") and "HTTP 404" in e: rows = []
        elif e or d is None: return _err(sp, e or "err", pub)
        else:
            rows = _xrows(d, rp)
            if o.get("epa") and not rows and (qid := _dig(d, "Results.QueryID")):
                qd, qe = c.jmap(f"epa:{qid}", f"https://echodata.epa.gov/echo/echo_rest_services.get_qid?output=JSON&qid={quote(str(qid))}&responseset=25")
                if not qe: rows = list(_dig(qd, "Results.Facilities") or [])
        return _fin(sp, pub, rows, c, nf=_nfn(ns, c) if ns else None, cf=cf, noun=noun, lim=lim, smf=o.get("smf"), **({"city_getter": lambda r, f=o["city"]: r.get(f)} if o.get("city") else {}))
    return _h


def _ginfo(r):
    e = _m(_dig(r, "attributes.entity")); a = _m(e.get("legalAddress"))
    return {"lei": r.get("id") or _dig(r, "attributes.lei"), "name": _dig(e, "legalName.name") or "", "jurisdiction": e.get("jurisdiction") or a.get("country"), "city": a.get("city"), "status": str(e.get("status") or "").upper()}


def _f_gleif(sp, c):
    b, h = sp.url, c.get("lei")
    u = f"{b}/{quote(str(h))}" if h else f"{b}?filter[fulltext]={quote(c.name)}&page[size]=10"
    d, e = c.jmap(f"gleif:{h or c.ticker}", u)
    if e: return _err(sp, e, u)
    pl = d.get("data"); raw = [_ginfo(r) for r in _ms([pl] if isinstance(pl, Mapping) else pl)]
    acc, rn, rs = (raw, 0, []) if h else _flt(raw, lambda r: r.get("name"), c, country_getter=lambda r: r.get("jurisdiction"), city_getter=lambda r: r.get("city"), lei_getter=lambda r: r.get("lei"))
    if not acc: return _no(sp, "No GLEIF", f"No LEI ({rn} rej)", u, rn, rs)
    pri = next((r for r in acc if r.get("status") == "ACTIVE"), acc[0]); lei, pn = pri.get("lei"), pri["name"] or c.name
    rels, seed = {"direct_parent": None, "ultimate_parent": None, "direct_children": []}, None
    pid, pr = _prov(sp.source_id, f"{b}/{lei}" if lei else u, f"GLEIF {lei}")
    if lei:
        for rk in ("direct_parent", "ultimate_parent", "direct_children"):
            sf = rk.replace("_", "-") + ("?page[size]=25" if rk == "direct_children" else "")
            rd, re_ = c.jmap(f"gleif:{lei}:{rk}", f"{b}/{lei}/{sf}")
            if not re_ and (rp := rd.get("data")):
                if rk == "direct_children": rels[rk] = [_ginfo(x) for x in _ms(rp if isinstance(rp, list) else [rp])[:15]]
                elif isinstance(rp, Mapping): rels[rk] = _ginfo(rp)
        ns, es, seen = [], [], set()
        def add(nid, nm, et, jur, l, tr, tl, sb=""):
            if nid not in seen: seen.add(nid); ns.append(dict(zip("entity_id name entity_type jurisdiction lei tier tier_label subtitle".split(), (nid, nm or nid, et, jur, l, tr, tl, sb))))
        add("target", pn, "holding", pri.get("jurisdiction"), lei, 1, "Target", f"LEI {lei}")
        pc = [p for p in ((rels["ultimate_parent"], "shareholder", "Ultimate Parent"), (rels["direct_parent"], "holding", "Direct Parent")) if p[0] and p[0].get("lei") and p[0]["lei"] != lei]
        pv = None
        for inf, et, tl in (pc[:1] if len(pc) == 2 and pc[0][0]["lei"] == pc[1][0]["lei"] else pc):
            nid = f"gleif_{inf['lei']}"; add(nid, inf["name"], et, inf.get("jurisdiction"), inf["lei"], 0, tl)
            if pv: es.append((pv, nid, "GLEIF parent", True))
            pv = nid
        if pv: es.append((pv, "target", "GLEIF parent", True))
        for ch in rels["direct_children"]:
            if (cl := ch.get("lei")) and cl != lei and (cid := f"gleif_{cl}") not in seen:
                add(cid, ch["name"], "subsidiary", ch.get("jurisdiction"), cl, 2, "Child"); es.append(("target", cid, "GLEIF child", False))
        if es: seed = {"title": f"{pn} (GLEIF)", "source": f"GLEIF v1 ({lei})", "nodes": ns, "edges": [{"source_id": s, "target_id": t, "control_type": "direct_equity", "label": l, "is_controller": ct, "prov_id": pid} for s, t, l, ct in es]}
    nch = len(rels["direct_children"]); sm = f"LEI {lei}, {nch} children"
    return _sig(sp, [pri | {"relationships": rels}], rn, rs, sm, pid), _cov(sp, "fetched", 1 + nch, sm, pr["source_url"]), pr, seed


def _f_ats(sp, c):
    for sl in _slugs(c, "ats_hint")[:4]:
        for v, tm, jp, dp, lp in (("greenhouse", "boards-api.greenhouse.io/v1/boards/{}/jobs?content=false", "jobs", "departments.0.name", "location.name"), ("lever", "api.lever.co/v0/postings/{}?mode=json", "", "categories.team", "categories.location"), ("ashby", "api.ashbyhq.com/posting-api/job-board/{}", "jobs", "department", "location")):
            u = f"https://{tm.format(quote(sl))}"; d, e = c.jget(f"ats:{v}:{sl}", u); js = _dig(d, jp) if jp else d
            if e or not isinstance(js, list) or (not jp and not js): continue
            ct = lambda p: dict(Counter(str(_dig(j, p) or "Other") for j in js).most_common(8))
            return _ok(sp, {"vendor": v, "board_slug": sl, "open_roles_count": len(js), "top_departments": ct(dp), "top_locations": ct(lp)}, u, f"{len(js)} roles ({v})", len(js), ex=f"{v}:{sl}")
    return _no(sp, "No ATS", "Pass --ats-hint")

def _f_fred(sp, c, key):
    recs = [{"series_id": s, "label": l, "date": ob[0].get("date"), "value": safe_float(ob[0].get("value"))} for s, l in (("FEDFUNDS", "Fed Funds"), ("DGS10", "10Y"), ("CPIAUCSL", "CPI")) if not (r := c.jmap(f"fred:{s}", f"{sp.url}series/observations?series_id={s}&api_key={quote(key)}&file_type=json&sort_order=desc&limit=2"))[1] and (ob := [o for o in (r[0].get("observations") or []) if safe_float(o.get("value")) is not None])]
    return _fin(sp, sp.url, recs, c, noun="series", empty="partial")

def _f_ukch(sp, c, key):
    b, au, cn, rn, rs = sp.url, (key, ""), c.get("uk_company_number"), 0, []
    if not cn:
        su = f"{b}/search/companies?q={quote(c.name)}&items_per_page=10"; sd, se = c.jmap(f"ukch:q:{c.ticker}", su, auth=au)
        if se: return _err(sp, se, su)
        acc, rn, rs = _flt(sd.get("items") or [], lambda r: r.get("title"), c)
        if not acc: return _no(sp, "No UK match", f"No match ({rn} rej)", su, rn, rs)
        cn = acc[0].get("company_number")
    u = f"{b}/company/{quote(str(cn))}"; pf, e = c.jmap(f"ukch:{cn}", u, auth=au)
    if e: return _err(sp, e, u)
    of, _ = c.jmap(f"ukch:{cn}:off", f"{u}/officers?items_per_page=20", auth=au); ps, _ = c.jmap(f"ukch:{cn}:psc", f"{u}/persons-with-significant-control", auth=au)
    return _ok(sp, {"company_number": cn, "company_name": pf.get("company_name"), "status": pf.get("company_status"), "officers_count": len(_m(of).get("items") or []), "psc_count": len(_m(ps).get("items") or [])}, u, f"UK #{cn}", 1, rn, rs)

def _f_edinet(sp, c, key):
    ec, sc, b, hits = str(c.get("jp_edinet_code") or "").upper(), str(c.get("jp_sec_code") or ""), sp.url, []
    for off in (1, 7, 14, 30):
        dt = (date.today() - timedelta(days=off)).isoformat(); d, e = c.jmap(f"edinet:{dt}", f"{b}?date={dt}&type=2&Subscription-Key={quote(key)}")
        if not e: hits.extend(dict(r) for r in _ms(d.get("results")) if (ec and str(r.get("edinetCode") or "").upper() == ec) or (sc and str(r.get("secCode") or "").startswith(sc)))
        if hits: break
    return _fin(sp, b, hits, c, noun="EDINET", empty="partial")

def _f_esef(sp, c):
    lei, b = c.get("lei"), sp.url
    u = f"{b}?filter[entity.identifier]={quote(str(lei))}&page[size]=10" if lei else f"{b}?include=entity&page[size]=15"
    d, e = c.jmap(f"esef:{lei or c.ticker}", u)
    if e: return _err(sp, e, u)
    inc = {str(x.get("id")): _m(x.get("attributes")) for x in _ms(d.get("included"))}
    rows = [{"filing_id": it.get("id"), "entity_name": (en := inc.get(str(_dig(it, "relationships.entity.data.id") or ""), {})).get("name") or (c.name if lei else ""), "lei": en.get("identifier") or lei, "country": (at := _m(it.get("attributes"))).get("country"), "period_end": at.get("period_end")} for it in _ms(d.get("data"))]
    return _fin(sp, u, rows, c, nf=None if lei else (lambda r: r.get("entity_name")), lei_getter=lambda r: r.get("lei"), noun="ESEF", lim=10, empty="partial")

def _f_github(sp, c):
    h, pf = ({"Authorization": f"Bearer {t}"} if (t := os.environ.get("GITHUB_TOKEN")) else {}), _pfn("name stars=stargazers_count lang=language")
    for org in _slugs(c, "github_org")[:3]:
        u = f"{sp.url}/orgs/{quote(org)}"; d, e = c.jmap(f"gh:{org}", u, headers=h)
        if e or not d.get("login"): continue
        rps, _ = c.jget(f"gh:{org}:r", f"{u}/repos?sort=stars&per_page=8", headers=h)
        top = [pf(r) for r in _ms(rps)[:8]]
        return _ok(sp, {"org": d["login"], "public_repos": d.get("public_repos"), "followers": d.get("followers"), "top_repos": top}, d.get("html_url") or u, f"@{d['login']}", len(top) or 1)
    return _no(sp, "No GitHub", "Pass --github-org")

def _f_status(sp, c):
    su = c.get("status_url"); s = str(su).rstrip("/") if su else ""
    u = (s if s.endswith(".json") else f"{s}/api/v2/summary.json") if s else (f"https://status.{c.domain}/api/v2/summary.json" if c.domain else None)
    if not u: return None, _cov(sp, "skipped_not_applicable", 0, "No URL"), None
    d, e = c.jmap(f"st:{c.ticker}", u)
    if e or "status" not in d: return _no(sp, "No Statuspage", "Not found", u)
    rec = {"page": _dig(d, "page.name"), "indicator": _dig(d, "status.indicator"), "description": _dig(d, "status.description"), "components_count": len(d.get("components") or []), "open_incidents": len(d.get("incidents") or [])}
    return _ok(sp, rec, u, str(rec["description"] or "OK"))


def _sp(s, l, env, u): return RegistrySpec(s, l, "A_optional_key" if env else "A_zero_key", env, f"https://{u}" if u else None)
REGISTRY_SPECS: dict[str, tuple[RegistrySpec, Callable[..., Any]]] = {
    s: (_sp(s, l, env, u), fn) for s, l, env, u, fn in (
        ("gleif", "GLEIF", None, "api.gleif.org/api/v1/lei-records", _f_gleif), ("ats_jobs", "ATS", None, None, _f_ats), ("fred", "FRED", "FRED_API_KEY", "api.stlouisfed.org/fred/", _f_fred),
        ("uk_companies_house", "UK CH", "UK_COMPANIES_HOUSE_API_KEY", "api.company-information.service.gov.uk", _f_ukch), ("jp_edinet", "EDINET", "EDINET_API_KEY", "api.edinet-fsa.go.jp/api/v2/documents.json", _f_edinet),
        ("eu_esef", "ESEF", None, "filings.xbrl.org/api/filings", _f_esef), ("github", "GitHub", None, "api.github.com", _f_github), ("statuspage", "Statuspage", None, None, _f_status),
    )
}

for _s, _l, _env, _tm, _rp, _ns, _ps, _nn, _lm, *_op in (
    ("usaspending", "USAspending", None, "api.usaspending.gov/api/v2/search/spending_by_award/", "results", "Recipient Name", "", "awards", 15, {"post": lambda n: {"fields": ["Award ID", "Recipient Name", "Award Amount", "Awarding Agency", "Start Date", "Description"], "filters": {"recipient_search_text": [n], "award_type_codes": list("ABCD")}, "limit": 25, "page": 1, "sort": "Award Amount", "order": "desc"}, "smf": lambda rs, rn: f"{len(rs)} awards ${sum(safe_float(r.get('Award Amount')) or 0 for r in rs):,.0f} ({rn} rej)"}),
    ("epa_echo", "EPA ECHO", None, "echodata.epa.gov/echo/echo_rest_services.get_facilities?output=JSON&p_fn={q}", "Results.Facilities", "FacName", "", "facilities", 15, {"epa": 1, "city": "FacCity"}),
    ("doj_press", "DOJ", None, "www.justice.gov/api/v1/press_releases.json?pagesize=20&keyword={q}", "results", "h:title", "title date url", "releases", 15),
    ("courtlistener", "CourtListener", "COURTLISTENER_TOKEN", "www.courtlistener.com/api/rest/v4/search/?q={q}&type=r&page_size=20", "results", "p:caseName", "caseName court dateFiled docketNumber", "dockets", 15, {"hdr": "Authorization", "hp": "Token "}),
    ("uspto_odp", "USPTO ODP", "USPTO_ODP_API_KEY", "api.uspto.gov/api/v1/patent/applications/search?q={q}&limit=15", "patentFileWrapperDataBag|results", "applicantName|applicationMetaData.firstApplicantName|assignee", "", "patents", 15, {"hdr": "X-API-KEY", "lock": 1}),
    ("osha", "OSHA", "DOL_API_KEY", "apiprod.dol.gov/v4/get/OSHA/inspection/json?limit=25&filter_object={q}", "$list", "estab_name|establishment_name", "", "inspections", 15, {"hdr": "X-API-KEY"}),
    ("fdic", "FDIC", None, "banks.data.fdic.gov/api/institutions?search={q}&fields=CERT,NAME,CITY,STALP,ASSET,DEP,EQ,NETINC,ROA,ROE,ACTIVE&limit=15&sort_by=ASSET&sort_order=DESC", "data:data", "NAME", "", "FDIC", 10, {"city": "CITY"}),
    ("cfpb", "CFPB", None, "www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/?search_term={q}&field=company&size=20&sort=created_date_desc", "hits.hits:_source", "company", "company product issue date_received", "complaints", 15),
    ("openfda", "openFDA", None, 'api.fda.gov/drug/enforcement.json?search=recalling_firm:"{q}"&limit=20{fk}', "results", "recalling_firm|sponsor_name", "recalling_firm classification report_date reason=reason_for_recall", "recalls", 15, {"ok404": 1, "fda": 1, "city": "city"}),
    ("clinicaltrials", "ClinicalTrials", None, "clinicaltrials.gov/api/v2/studies?query.spons={q}&pageSize=20&countTotal=true", "studies", "sponsor", "", "trials", 15),
    ("nhtsa", "NHTSA", None, "vpic.nhtsa.dot.gov/api/vehicles/GetManufacturerDetails/{q}?format=json", "Results", "Mfr_Name|Mfr_CommonName|Manufacturer", "manufacturer=Mfr_Name|Manufacturer common_name=Mfr_CommonName country=Country", "NHTSA", 15, {"city": "City"}),
    ("itunes", "App Store", None, "itunes.apple.com/search?term={q}&entity=software&limit=15", "results", "sellerName|artistName", "app=trackName seller=sellerName rating=averageUserRating ratings_count=userRatingCount", "apps", 10),
    ("hn_algolia", "HN Algolia", None, "hn.algolia.com/api/v1/search?query={q}&tags=story&hitsPerPage=20", "hits", "h:title", "title points comments=num_comments created_at", "stories", 12),
    ("stackexchange", "StackOverflow", None, "api.stackexchange.com/2.3/search/advanced?order=desc&sort=votes&q={q}&site=stackoverflow&pagesize=20", "items", "h:title", "title score views=view_count tags", "items", 12),
    ("eia", "EIA v2", "EIA_API_KEY", "api.eia.gov/v2/petroleum/pri/spt/data/?api_key={key}&frequency=weekly&data[0]=value&sort[0][column]=period&sort[0][direction]=desc&length=6", "response.data", None, "", "EIA", 6),
):
    REGISTRY_SPECS[_s] = (_sp(_s, _l, _env, _tm.split("?")[0]), _simple(f"https://{_tm}", _rp, _ns, _ps, _nn, _lm, _op[0] if _op else {}))


def _run_one(k, c):
    if not (ent := REGISTRY_SPECS.get(k)): return k, None, _cd(k, k, "A_zero_key", "skipped_not_applicable", d=f"Unknown '{k}'"), None, None
    sp, fn = ent
    if sp.env_var and not (ak := os.environ.get(sp.env_var, "").strip()): return k, None, _cov(sp, "skipped_no_key", 0, f"Set {sp.env_var}"), None, None
    try: r = fn(sp, c, ak) if sp.env_var else fn(sp, c); return (k, *r, None) if len(r) == 3 else (k, *r)
    except Exception as ex: return k, None, _cov(sp, "error", 0, redact_secrets(f"{type(ex).__name__}: {ex}")), None, None

def run_registries(identity: Any, blueprint: Any, cache: DiskCache | None = None, *, max_workers: int = 6, http: HttpClient | None = None, **hints: Any) -> tuple[dict[str, D], list[D], dict[str, D], D | None]:
    """Run active Tier-A registries concurrently with fault isolation and entity resolution."""
    active = resolve_active_enrichers(blueprint, identity)
    reg_ua = os.environ.get("CDR_REGISTRY_USER_AGENT", "").strip() or _UA
    ctx = _Ctx(identity, blueprint, http or HttpClient(reg_ua, RateLimiter(0.1), 20.0, 2), cache, dict(hints))
    sigs, cmap, prov, gseed = {}, {}, {}, None
    def _rec(r):
        nonlocal gseed; k, s, cv, p, sd = r; cmap[k] = cv
        if s is not None: sigs[k] = s
        if p is not None: prov[p["prov_id"]] = p
        if sd is not None and gseed is None: gseed = sd
    rest = list(active)
    if "gleif" in rest:
        rest.remove("gleif"); r = _run_one("gleif", ctx); _rec(r)
        if not ctx.hints.get("lei") and (gr := _m(r[1]).get("records")) and gr[0].get("lei"): ctx.hints["lei"] = gr[0]["lei"]
    if rest:
        with ThreadPoolExecutor(max_workers=max(1, min(int(max_workers), len(rest)))) as pool:
            for f in as_completed({pool.submit(_run_one, k, ctx): k for k in rest}): _rec(f.result())
    return sigs, [cmap[k] for k in active if k in cmap], prov, gseed


def build_static_tier_bc_coverage(identity: Any, blueprint: Any) -> list[D]:
    """Emit deterministic Tier-B web checks and Tier-C structural blind spots."""
    g = lambda o, k: o.get(k) if isinstance(o, Mapping) else getattr(o, k, None)
    r, now = {str(g(identity, k) or "").upper() for k in ("listing_region", "home_jurisdiction")}, utc_now_iso()
    tb = ((1, "earnings_call_qa_transcripts", "Earnings Q&A", "IR check."), (1, "latest_interim_release", "Interim Check", "Verify IR."), ("US" in r or bool(g(identity, "sec_cik")), "state_courts_and_warn", "State Courts/WARN", "DE Chancery/WARN."), ("HK" in r, "hkex_appendix_d2", "HKEX App D2", "Top-5 %, Ch 14A.", "https://www1.hkexnews.hk"), ("UK" in r, "uk_rns_and_pdmr", "UK RNS/PDMR", "Rel. 34-104931."), ("JP" in r, "jp_kessan_tanshin", "JP Tanshin", "Tanshin/HFIAA."), ("EU" in r, "eu_oam_interim_and_pdmr", "EU OAM", "National OAM."), (g(blueprint, "sector_family") == "banks_depository", "fed_fr_y9c_holding_co", "Fed FR Y-9C", "Holding-co CET1."))
    tc = ((1, "employee_culture_platforms", "Employee Platforms", "Paywalled."), (1, "customer_review_platforms", "Customer Reviews", "Commercial."), (1, "customs_bills_of_lading", "Maritime Bills", "Paywalled."), ("CA" in r, "sedar_plus", "Canada SEDAR+", "No API.", "https://www.sedarplus.ca"))
    return [_cd(s, l, t, st, 0, None, d, u[0] if u else None, now) for t, st, grp in (("B_web_fallback", "partial", tb), ("C_unavailable", "unavailable_tier_c", tc)) for c, s, l, d, *u in grp if c]
