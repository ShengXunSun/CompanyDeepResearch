"""Canonical Pydantic v2 domain model for company-deep-research v2."""

from __future__ import annotations

import json
import math
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

Jurisdiction = Literal["US", "UK", "JP", "HK", "EU", "CA", "OTHER"]
SecFormFamily = Literal["10-K", "20-F", "40-F", "NONE"]
SectorFamily = Literal[
    "banks_depository", "insurance", "asset_mgmt_brokers", "reits_real_estate",
    "biotech_pharma_life_sci", "software_cloud_saas", "semis_hardware_tech",
    "energy_mining_materials", "utilities_telecom_infra",
    "industrials_defense_transport", "corporate_standard",
]
FetchTier = Literal["A_zero_key", "A_optional_key", "B_web_fallback", "C_unavailable"]
FetchState = Literal[
    "fetched", "partial", "skipped_no_key",
    "skipped_not_applicable", "unavailable_tier_c", "error",
]
PeriodType = Literal["FY", "Q1", "Q2", "Q3", "Q4", "H1", "9M", "LTM", "INSTANT"]
SourceType = Literal[
    "sec_xbrl", "sec_filing", "yfinance", "pdf_table",
    "registry_api", "curated_overlay", "derived",
]
DriftType = Literal[
    "taxonomy_switch", "restatement", "overlay_override", "segment_boundary",
    "kpi_redefinition", "ebit_basis_divergence", "ltm_outlier_notice",
]
EntityType = Literal[
    "person", "shareholder", "holding", "subsidiary",
    "wfoe", "vie", "affiliate", "public_float",
]
ControlType = Literal["direct_equity", "voting_rights", "vie_contractual", "trust", "affiliate"]
DebtSeniority = Literal[
    "operating_subsidiary", "senior_secured", "senior_unsecured",
    "parent_guaranteed", "convertible", "lease",
]

ZONE_D_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bprice\s+target\b", r"\btarget\s+price\b", r"\bbuy\s+rating\b",
        r"\bstrong\s+buy\b", r"\bsell\s+rating\b", r"\bhold\s+rating\b",
        r"\boutperform\s+rating\b", r"\bunderperform\s+rating\b",
        r"\boverweight\s+rating\b", r"\bunderweight\s+rating\b",
        r"\bdcf\s+valuation\b", r"\breverse[\s-]+dcf\b", r"\bforward\s+p/e\b",
        r"\bforward\s+eps\b", r"\bpeg\s+ratio\b", r"\bimplied\s+upside\b",
        r"\bupside\s+potential\b", r"\bfair\s+value\s+estimate\b", r"\bintrinsic\s+value\b",
    )
)


def _scan_zone_d(obj: Any, path: str = "") -> None:
    if isinstance(obj, str):
        for pat in ZONE_D_PATTERNS:
            if match := pat.search(obj):
                raise ValueError(f"Zone-D forbidden phrase {match.group(0)!r} at {path or 'root'}")
    elif isinstance(obj, BaseModel):
        for field_name in type(obj).model_fields:
            _scan_zone_d(getattr(obj, field_name), f"{path}.{field_name}" if path else field_name)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            sub = f"{path}.{k}" if path else str(k)
            _scan_zone_d(str(k), f"{sub}[key]")
            _scan_zone_d(v, sub)
    elif isinstance(obj, (list, tuple)):
        for idx, item in enumerate(obj):
            _scan_zone_d(item, f"{path}[{idx}]")


class CdrModel(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class CompanyIdentity(CdrModel):
    ticker: str
    company_name: str
    exchange: str = ""
    listing_region: Jurisdiction = "OTHER"
    home_jurisdiction: Jurisdiction = "OTHER"
    is_adr_or_fpi: bool = False
    sec_cik: str | None = None
    sec_form_family: SecFormFamily = "NONE"
    lei: str | None = None
    uk_company_number: str | None = None
    jp_edinet_code: str | None = None
    jp_sec_code: str | None = None
    trade_currency: str = "USD"
    financial_currency: str = "USD"
    sector_raw: str | None = None
    industry_raw: str | None = None
    website: str | None = None
    country_raw: str | None = None
    hq_city: str | None = None

    @model_validator(mode="after")
    def _normalize(self) -> CompanyIdentity:
        self.ticker = self.ticker.strip().upper()
        if not self.ticker:
            raise ValueError("ticker must be non-empty")
        self.trade_currency = self.trade_currency.strip().upper() or "USD"
        self.financial_currency = self.financial_currency.strip().upper() or "USD"
        if self.lei is not None:
            self.lei = self.lei.strip().upper() or None
        if self.sec_cik is not None:
            raw = self.sec_cik.strip()
            if not raw:
                self.sec_cik = None
            else:
                digits = re.sub(r"\D", "", raw)
                if not digits:
                    raise ValueError(f"sec_cik must contain digits, got {raw!r}")
                self.sec_cik = digits.zfill(10)
        return self


class PairedKpi(CdrModel):
    primary_kpi: str
    counter_kpi: str
    why_paired: str
    authoritative_source: str


class SectorBlueprint(CdrModel):
    archetype_id: str
    display_name: str
    gics_sector: str
    sector_family: SectorFamily
    sub_model: str
    limiting_step_prompts: list[str] = []
    paired_kpis: list[PairedKpi] = []
    enricher_keys: list[str] = []
    accounting_focus: list[str] = []
    routing_keywords: list[str] = []


class ProvenanceRecord(CdrModel):
    prov_id: str
    source_type: SourceType
    source_id: str
    source_url: str | None = None
    filing_form: str | None = None
    filing_date: str | None = None
    page: int | None = None
    table_id: str | None = None
    bbox: list[float] | None = None
    excerpt: str | None = None
    formula: str | None = None
    input_fact_ids: list[str] = []


class BitemporalFact(CdrModel):
    fact_id: str
    ticker: str
    metric: str
    value: float
    currency: str = "USD"
    unit: str = "raw"
    period_start: str | None = None
    period_end: str
    period_type: PeriodType
    filed_at: str | None = None
    taxonomy: str = "unknown"
    filing_id: str | None = None
    is_restated: bool = False
    as_reported_value: float | None = None
    prov_id: str

    @field_validator("value", "as_reported_value")
    @classmethod
    def _check_finite(cls, v: float | None) -> float | None:
        if v is not None and not math.isfinite(v):
            raise ValueError("numeric fact value must be finite")
        return v

    @model_validator(mode="after")
    def _normalize(self) -> BitemporalFact:
        self.ticker = self.ticker.strip().upper()
        self.currency = self.currency.strip().upper() or "USD"
        return self


class DriftEvent(CdrModel):
    drift_type: DriftType
    period: str
    subject: str
    detail: str
    prov_id: str | None = None


class EntityNode(CdrModel):
    entity_id: str
    name: str
    entity_type: EntityType
    jurisdiction: str | None = None
    lei: str | None = None
    subtitle: str = ""
    tier: int = 1
    tier_label: str = ""


class ControlEdge(CdrModel):
    source_id: str
    target_id: str
    control_type: ControlType
    economic_pct: float | None = None
    voting_pct: float | None = None
    share_class: str = ""
    label: str = ""
    is_controller: bool = False
    prov_id: str | None = None


class OwnershipGraph(CdrModel):
    title: str = "Legal Entity, Control & VIE Architecture"
    source: str = ""
    nodes: list[EntityNode] = []
    edges: list[ControlEdge] = []
    wvr_control_wedge_pp: float | None = None
    vote_to_econ_ratio: float | None = None


class OperatingDivision(CdrModel):
    name: str
    leader: str = ""
    scope: str = ""
    metric_badge: str = ""
    highlight: bool = False


class OperatingOrg(CdrModel):
    title: str = "Operating Organization"
    source: str = ""
    apex_title: str = ""
    apex_leader: str = ""
    apex_scope: str = ""
    divisions: list[OperatingDivision] = []
    shared_platforms: list[str] = []


class ExecutiveProfile(CdrModel):
    name: str
    role: str
    age: int | None = None
    tenure_years: float = 0.0
    is_founder: bool = False
    pedigree: str = ""
    mandate: str = ""
    alignment_note: str = ""
    prov_id: str | None = None


class BoardDirector(CdrModel):
    name: str
    classification: str
    committees: list[str] = []
    pedigree: str = ""
    independence_note: str = ""


class GovernanceProfile(CdrModel):
    source: str = ""
    executives: list[ExecutiveProfile] = []
    directors: list[BoardDirector] = []
    metadata_badges: list[str] = []
    wvr_rules: str = ""
    sbc_note: str = ""
    committee_culture: str = ""


class DebtTranche(CdrModel):
    name: str
    amount: float
    currency: str = "USD"
    amount_reporting_ccy: float | None = None
    coupon: str = ""
    maturity: str = ""
    maturity_year: int | None = None
    issuer_entity_id: str | None = None
    issuer_name: str = ""
    seniority: DebtSeniority = "senior_unsecured"
    feature: str = ""
    prov_id: str | None = None


class MaturityBucket(CdrModel):
    period: str
    series: dict[str, float] = {}


class InterimBalanceSheet(CdrModel):
    label: str
    period_end: str
    cash: float
    current_debt: float = 0.0
    total_debt: float = 0.0
    lease_liabilities: float = 0.0
    leases_included_in_total_debt: bool = True
    equity: float | None = None
    broad_cash_resources: float | None = None
    broad_cash_as_of: str | None = None
    source: str = ""


class AssetComponent(CdrModel):
    category: Literal["current_asset", "inventory_tier", "ppe_class", "non_current_asset"]
    name: str
    carrying_amount: float
    pct_of_total_assets: float | None = None
    yoy_pct: float | None = None
    note: str = ""
    prov_id: str | None = None


class PhysicalFacility(CdrModel):
    name: str
    asset_class: Literal["factory", "store_network", "data_center", "campus_hq", "warehouse_logistics", "mine_reserve", "other"] = "other"
    location: str = ""
    ownership: Literal["owned", "leased", "mixed", "contract_odm"] = "owned"
    capacity_or_scale: str = ""
    status: str = ""
    note: str = ""
    prov_id: str | None = None


class AssetAnatomy(CdrModel):
    as_of: str = ""
    currency: str = "USD"
    source: str = ""
    total_assets: float | None = None
    current_assets_total: float | None = None
    non_current_assets_total: float | None = None
    gross_ppe: float | None = None
    accumulated_depreciation: float | None = None
    net_ppe: float | None = None
    ppe_depreciated_pct: float | None = None
    cip_pct_of_gross_ppe: float | None = None
    estimated_remaining_life_yrs: float | None = None
    current_assets_breakdown: list[AssetComponent] = []
    inventory_breakdown: list[AssetComponent] = []
    ppe_breakdown: list[AssetComponent] = []
    non_current_breakdown: list[AssetComponent] = []
    facilities: list[PhysicalFacility] = []


class CapexCommitment(CdrModel):
    project: str
    amount: str = ""
    timeframe: str = ""
    purpose: str = ""
    funding_source: str = ""
    source_citation: str = ""


class FinancingPlan(CdrModel):
    instrument_or_facility: str
    capacity_or_amount: str = ""
    status: Literal["undrawn_committed", "shelf_registered", "announced_issuance", "refinancing_watch", "covenant_headroom"] = "undrawn_committed"
    maturity_or_window: str = ""
    terms_and_purpose: str = ""
    source_citation: str = ""


class CapitalPlan(CdrModel):
    as_of: str = ""
    source: str = ""
    disclosed_capex_guidance: str = ""
    contractual_capex_commitments: str = ""
    undrawn_credit_facilities: str = ""
    covenant_headroom_note: str = ""
    sources_vs_uses_note: str = ""
    capex_projects: list[CapexCommitment] = []
    financing_plans: list[FinancingPlan] = []


class CapitalStructure(CdrModel):
    source: str = ""
    credit_ratings: list[str] = []
    tranches: list[DebtTranche] = []
    maturity_buckets: list[MaturityBucket] = []
    latest_interim_bs: InterimBalanceSheet | None = None
    broad_cash_resources: float | None = None
    broad_cash_as_of: str | None = None
    summary_badges: list[str] = []
    dilution_note: str = ""


class SegmentDatum(CdrModel):
    name: str
    period: str
    revenue: float
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    unit_note: str = ""


class OperatingKpiSeries(CdrModel):
    title: str
    subtitle: str = ""
    source: str = ""
    periods: list[str] = []
    primary_label: str = ""
    primary_unit: str = ""
    primary_values: list[float | None] = []
    secondary_label: str = ""
    secondary_unit: str = "%"
    secondary_values: list[float | None] = []
    annotations: list[str] = []


class RegionalShare(CdrModel):
    region: str
    share_pct: float
    rank: str = ""
    volume_label: str = ""


class GeoSplitRow(CdrModel):
    dimension: str
    segments: list[dict[str, Any]] = []


class GeographicProfile(CdrModel):
    period: str = ""
    source: str = ""
    map_title: str = ""
    split_title: str = ""
    regional_share: list[RegionalShare] = []
    operating_split: list[GeoSplitRow] = []


class ArenaEntry(CdrModel):
    name: str
    share_pct: float
    yoy_pp: float | None = None
    is_target: bool = False


class CompetitiveArena(CdrModel):
    title: str
    period: str = ""
    entries: list[ArenaEntry] = []


class PeerSeries(CdrModel):
    ticker: str
    name: str
    is_target: bool = False
    currency: str = "USD"
    comparison_currency: str | None = None
    fx_translation_method: str = "native_unadjusted"
    fy_end_month: int = 12
    periods: list[str] = []
    indexed_revenue: list[float | None] = []
    indexed_revenue_native: list[float | None] = []
    fx_rates_used: dict[str, float] = {}
    gross_margin_pct: list[float | None] = []
    ebit_margin_pct: list[float | None] = []
    roic_pct: list[float | None] = []
    ltm_revenue: float | None = None
    ltm_revenue_comp_ccy: float | None = None
    ltm_ebit_margin_pct: float | None = None
    ltm_method: str = ""
    ltm_as_of: str = ""
    ltm_indexed_revenue: float | None = None
    ltm_indexed_revenue_native: float | None = None
    ltm_fx_rate_used: float | None = None
    ltm_fx_method: str = ""
    ltm_ccc_days: float | None = None
    ltm_capex_pct_revenue: float | None = None
    latest_ratio_period: str = ""
    latest_ratios: dict[str, Any] = {}
    source: str = ""


class CompetitiveProfile(CdrModel):
    source: str = ""
    arenas_source: str = ""
    peers_source: str = ""
    arenas: list[CompetitiveArena] = []
    peers: list[PeerSeries] = []


class RegistrySignal(CdrModel):
    source_id: str
    matched_count: int = 0
    rejected_count: int = 0
    min_confidence: float = 0.72
    summary: str = ""
    records: list[dict[str, Any]] = []
    rejected_samples: list[dict[str, Any]] = []
    prov_id: str | None = None


class SourceCoverage(CdrModel):
    source_id: str
    label: str
    tier: FetchTier
    state: FetchState
    records_count: int = 0
    env_var: str | None = None
    detail: str = ""
    url: str | None = None
    fetched_at: str = ""


class CompanyAnatomy(CdrModel):
    schema_version: Literal["2.0"] = "2.0"
    generated_at: str
    data_cutoff_date: str
    retrieval_date: str | None = None
    identity: CompanyIdentity
    blueprint: SectorBlueprint
    yfinance_snapshot: dict[str, Any] = {}
    facts: list[BitemporalFact] = []
    provenance: dict[str, ProvenanceRecord] = {}
    financial_anatomy_source: str = "none"
    quarterly_anatomy_source: str = "none"
    annual_summary: list[dict[str, Any]] = []
    quarterly_summary: list[dict[str, Any]] = []
    ltm_summary: dict[str, Any] | None = None
    roic_tree: dict[str, Any] = {}
    qoe: dict[str, Any] = {}
    capital_allocation: dict[str, Any] = {}
    asset_anatomy: AssetAnatomy | None = None
    financial_ratios: dict[str, Any] = {}
    capital_plan: CapitalPlan | None = None
    drift_events: list[DriftEvent] = []
    segments: list[SegmentDatum] = []
    operating_kpi: OperatingKpiSeries | None = None
    geography: GeographicProfile | None = None
    competition: CompetitiveProfile | None = None
    capital_structure: CapitalStructure | None = None
    ownership_graph: OwnershipGraph | None = None
    operating_org: OperatingOrg | None = None
    governance: GovernanceProfile | None = None
    registries: dict[str, RegistrySignal] = {}
    filing_slices: dict[str, str] = {}
    edgar_signals: dict[str, Any] = {}
    charts: list[dict[str, Any]] = []
    coverage: list[SourceCoverage] = []

    @model_validator(mode="after")
    def _reject_zone_d(self) -> CompanyAnatomy:
        _scan_zone_d(self)
        return self


def export_json_schema(path: Path | str) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    schema = CompanyAnatomy.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    target.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target


if __name__ == "__main__":
    default_out = Path(__file__).resolve().parents[2] / "schema" / "company_anatomy.schema.json"
    written = export_json_schema(default_out)
    print(f"Wrote {written} ({written.stat().st_size} bytes)")
