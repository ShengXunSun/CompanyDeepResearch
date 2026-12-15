from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any
import yaml

_CFG, _BIO = Path(__file__).resolve().parents[2] / "config", ("biotech", "biopharma", "drug manufacturer", "pharmaceutical")
@lru_cache(maxsize=2)
def _yaml(name: str) -> dict[str, Any]:
    raw = yaml.safe_load((_CFG / name).read_text("utf-8"))
    if not isinstance(raw, Mapping): raise ValueError(f"config/{name} must be a mapping")
    return dict(raw)
def load_taxonomy_map() -> dict[str, Any]: return _yaml("taxonomy_map.yaml")
@lru_cache(maxsize=1)
def load_blueprints() -> dict[str, dict[str, Any]]: return {str(k): dict(v) for k, v in (_yaml("sector_blueprints.yaml").get("blueprints") or {}).items() if isinstance(v, Mapping)}
@lru_cache(maxsize=1)
def _routes() -> tuple[dict[str, str], tuple[tuple[str, str], ...], dict[str, str]]:
    c, b = _yaml("sector_blueprints.yaml"), load_blueprints()
    return ({k.upper(): v for k, v in (c.get("ticker_overrides") or {}).items() if v in b}, tuple(sorted(((w.lower(), a) for a, bp in b.items() for w in (bp.get("routing_keywords") or ()) if w), key=lambda p: (-len(p[0]), p[1]))), {k.lower(): v for k, v in (c.get("sector_fallbacks") or {}).items() if v in b})
def classify_company_blueprint(ticker: str, sector_raw: str | None, industry_raw: str | None, *, rd_to_sales: float | None = None, operating_income: float | None = None) -> dict[str, Any]:
    bps, (tk, kws, sc) = load_blueprints(), _routes()
    ind = (industry_raw or "").strip().lower()
    cid = tk.get((ticker or "").strip().upper()) or next((a for w, a in kws if w in ind), None) or sc.get((sector_raw or "").strip().lower())
    if cid not in bps: cid = "industrial_capital_goods" if "industrial_capital_goods" in bps else next(iter(bps))
    if cid == "clinical_biotech" or (cid == "commercial_pharma_medtech" and "retail" not in ind and any(x in ind for x in _BIO)):
        if (operating_income is not None and operating_income < 0) or (rd_to_sales is not None and rd_to_sales > 0.35): cid = "clinical_biotech"
        elif operating_income is not None or rd_to_sales is not None: cid = "commercial_pharma_medtech"
    return dict(bps[cid])
def resolve_active_enrichers(blueprint: Any, identity: Any) -> list[str]:
    g = lambda o, k: o.get(k) if isinstance(o, Mapping) else getattr(o, k, None)
    reg = {str(g(identity, k) or "").upper() for k in ("listing_region", "home_jurisdiction")}
    out = ["gleif", "ats_jobs", "fred"]
    if "US" in reg or g(identity, "sec_cik"): out += ["usaspending", "doj_press", "courtlistener"]
    if "UK" in reg or g(identity, "uk_company_number"): out.append("uk_companies_house")
    if "JP" in reg or g(identity, "jp_edinet_code"): out.append("jp_edinet")
    if "EU" in reg: out.append("eu_esef")
    out.extend(g(blueprint, "enricher_keys") or ())
    return list(dict.fromkeys(out))
