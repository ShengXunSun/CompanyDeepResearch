# Ten-pillars report template and PDF layout rules

Use this exact heading hierarchy when drafting `ceo_company_report.md`. Every heading below satisfies the structural gates in `scripts/audit_report.py` on the first pass and maps cleanly to the masthead, banner, table, figure card, and callout blocks in `scripts/render_pdf.py`.

## Document skeleton

> Note on citations: The bracketed source placeholders below (for example, `[Source, Period]`) indicate which primary evidence backs each slot. In the final `ceo_company_report.md`, always emit compact numbered inline citations (`[1]`, `[1, 3]`) linked to the trailing `## Sources` table at the end of the document so prose and tables stay clean and uncluttered.

```markdown
# <Company Name> (<TICKER>): Founder and CEO operating anatomy

## Executive Anatomy Card

> [!IMPORTANT]
> Scope boundary: This report covers verifiable historical facts (Zone A), attributed management commitments (Zone B), and observable structural mechanics (Zone C). This report excludes forward financial projections, DCF valuation models, price targets, and Buy, Hold, or Sell investment recommendations. Zone D is strictly excluded.

### Data integrity and evidence quality statement

> [!IMPORTANT]
> Do not hand-copy or pre-fill `0` counts in a manual Data Integrity table. Generate this summary programmatically with `scripts/audit_report.py --write-integrity-md research_output/<TICKER>/data_integrity_summary.md` and bind the PDF cover directly to the verified audit with `scripts/render_pdf.py --release --audit-json research_output/<TICKER>/audit_report.json`. Any manual table in Markdown that contradicts `audit_report.json` triggers `INTEGRITY_TABLE_MISMATCH` (`ERROR`).

| Dimension | Verified fact |
| :--- | :--- |
| Legal entity and ticker | <Legal Name> (<TICKER>, <Exchange>) [Source, Period] |
| Listing region and home jurisdiction | <Listing Region> and <Home Jurisdiction> (<Form 10-K or Form 20-F>) [Source, Period] |
| Assigned sector blueprint | `<archetype_id>` (`<sector_family>`) [company_anatomy.json, FY<YYYY>] |
| Latest audited fiscal year | FY<YYYY> (ended <YYYY-MM-DD>, <Currency>) [Source, Period] |
| Data cut-off and latest quarterly period | Cut-off <YYYY-MM-DD>; latest quarter Q<N> <YYYY> (ended <YYYY-MM-DD>, unaudited) [Form 10-Q or Interim Filing, Q<N> <YYYY>] |
| LTM and YTD operating run-rate | <LTM Revenue> LTM revenue (<ltm_method>); <LTM EBIT> LTM EBIT (<Margin>%); <YTD Revenue> YTD (<YoY>%) [Interim Filings, Q<N> <YYYY>] |
| Revenue and EBIT | <Revenue> revenue; <EBIT> EBIT (<Margin>%) [Source, FY<YYYY>, Item 8] |
| Cash generation | <CFO> CFO; <Statement FCF> Statement FCF; <True FCF ex-SBC> True FCF ex-SBC [Source, FY<YYYY>, Item 8] |
| Balance sheet position | <Cash> cash and short-term investments; <Total Debt> total debt (audited FY<YYYY>, with latest quarter-end cash and debt) [Source, Period] |
| Controlling ownership | <Single-class or dual-class voting summary; top holder %; wvr_control_wedge_pp> [DEF 14A or 20-F Item 7] |
| Core Grove limiting step | <Single scarcest physical, regulatory, or operational bottleneck> [Source, Period] |
| Active Helmer powers | <List verified powers with Benefit and Barrier> [Source, Period] |
| Coverage status | <N fetched, M partial, K skipped or Tier-C blind spots> [coverage_manifest.json, <YYYY-MM-DD>] |

**Grove limiting step.** State the single scarcest bottleneck that caps total output and cite the physical or organizational evidence that proves it [Source, Period].

**Helmer 7 Powers summary.** List only powers supported by both a quantifiable cash-flow benefit and a structural barrier, stating the observed historical stage (Origination, Takeoff, or Stability) [Source, Period].

**Top three public-data blind spots.** Name the three highest-impact operational facts public filings cannot observe, such as unredacted customer pricing, private cohort churn, or skipped Tier-A and Tier-C registries [3].

### Five-year business timeline: what changed and why

Select 3 to 5 dated events over the past five years that changed how the company earns money or deploys capital (major product pivots, acquisitions, pricing changes, or capital raises). Link each event to a later filing disclosure, separate management's explanation from filing-quantified effects, and state what remains unclear. For acquisitions, record closing date, purchase price, acquired revenue if disclosed, and segment-definition changes. Cross-reference Pillar 8 (capital allocation and dilution) and Pillar 9 (credibility stagger) instead of repeating those tables here [1, 2].

| Date | Decision or event | Observed change | Evidence | What remains unclear |
| :--- | :--- | :--- | :--- | :--- |
| <YYYY-MM> | <Acquisition, product launch, pricing shift, or financing> | <Quantified shift in revenue mix, margin, CapEx, or segment structure> | [1, 2] | <Unreported cohort, stand-alone acquired profit, or undisclosed terms> |

## Pillar 1: Origin, legal architecture, and physical footprint

- Founding history, major pivots, and corporate lineage [Form 10-K, FY<YYYY>, Item 1; Form 20-F, Item 4].
- **BODS Ownership Graph and control wedge.** Map the Beneficial Ownership Data Standard (BODS) `ownership_graph` from `company_anatomy.json`, tracing `EntityNode` tiers (`person`, `shareholder`, `holding`, `subsidiary`, `wfoe`, `vie`, `affiliate`, `public_float`), `ControlEdge` links (`direct_equity`, `voting_rights`, `vie_contractual`, `trust`, `affiliate`), `wvr_control_wedge_pp`, `vote_to_econ_ratio`, GLEIF LEI relationships, Exhibit 21 or Exhibit 8 subsidiaries (`edgar_signals.subsidiaries`), operating organization (`operating_org`), and UK Companies House or Japan EDINET records [GLEIF; Exhibit 21; company_anatomy.json]. Note the Reg S-K Item 601(b)(21) and Reg S-X Rule 1-02(w) significance omission boundary for non-significant subsidiaries [Form 10-K, FY<YYYY>, Exhibit 21].

| Entity or unit | Jurisdiction | Control mechanism | Operating scope |
| :--- | :--- | :--- | :--- |
| <Holding company or WFOE> | <Jurisdiction> | Direct equity (100%) | <Listing vehicle, IP holder, or regional headquarters> [Exhibit 21; GLEIF] |
| <Operating subsidiary, VIE, or affiliate> | <Jurisdiction> | Direct equity, VIE, or Affiliate | <Business-unit P&L line, license scope, or shared technical platform> [Annual Report, Item 4] |

![Figure 8: Legal entity BODS ownership graph, control wedge, VIE architecture, and operating organization structure (Source: Annual Report; GLEIF; company_anatomy.json)](charts/08_company_structure.png)

### Current assets, PP&E disaggregation, and physical operating footprint

Map `company_anatomy.json["asset_anatomy"]` into granular current-asset tiers, inventory stages, gross and net PP&E classes, right-of-use lease assets, strategic investments, and named operating facilities (`IAS 16`, `ASC 360`, `ASC 842` or `IFRS 16`, and `Reg S-K Item 102`). **Always lead with the newest quarterly or interim balance sheet (`Form 10-Q` or `H1`/`Q3` interim report, with YoY change versus prior-year same quarter) whenever newer than the last audited fiscal year-end**; cite the last audited FY only as a comparative reference or for annual-only footnote detail (such as full-year PP&E remaining-life disclosures) [Interim Filing, Q<N> <YYYY>; Form 10-K, Item 2 and Notes; company_anatomy.json].

($ in millions, as of latest interim balance sheet <YYYY-MM-DD>, YoY vs prior-year same period)

| Asset group | Balance-sheet line or PP&E class | Carrying amount | % of Total Assets | YoY % | Disclosure note |
| :--- | :--- | ---: | ---: | ---: | :--- |
| Current assets | Cash and cash equivalents | <Amount> | <Pct%> | <YoY%> | <Unrestricted liquidity> [Balance Sheet] |
| Current assets | Short-term investments and restricted cash | <Amount> | <Pct%> | <YoY%> | <Time deposits, T-bills, pledged cash> [Cash Note] |
| Current assets | Accounts receivable (net) | <Amount> | <Pct%> | <YoY%> | <Allowance and aging profile> [AR Note] |
| Current assets | Inventory (Raw materials, WIP, Finished goods) | <Amount> | <Pct%> | <YoY%> | <Split by Raw, WIP, and Finished; write-downs> [Inventory Note] |
| Current assets | Prepaid and other current assets | <Amount> | <Pct%> | <YoY%> | <Vendor advances, tax prepayments> [Balance Sheet] |
| Gross PP&E | Land and buildings | <Amount> | <Pct%> | <YoY%> | <Owned sites and leasehold improvements> [PP&E Note] |
| Gross PP&E | Machinery and equipment | <Amount> | <Pct%> | <YoY%> | <Production tooling, servers, fleet> [PP&E Note] |
| Gross PP&E | Construction in progress (CIP) | <Amount> | <Pct%> | <YoY%> | <CIP % of Gross PP&E; active build> [PP&E Note] |
| PP&E reserve | Less accumulated depreciation | <Amount> | <Pct%> | <YoY%> | <% Depreciated and remaining useful life> [PP&E Note] |
| Non-current | Net PP&E | <Amount> | <Pct%> | <YoY%> | <Gross PP&E less accumulated depreciation> [Balance Sheet] |
| Non-current | Right-of-use (ROU) lease assets | <Amount> | <Pct%> | <YoY%> | <Operating and finance lease ROU> [ASC 842 or IFRS 16 Note] |
| Non-current | Long-term and strategic investments | <Amount> | <Pct%> | <YoY%> | <Equity-method affiliates, FVPL or FVOCI> [Investments Note] |
| Non-current | Goodwill and intangible assets | <Amount> | <Pct%> | <YoY%> | <Acquired intangibles and capitalized software> [Goodwill Note] |

| Facility or network | Asset class | Location | Ownership | Capacity or scale | Status and source |
| :--- | :--- | :--- | :---: | :--- | :--- |
| <Named factory, fab, or campus> | <factory, data_center, or campus_hq> | <City, Country> | <Owned, Leased, or Mixed> | <Annual units, MW, or sq ft> | <Operating or ramping> [Item 2 or IAS 16 Note] |
| <Retail network, warehouse, or ODM> | <store_network, warehouse_logistics, or contract_odm> | <Regions> | <Leased or Contract ODM> | <Store count, sq ft, or line count> | <Active footprint> [Item 2 or Annual Report] |

## Pillar 2: Products, customer anatomy, pricing, and go-to-market

- Product and service lines with ASC 606 or IFRS 15 revenue disaggregation: point-in-time versus over-time recognition, contract assets (unbilled work), contract liabilities (deferred revenue float), and Remaining Performance Obligations (RPO) schedule through the latest reported quarter with the ASC 606-10-50-14 practical-expedient caveat [Form 10-K, FY<YYYY>, Revenue Note; Form 10-Q, Q<N> <YYYY>].
- Customer anatomy: economic buyer versus end user, segment mix, single-customer concentration at or above 10% under ASC 280-10-50-42 or IFRS 8.34 (or exact top-5 customer share under HKEX Appendix D2), and USAspending federal prime contracts where applicable [Form 10-K, FY<YYYY>, Segment Note; USAspending].
- Pricing architecture and gross-to-net waterfall (list price, rebates, discounts, incentives, take rate) plus go-to-market channel split [Official Pricing Page; Form 10-K, Item 1 and Item 7].
- Observable user and developer signals (CFPB complaints, Apple App Store ratings, Hacker News, StackOverflow) with explicit selection-bias and entity-resolution caveats [CFPB; App Store; HN Algolia; StackOverflow]. Place Figure 4 (`charts/04_geographic_distribution.png`) here instead of Pillar 4 when regional customer demand and revenue mix lead the geographic analysis [Form 10-K, FY<YYYY>, Segment Note].

### How one sale becomes cash (order-to-cash walkthrough)

Walk through one unit or contract of the primary product from customer order to cash collection using the revenue-recognition note (`ASC 606` or `IFRS 15`) and disclosed payment terms. Identify who pays, who delivers, when revenue is recognized, who carries inventory or refund risk, and when cash arrives. Leave private unit costs explicitly marked unknown [1, 2].

| Buyer | Contract terms | Delivery | Revenue recognition | Cash collection |
| :--- | :--- | :--- | :--- | :--- |
| <Enterprise, distributor, or consumer> | <Upfront prepay, net-30/60, rebates, or return rights> | <Direct shipment, cloud provisioning, or channel handoff> | <Point-in-time vs. over-time; deferred revenue float> | <Observed DSO/deferred cash timing; private unit cost unknown> [1, 2] |

## Pillar 3: Revenue engine, cost structure, ROIC tree, and cash conversion

- Embed the multi-year historical tables from `financial_anatomy_tables.md` with explicit unit headers such as `($ in millions)` and fiscal year columns (`FY2021` to `FY2025`) [SEC XBRL CompanyFacts; Form 10-K, Item 8].
- Segment revenue and ASU 2023-07 disclosures: exact title and position of the Chief Operating Decision Maker (CODM) and significant segment expenses reviewed by the CODM [Form 10-K, FY<YYYY>, Segment Note]. Note ASU 2024-03 (DISE) and IFRS 18 effective-date cliffs when absent before FY2027 [FASB ASU 2024-03; IFRS 18].

![Figure 1: Historical revenue, EBIT, and margin trends (Source: Annual Filings; company_anatomy.json)](charts/01_historical_operating_trends.png)

### Latest quarterly momentum, YTD, and LTM bridge

State the exact unit scale (for example, `($ in millions)`) above the table, mark interim quarters clearly as unaudited, and record the exact `ltm_method` from `company_anatomy.json["ltm_summary"]`: either stub-period normalization (`Latest FY + Current YTD - Prior YTD`, `stub_fy_plus_ytd_minus_pytd`) or 4 consecutive standalone quarters (`four_quarter_sum`), never 4x a single quarter [Interim Filings, Q<N> <YYYY>; company_anatomy.json].

($ in millions)

| Period | Revenue | YoY % | Gross Margin | EBIT | EBIT Margin | CFO and FCF |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| Q<N-3> <YYYY-1> (Unaudited) | <Rev> | <YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |
| Q<N-2> <YYYY-1> (Unaudited) | <Rev> | <YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |
| Q<N-1> <YYYY> (Unaudited) | <Rev> | <YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |
| Q<N> <YYYY> (Unaudited) | <Rev> | <YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |
| YTD <YYYY> (<K>M Unaudited) | <YTD Rev> | <YTD YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |
| LTM through Q<N> <YYYY> (<ltm_method>) | <LTM Rev> | <LTM YoY%> | <GM%> | <EBIT> | <OM%> | <CFO and FCF> |

![Figure 1b: Multi-quarter revenue momentum, YoY inflection, and margin trajectory through the latest reported quarter (Source: Quarterly Filings; company_anatomy.json)](charts/01b_quarterly_momentum_ttm.png)

### Causal trend evaluation: why each P&L and cash-flow line moved

Evaluate every operating line from Section `5E` of `financial_anatomy_tables.md` (`Revenue`, `Gross Profit & Gross Margin`, `EBIT & EBIT Margin`, `EBITDA`, `Net Income`, `CFO`, `CapEx & FCF`, and `Operating ROIC`). Never restate arithmetic tautologically ("profit fell because margin fell") and never invent a cause when filings do not explain a historical variance. Report filing-attributed drivers or multi-factor quantitative decompositions (unit volume, ASP/mix, input-cost inflation, fixed-cost operating leverage, R&D investment cadence, working-capital absorption, or non-operating FVTPL/tax noise), state explicitly when a variance is unexplained in primary filings, note alternative explanations for any historical causal inference, and judge operational health strictly within Zone C [1, 2, 3].

| Operating trend line | Observed trajectory (FY to LTM) | Causal driver breakdown (why it rose, fell, or turned volatile) | Operational evaluation (Zone C) |
| :--- | :--- | :--- | :--- |
| Revenue & quarterly YoY momentum | <Start -> FY -> LTM; streak> | <Volume vs. ASP vs. segment mix vs. launch cadence> | <Healthy / Inflecting / Watchpoint + why> [Filings] |
| Gross profit & gross margin | <Start -> FY -> LTM; bps delta> | <BOM/input costs, SKU mix, pricing realization, subsidies> | <Healthy / Watchpoint + why> [Filings] |
| EBIT, EBITDA & operating leverage | <Start -> FY -> LTM; basis note> | <Fixed OpEx/R&D scaling, depreciation step-up, FVTPL vs. core> | <Healthy / Volatile / Watchpoint + why> [Filings] |
| Net income, CFO, CapEx & FCF | <Start -> FY -> LTM; conversion> | <Non-operating marks, cash taxes, inventory/AP swing, plant CapEx> | <Healthy / Watchpoint + why> [Filings] |
| Operating ROIC & capital turns | <Start -> FY -> LTM; drivers> | <NOPAT margin vs. invested capital / PP&E ramp> | <Healthy / Compressing + why> [Filings] |

### Accounting, restatement, and taxonomy drift disclosure

Summarize every `drift_events` entry from bitemporal ingestion in `company_anatomy.json` (`restatement` where revised filing values differ from `as_reported_value` by more than 1%, `overlay_override` where a curated overlay replaces a filing or XBRL fact, `taxonomy_switch` across fiscal years, `segment_boundary`, and `kpi_redefinition`), or confirm explicitly that zero drift events occurred [3].

| Period | Drift type | Subject | As-reported versus restated detail | Provenance ID |
| :--- | :--- | :--- | :--- | :--- |
| <Period> | <restatement or taxonomy_switch> | <Metric or segment> | <Observed delta or taxonomy transition> | <prov_id> [company_anatomy.json] |

- Mauboussin and McKinsey historical ROIC tree: decompose `ROIC = NOPAT / Invested Capital` into NOPAT margin (gross margin, R&D %, SG&A %, cash tax rate) multiplied by invested capital turnover (working capital days, PP&E turns, acquired intangibles). Label calculated figures and analyst assumptions separately from filing-reported amounts, disclosing the exact tax rate used (`reported_effective_tax`, `clamped_0_45pct`, or `fallback_21pct`), any years where missing `long_term_investments` were treated as zero, and the `2% of revenue` operating cash heuristic from Sections `3B` and `8` (`Assumptions & Adjustments Register`) of `financial_anatomy_tables.md`. Identify unexplained historical variances explicitly instead of inventing a driver by default, and list alternative explanations whenever making a historical causal inference. Add the 3-year R&D-capitalized adjusted ROIC sensitivity (`roic_intangible_adj`) when R&D or capitalized sales commissions are material [1, 3].

### Assumptions and adjustments register

Copy active analytical heuristics from Section `8` of `financial_anatomy_tables.md` so readers separate filing-reported amounts from calculated assumptions [3].

| Assumption or adjustment | Rule or heuristic | Affected years or metrics | Analytical impact |
| :--- | :--- | :--- | :--- |
| Required operating cash | 2.0% of revenue heuristic (not filing-reported) | All annual ROIC rows | Shifts excess cash, Invested Capital, and ROIC |
| NOPAT tax rate rule | Effective tax bounded 0%-45%; 21.0% fallback when missing | <Fallback / clamped years or none> | Shifts NOPAT and ROIC |
| Missing long-term investments | Treated as zero when untagged | <Affected years or none> | Sets Operating IC equal to Total Invested Capital |
| R&D capitalization / FX / FY fallbacks | 3-year straight-line R&D; IAS 21 FX; `*` FY fallbacks | <Affected series> | Separates calculated sensitivity from reported GAAP/IFRS |
- Quality of Earnings (QoE) and cash conversion: `CFO / EBITDA`, `Statement FCF`, `True FCF ex-SBC`, trailing working-capital peg (DSO, DIO, DPO, CCC, deferred revenue float), capitalized software trends, and GAAP versus non-GAAP add-back gaps [Form 10-K, FY<YYYY>, Item 7 and Item 8].

![Figure 2: Cash flow conversion and ROIC value-driver trends (Source: Annual Filings; company_anatomy.json)](charts/02_roic_cash_and_capital.png)

## Pillar 4: Operations, supply chain, IT resilience, and limiting step

- Grove limiting step analysis: trace throughput end to end and isolate the single binding constraint [Form 10-K, FY<YYYY>, Item 1 and Item 7].
- Porter value chain decomposition across primary activities (inbound logistics, operations, outbound logistics, marketing and sales, service) and support activities (infrastructure, HR, technology, procurement), separating fixed from variable cost behavior [Form 10-K, FY<YYYY>, Item 1 and Item 7].
- Supply chain concentration, sole-source inputs, geographic choke points, and Item 601(b)(10) material contracts (or HKEX Appendix D2 top-5 suppliers) [Form 10-K, FY<YYYY>, Item 1A and Exhibit 10].

![Figure 4: Geographic market share and operating distribution (Source: Annual Report; Segment Filings)](charts/04_geographic_distribution.png)

- Operational resilience and compliance: Reg S-K Item 106 or Form 20-F Item 16K cybersecurity governance, Form 8-K Item 1.05 incidents, EPA ECHO enforcement, DOL OSHA inspections, NHTSA recalls, openFDA quality actions, and public Statuspage incident history [Item 1C or 16K; EPA ECHO; Statuspage].

### Response under pressure (optional when documented disruption exists)

Select one documented historical disruption (such as a product recall, supplier interruption, asset freeze, or major outage). Record the exposed operation, duration, disclosed financial cost, management response, and last confirmed status, citing both the initial notice and a follow-up filing. If the company stopped reporting on the issue, state that explicitly because silence does not establish recovery [1, 2].

| Event | Exposure | Measured impact | Response | Last confirmed status |
| :--- | :--- | :--- | :--- | :--- |
| <Dated recall, outage, or supply shock> | <Affected plant, region, or revenue line> | <Disclosed cost, volume loss, or downtime; state if undisclosed> | <Operational fix or settlement cited to filing> | <Confirmed resolved or still open; note if follow-up stopped> [1, 2] |

## Pillar 5: Industry structure, competitive battlefield, and moat mechanics

- Porter Five Forces structural audit grounded in observed historical margins, customer concentration, supplier power, entry capital requirements, and substitutes [Form 10-K, FY<YYYY>, Item 1].
- Porter activity trade-offs: specify what the company chooses not to do so rivals cannot copy its operating model without straddling [Form 10-K, FY<YYYY>, Item 1].
- Helmer 7 Powers diagnostic table evaluating Scale Economies, Network Economies, Counter-Positioning, Switching Costs, Branding, Cornered Resource, and Process Power [Form 10-K, FY<YYYY>, Item 1]:

| Helmer power | Active? | Cash-flow benefit | Structural barrier | Historical stage | Evidence |
| :--- | :---: | :--- | :--- | :---: | :--- |
| Scale Economies | Yes or No | <Unit cost or fixed-cost spread> | <Minimum efficient scale> | <Stage> | [Source, Period] |
| Network Economies | Yes or No | <Value per added node> | <Liquidity threshold> | <Stage> | [Source, Period] |
| Counter-Positioning | Yes or No | <Superior model economics> | <Incumbent collateral damage> | <Stage> | [Source, Period] |
| Switching Costs | Yes or No | <Retention or pricing spread> | <Financial, procedural, or data lock-in> | <Stage> | [Source, Period] |
| Branding | Yes or No | <Observed price premium> | <Hysteresis and trust history> | <Stage> | [Source, Period] |
| Cornered Resource | Yes or No | <Exclusive access return> | <Patent, spectrum, ore, or license> | <Stage> | [Source, Period] |
| Process Power | Yes or No | <Yield or cycle-time edge> | <Tacit operational complexity> | <Stage> | [Source, Period] |

![Figure 5: Competitor market share across primary operating arenas (Source: Primary Filings; Industry Disclosures)](charts/05_competitor_market_share.png)

- **Calendarized and FX-adjusted peer operating comparison.** Cite the symmetric calendarized `--peers` series from `company_anatomy.json["competition"]["peers"]` and `financial_anatomy_tables.md`. Disclose each peer's reporting currency, `comparison_currency` (`USD` by default for mixed-currency peer groups or shared native currency when every peer reports in one currency), `fx_translation_method` (`ias21_period_avg` via ECB and Frankfurter period-average rates, `native_same_ccy`, or `native_unadjusted`), `fy_end_month`, and `calendarization_mode` (`direct_fy`, `exact_4q_sum`, `pro_rata_weighted`, or `closest_fy_fallback`). Report both FX-adjusted indexed revenue (`indexed_revenue`) and local-currency indexed revenue (`indexed_revenue_native`) so readers see the constant-FX delta alongside `ltm_revenue_comp_ccy`, gross margin, EBIT margin, and ROIC with zero valuation multiples [Peer Primary Filings; company_anatomy.json]. Use human-readable company names only across Figures 5 and 6 and never display ticker symbols.

![Figure 6: Calendarized IAS 21 FX-adjusted peer indexed revenue and EBIT margin comparison using company names only (Source: Calendarized Peer Filings; ECB FX; company_anatomy.json)](charts/06_peer_comp_trends.png)

## Pillar 6: Sector-specific CEO operating dashboard

- State the active `archetype_id`, `sector_family`, and `sub_model` blueprint from `company_anatomy.json["blueprint"]` (defined in `config/sector_blueprints.yaml`) and map each paired indicator [company_anatomy.json; Form 10-K, FY<YYYY>, Item 7]:

| Primary KPI | Counter-KPI | Latest verified values | Multi-year trend | Authoritative source |
| :--- | :--- | :--- | :--- | :--- |
| <Primary KPI> | <Counter-KPI> | <Latest FY and latest quarter figures> | <3 to 5 year and YTD direction> | [Filing, Period, Item] |

![Figure 3: Segment mix and sector CEO operating KPI trend (Source: Annual and Interim Filings; company_anatomy.json)](charts/03_segment_and_kpi_trends.png)

- **KPI definition-drift audit (SEC Release 33-10751, Item 10(e), Reg G).** Verify whether management changed any KPI formula, cohort denominator, segment boundary, or non-GAAP exclusion across the past 3 to 5 fiscal years and cross-check `drift_events` [Form 10-K, FY<YYYY-2> to FY<YYYY>, Item 7].
- **Sector accounting focus audit.** Inspect every accounting note listed in `company_anatomy.json["blueprint"]["accounting_focus"]`, such as ASC 606 RPO, ASC 326 CECL vintages, ASC 944 reserve triangles, ASC 980 regulatory assets, or ASC 330 inventory splits [Form 10-K, FY<YYYY>, Notes].

## Pillar 7: R&D, intellectual property, and innovation pipeline

- Historical R&D spending, R&D as a percentage of revenue, expensed versus capitalized development costs (`ASC 730` or `IAS 38`), and `ASC 808` collaborative milestone or royalty obligations [Form 10-K, FY<YYYY>, Item 8].
- Patent estate, key composition-of-matter or standard-essential patents, and disclosed Loss of Exclusivity (LOE) schedules [USPTO ODP; FDA Orange and Purple Book; Form 10-K, Item 1].
- Product, clinical, or engineering pipeline table summarizing ClinicalTrials.gov v2 studies, GitHub public repository release cadence, and Zone-B disclosed roadmap milestones strictly attributed to management filings [ClinicalTrials.gov; GitHub; Form 10-K, Item 1].

## Pillar 8: Balance sheet, funding architecture, and historical capital allocation

- Claims hierarchy and structural subordination ahead of common equity: short-term and long-term debt, revolving credit lines, credit ratings, maintenance covenants and headroom, Zone-B debt maturity ladder, ASC 842 or IFRS 16 undiscounted lease schedule, pensions, and asset-retirement obligations [Form 10-K, FY<YYYY>, Debt and Lease Notes; Form 10-Q, Q<N> <YYYY>]. Map each `DebtTranche` in `company_anatomy.json["capital_structure"]["tranches"]` via `issuer_entity_id` to its borrowing node in `ownership_graph` so operating-subsidiary debt (`operating_subsidiary`), secured debt (`senior_secured`), parent-guaranteed notes (`parent_guaranteed`), holdco senior unsecured debt (`senior_unsecured`), convertibles (`convertible`), and leases (`lease`) reflect true structural seniority [Form 10-K, Debt Note; company_anatomy.json]. Whenever a newer interim balance sheet exists, report latest quarter-end cash, debt, and liquidity alongside audited annual history [Form 10-Q, Q<N> <YYYY>].

| Tranche or instrument | Issuer entity and structural seniority | Carrying amount | Rate or coupon | Maturity | Covenants and dilution terms |
| :--- | :--- | ---: | :---: | :---: | :--- |
| <Senior notes, term loan, or revolver> | <Issuer node (`issuer_entity_id`); `operating_subsidiary` or `senior_secured` or `senior_unsecured`> | <Amount> | <Fixed or floating %> | <YYYY-MM> | <Maintenance headroom; none> [Debt Note] |
| <Convertible notes or preferred equity> | <Holdco node (`issuer_entity_id`); `convertible`> | <Amount> | <Coupon %> | <YYYY-MM> | <Conversion price, cap, or call spread> [Debt Note] |

- **Share-class and dilution overhang.** Authorized versus issued shares by voting class, basic versus diluted share count bridge, unvested RSUs, stock options, warrants, and convertible note share reserve, noting anti-dilutive exclusions under ASC 260 or IAS 33 [Form 10-K, FY<YYYY>, Equity and EPS Notes; Form 10-Q, Q<N> <YYYY>].

![Figure 7: Multi-year and latest balance-sheet liquidity versus debt stack and structurally subordinated claims hierarchy (Source: Annual and Interim Reports; company_anatomy.json)](charts/07_capital_structure.png)

### CEO and CFO financial ratio analysis and balance-sheet early-warning signals

Report the **latest LTM/interim** and multi-year audited 5-step DuPont ROE decomposition plus CFO liquidity, working-capital efficiency, solvency, reinvestment, and early-warning signals from `company_anatomy.json["financial_ratios"]` and `financial_anatomy_tables.md`. **Always place the `LTM Q<N> <YYYY>` (with latest interim balance sheet date explicitly stated) row FIRST** whenever quarterly/interim statements exist after the last audited fiscal year-end, followed by audited historical FY rows for trend context [Interim Filings, Q<N> <YYYY>; Annual Filings, Item 8; company_anatomy.json]. Keep every solvency diagnostic strictly accounting-based with zero stock-price or market-capitalization inputs.

| Period | Tax burden (NI/EBT) | Interest burden (EBT/EBIT) | EBIT margin | Asset turnover | Equity multiplier | ROE % |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| LTM Q<N> <YYYY> (Interim BS) | <Ratio> | <Ratio> | <Margin%> | <Turns x> | <Assets/Equity x> | <ROE%> |
| FY<YYYY> (Audited) | <Ratio> | <Ratio> | <Margin%> | <Turns x> | <Assets/Equity x> | <ROE%> |
| FY<YYYY-1> (Audited) | <Ratio> | <Ratio> | <Margin%> | <Turns x> | <Assets/Equity x> | <ROE%> |
| FY<YYYY-2> (Audited) | <Ratio> | <Ratio> | <Margin%> | <Turns x> | <Assets/Equity x> | <ROE%> |

| Ratio family | Metric | Latest LTM/Interim | Latest Audited FY | CFO diagnostic signal and source |
| :--- | :--- | ---: | ---: | :--- |
| Liquidity | Current ratio, Quick ratio, Cash ratio, and Defensive interval days | <Interim Val> | <FY Val> | <Short-term coverage excluding inventory; cash runway days> [Interim Balance Sheet] |
| Working-capital efficiency and quality | DSO, DIO, DPO, CCC, Inventory turns, AR turns, AP turns, PP&E turns, IAS 7 supplier finance, inventory provision rate, IAS 37 warranties, and customer deposits | <Interim Val> | <FY Val> | <Cash-cycle velocity, payable-finance concentration, reserve adequacy, and customer float> [Interim Filings; IAS 7; IAS 37; company_anatomy.json] |
| Solvency and coverage | Debt/EBITDA, FFO/Debt, CFO/Debt, and EBIT/Interest coverage | <Interim Val> | <FY Val> | <Cash-flow debt service cushion and fixed-charge coverage> [Interim Debt Note] |
| Reinvestment and asset age | CapEx/D&A, PP&E % depreciated, CIP % of Gross PP&E, and remaining life | <Interim Val> | <FY Val> | <Growth versus maintenance CapEx intensity and plant age> [Interim PP&E Note] |
| Earnings quality and solvency | Sloan accrual ratio and accounting-only Altman Z''-Score | <Interim Val> | <FY Val> | <Accrual quality; neutral accounting-cushion bands Band A (>2.60), Band B (1.10-2.60), Band C (<1.10); omit Z'' for banks> [3] |

![Figure 7b: Latest interim balance-sheet asset anatomy, LTM and multi-year DuPont ROE decomposition, and CFO solvency ratios (Source: Interim and Annual Filings; company_anatomy.json)](charts/07b_asset_and_balance_sheet_ratios.png)

### Peer-benchmarked ratio evaluation, multi-year trajectories, and Zone-C CEO/CFO watchpoints

Benchmark every core ratio in per-ratio rows against named operating peers and the **Peer Median** (excluding the target, plus outlier-excluded and sub-peer medians whenever the peer set is bimodal or contains an active outlier notice) from Section `5D` of `financial_anatomy_tables.md`, using human-readable company names only. Report **both Operating ROIC (ex-non-operating long-term financial investments) and Total-Capital ROIC (incl. long-term investments)** whenever financial assets exceed 10% of Total Assets, disclose every `*` audited FY fallback and balance-sheet date mismatch across target and peers, and use **one consistent EBIT basis** for DuPont log-attribution whenever an EBIT basis divergence exists [Interim Filings; Peer Filings; company_anatomy.json]. Assign each ratio an explicit Zone-C verdict (**Strong / Healthy**, **Watchpoint / Weakening**, or **Structurally Benign / Model-Driven**) with sector-conditioned reasoning (for example, negative-CCC Quick Ratio nuance, ODM asset-light fixed-asset turnover, and buyback thin-equity or negative-equity exclusions) [company_anatomy.json].

| Ratio (LTM / latest) | Target | Named peers | Peer Med. | Good / Bad / Benign verdict and why (Zone C) |
| :--- | ---: | :--- | ---: | :--- |
| Operating ROIC (ex-LT Inv.) & Total-Capital ROIC | <Val> | <Named peers; note sub-peer / ex-outlier median> | <Med> | <Strong / Watchpoint + operating engine vs. financial-asset drag> [Filings] |
| ROE & ROA (single-basis DuPont) | <Val> | <Named peers; flag thin/negative equity> | <Med> | <Strong / Watchpoint + single-basis multiplicative attribution> [Filings] |
| Gross Margin, EBIT Margin & R&D % Rev | <Val> | <Named peers; flag core vs. IFRS basis break> | <Med> | <Structurally Benign / Watchpoint + PVM & R&D intensity> [Filings] |
| Asset Turnover & Financial Leverage | <Val> | <Named peers> | <Med> | <Healthy / Watchpoint + capital structure context> [Filings] |
| Current, Quick, Cash Ratio & Defensive Interval | <Val> | <Named peers; note BS cut-off dates> | <Med> | <Strong / Structurally Benign + negative-CCC conditioning> [Filings] |
| DSO, DIO, DPO, CCC & Fixed Asset Turnover | <Val> | <Named peers; note FY->LTM peer swings> | <Med> | <Strong / Model-Driven / Watchpoint + ODM vs. owned PP&E> [Filings] |
| Debt/Eq, Gross & Net Debt/EBITDA, CFO/Debt, FFO/Debt & EBIT/Int | <Val> | <Named peers; star FY fallbacks> | <Med> | <Strong / Watchpoint + static balance sheet vs. cash-flow coverage> [Filings] |
| CapEx/D&A, CapEx % Rev, Sloan Accrual & Altman Z'' | <Val> | <Named peers; exempt Z'' for banks/insurers> | <Med> | <Healthy / Watchpoint + mixed-period Sloan check & Z'' zone> [Filings] |

#### Multi-year ratio trajectories and future CEO/CFO monitoring triggers (Zone C)

Evaluate every ratio showing multi-year drift, LTM inflection, or EBIT basis break in Section `5E` of `financial_anatomy_tables.md`. Respect metric polarity (`health_direction`: falling `Net Debt/EBITDA` is improving, whereas rising `Sloan Accrual` or `DIO` is deteriorating), anchor seasonal metrics (such as Finished Goods share) to same-period historical norms (`H1 vs. H1` or `FY vs. FY`), and phrase every Zone-C watchpoint as a **neutral two-way trigger (`>= X` clears; `<= Y` escalates)** anchored to cited debt covenants, credit-agency thresholds, or observed historical bands (never AI-invented cutoffs) with zero predictive wording ("once X normalizes", "will recover") or Zone-D forecasts [2, 3].

| Ratio & multi-year path (FY to LTM) | Trajectory verdict (good or bad & why) | What CEO and CFO must pay attention to in upcoming filings (two-way Zone-C trigger) |
| :--- | :--- | :--- |
| <Ratio: Start -> FY -> LTM> | <Improving / Deteriorating / Benign shift / Basis break + causal mechanism> | <Exact observable metric, filing note, clear threshold (`>= X`), and escalation threshold (`<= Y`)> [Filings] |

### Management capital expenditure plans, contractual commitments, and financing plans (Zone B)

Document disclosed capital expenditure commitments under `SEC Reg S-K Item 303(b)(1)` and `IAS 16.74(c)`, named expansion projects, undrawn committed credit facilities, shelf registrations, announced bond or loan issuances, covenant headroom, and the observed Sources-versus-Uses liquidity cushion from `company_anatomy.json["capital_plan"]` [Form 10-K, Item 7 and Commitments Note; Interim Filing]. Attribute every commitment strictly to management filings, keep phrasing historical, and never write agent projections or `FY20XXE` estimates.

| Project or commitment | Disclosed amount | Timeframe | Purpose | Funding source | Filing citation |
| :--- | ---: | :--- | :--- | :--- | :--- |
| <Named factory, fab, or data-center build> | <Amount> | <Disclosed window> | <Capacity expansion or R&D> | <Internal cash or project debt> | [Item 7; IAS 16.74(c) Note] |
| <Contractual capital commitments total> | <Amount> | <Disclosed window> | <Binding equipment and construction orders> | <Operating cash flow and cash> | [Commitments Note] |

| Facility or financing plan | Capacity or amount | Status | Maturity or window | Terms and covenant headroom | Filing citation |
| :--- | ---: | :--- | :--- | :--- | :--- |
| <Revolving credit facility or term loan> | <Amount> | <Undrawn committed or refinancing watch> | <YYYY-MM> | <Margin, covenants, and observed headroom> | [Debt Note; 10-Q] |
| <Shelf registration or announced issuance> | <Amount> | <Shelf registered or announced issuance> | <YYYY-MM> | <Stated use of proceeds and seniority> | [Form S-3; 8-K or HKEX Filing] |

- **Observed sources versus uses liquidity cushion (Zone B).** Compare current cash plus undrawn committed facilities against contractual capital commitments and near-term scheduled debt maturities from `capital_plan["sources_vs_uses_note"]` without making forward earnings or cash-flow forecasts [Item 7 Liquidity and Capital Resources; Debt Note].

- Tax architecture: effective tax rate bridge, domestic versus foreign pre-tax income, valuation allowances, and ASU 2023-09 cash income taxes paid disaggregated by jurisdiction [Form 10-K, FY<YYYY>, Income Tax Note].
- Historical 5 to 10 year capital allocation scorecard (Mauboussin framework) with full Sources-versus-Uses reconciliation: cumulative cash sources (`CFO`, equity issuance, net debt flow) reconciled explicitly to cumulative uses (`CapEx`, cash M&A, dividends, gross share repurchases, and net financial investments plus cash build) [SEC XBRL CompanyFacts; Form 10-K, Item 8].
- **IFRS 9 instrument terminology and lease additivity.** Classify investments under active `IFRS 9` categories (`FVTPL`, `FVOCI`, `Amortized Cost`, never superseded IAS 39 `AFS`), reconcile gross inventory tiers minus valuation allowance to net inventory, and verify that Chart `07` never double-counts `IFRS 16` / `ASC 842` leases already included inside `Total Debt`.

![Figure 2b: Cash conversion cycle and cumulative historical capital allocation (Source: Annual Filings; company_anatomy.json)](charts/02b_working_capital_capalloc.png)

- M&A and goodwill scorecard: ASC 805 purchase price allocations, ASC 350 segment goodwill rollforwards, and cumulative impairment write-downs [Form 10-K, FY<YYYY>, Acquisitions and Goodwill Notes].

## Pillar 9: Ownership, governance, executive incentives, organization, and credibility

- **BODS Ownership Graph and control wedge.** Detail >5% beneficial holders, founder holdings, pledged shares, voting versus economic share-class ratios (`ControlEdge.voting_pct` versus `economic_pct`, `wvr_control_wedge_pp`, `vote_to_econ_ratio`), and Form 4 insider activity (noting March 18, 2026 HFIAA Section 16(a) applicability and Exemptive Order Release No. 34-104931 status for FPIs, UK PSCs, or HKEX SFO Part XV filings) [DEF 14A, Item 403; Form 4; 20-F Item 7; company_anatomy.json].

![Figure 9: Economic ownership versus voting control wedge and C-suite leadership tenure profile (Source: Annual Report; Proxy or SFO Part XV; company_anatomy.json)](charts/09_management_governance.png)

### Executive leadership team dossier

| Name | Role | Age | Tenure | Prior career pedigree | Operating mandate | Pay and equity alignment |
| :--- | :--- | :---: | :---: | :--- | :--- | :--- |
| <CEO or Founder> | <Title> | <Age> | <Years> | <Prior firms and operating roles> | <Group strategy and capital allocation> | <Total pay; % equity; shares held> [DEF 14A or 20-F Item 6] |
| <CFO, COO, or BU Head> | <Title> | <Age> | <Years> | <Prior firms and operating roles> | <P&L, finance, or platform mandate> | <Total pay; % equity; shares held> [DEF 14A or 20-F Item 6] |

### Board of Directors and governance committees

| Name | Role and independence | Tenure | Committees | External commitments |
| :--- | :--- | :---: | :--- | :--- |
| <Chair or Lead Director> | <Executive or Independent> | <Years> | <Audit, Comp, Nominating> | <Other public boards and affiliations> [DEF 14A or Annual Report] |
| <Audit Committee Chair> | Independent (Audit financial expert) | <Years> | <Audit (Chair), Risk> | <Other public boards and affiliations> [DEF 14A or Annual Report] |

- Governance controls: board independence, audit committee financial experts, combined versus split CEO and Chair roles, related-party transactions (`Item 404`, `ASC 850`, HKEX Chapter 14A), clawback policy (`Exhibit 97`), and insider trading policy (`Item 408(b)` and `Exhibit 19`) [DEF 14A; Exhibit 19; Exhibit 97].
- Executive incentive mechanics: Reg S-K Item 402(v)(6) tabular list of 3 to 7 most important financial performance measures, annual bonus and PSU or RSU metric weights, CEO pay ratio (`Item 402(u)`), and Say-on-Pay vote support (`Form 8-K Item 5.07`) [DEF 14A, Item 402; Form 8-K].
- **Decision culture, founder style, executive turnover, and succession bench.** Document observed founder or CEO operating cadence, centralized versus decentralized business-unit autonomy, C-suite and director departures or additions over the past 3 to 5 years (`Form 8-K Item 5.02` or annual report disclosures), and named internal succession candidates for core operating roles [DEF 14A; Form 8-K Item 5.02; Annual Report].
- Organization and hiring signals: Grove functional versus mission-oriented hybrid structure, Item 101(c)(2)(ii) human capital disclosures, ASC 718 SBC overhang and unrecognized cost, public ATS open-requisition distribution by function and geography (with open-req and ghost-job caveats), and DOL H-1B or Form 5500 signals where available [Form 10-K, Item 1 and SBC Note; ATS Job Board].

### Retrospective credibility stagger chart

Align 3 to 5 historical fiscal years of management's initial disclosed targets (Zone B) against realized audited actuals (Zone A) to evaluate internal forecasting visibility without making a forward projection [Form 8-K Ex 99.1; Form 10-K].

| Fiscal year | Metric | Initial management target (Zone B) | Realized actual (Zone A) | Variance | Citation |
| :---: | :--- | :--- | :--- | :---: | :--- |
| FY<YYYY-3> | <Metric> | <Disclosed guidance> | <Audited result> | <Delta> | [8-K Ex 99.1; 10-K] |
| FY<YYYY-2> | <Metric> | <Disclosed guidance> | <Audited result> | <Delta> | [8-K Ex 99.1; 10-K] |
| FY<YYYY-1> | <Metric> | <Disclosed guidance> | <Audited result> | <Delta> | [8-K Ex 99.1; 10-K] |

## Pillar 10: Structural risks, legal perimeter, and blind-spot register

- Item 1A or Item 3D year-over-year risk diff: paragraph Jaccard similarity counts (`added_count`, `removed_count`, `modified_count`), Loughran-McDonald negative and litigious word rate changes per 1,000 words (`negative_delta`, `litigious_delta`), and the most material newly added or removed risk paragraphs [company_anatomy.json; Form 10-K Item 1A].
- Legal, antitrust, regulatory, and accounting perimeter: Reg S-K Item 103 proceedings, Form 10-Q Part II Item 1 and Item 1A interim legal and risk updates, ASC 450 accrued probable versus unaccrued reasonably possible loss ranges, operational Form 8-K events (Items 1.02, 1.05, 2.04, 2.05, 2.06, 4.01, 4.02), DOJ press releases, CourtListener federal dockets, and entity-resolution audit rejections (`registries.<source_id>.rejected_count` and `rejected_samples`) [Form 10-K Item 3; Form 10-Q Part II; Form 8-K; company_anatomy.json].

### Blind-Spot Register: what public data cannot see

> [!WARNING]
> Every source marked `skipped_no_key`, `unavailable_tier_c`, or `error` in `coverage_manifest.json` (and `company_anatomy.json["coverage"]`) must appear by name in the table below. Include structural private-data limits that no public filing reveals.

| Source or operating domain | Access tier and state | What public data cannot see | Analytical impact |
| :--- | :--- | :--- | :--- |
| <Manifest source_id and label> | <tier and state> | <Specific missing signal> | <Which pillar relies on partial or proxy evidence> |
| Internal unit economics and customer contracts | Structural private limit | SKU-level gross margins, real-time cohort churn, and unredacted SLA or rebate clauses | Caps precision in Pillars 2, 3, and 4 |
| Non-significant subsidiaries and private affiliates | Reg S-X Rule 1-02(w) (<10% test) | Standalone P&Ls of omitted subsidiaries and <10% equity-method investments | Caps legal-entity granularity in Pillars 1 and 8 |

## Sources

| Ref | Source |
| :---: | :--- |
| [1] | Primary Annual Report (`Form 10-K`, `Form 20-F`, or HKEX/UK/JP/EU Annual Report, audited FY<YYYY>) |
| [2] | Latest Quarterly or Interim Filing (`Form 10-Q`, `Form 6-K`, or H1/Q3 Interim Results, unaudited) |
| [3] | `company_anatomy.json` and `coverage_manifest.json` (compiled bitemporal XBRL, Yahoo Finance, FX-adjusted peer series, and Tier-A registries) |
| [4] | Proxy Statement (`DEF 14A`), SFO Part XV / Companies House PSCs, and debt offering circulars |
| [5] | Calendarized peer primary filings and ECB/Frankfurter IAS 21 period-average FX rates |
```

## PDF layout and auditor-compatibility rules

Editorial rule for every section: report what happened, who said it, what the evidence supports, and what remains unknown. Separate filing-reported amounts from calculated assumptions, and identify unexplained historical variances rather than inventing causes by default.

Follow these exact rules so `scripts/audit_report.py` passes with zero errors and zero warnings and `scripts/render_pdf.py` produces clean pagination:

1. **Page 1 Title Page, programmatic integrity box, clickable Index, and Cover H1 handling.** Start the file with `# <Company Name> (<TICKER>): Founder and CEO operating anatomy`. For multi-section reports (`>= 2` Level-2 `##` headings), `scripts/render_pdf.py` automatically renders a dedicated **Page 1 Title Page** with the navy hero cover, metadata bar, epistemic scope notice, programmatic **Evidence & Integrity Summary** box (when bound with `--audit-json`, or an explicit draft warning when unbound), and a **clickable Report Index** listing every Level-2 section (`Executive Anatomy Card`, `Pillar 1` through `Pillar 10`, and `Sources`) with exact two-pass page numbers plus PDF sidebar outline bookmarks, starting the report body cleanly on Page 2 while suppressing a duplicate leading H1. Pass `--release --audit-json research_output/<TICKER>/audit_report.json` for release builds so SHA-256 artifact hashes are verified before writing any PDF. Pass `--no-title-page` only if you want a compact single-flow header without a cover page.
2. **Numbered citations and `## Sources` registry.** Keep inline citations compact by labeling every source numerically (`[1]`, `[1, 3]`) and listing each full source description once in the trailing `## Sources` table (`| Ref | Source |`). Every substantive prose paragraph or list item containing 2 or more numeric assertions (currency amounts, percentages, `bps`, or `pp`) must carry an inline citation `[N]`. `scripts/audit_report.py` enforces at least 10 citations report-wide, at least 1 per pillar, and zero dangling citation numbers (`SOURCES_SECTION_MISSING` and `CITATION_DANGLING_NUMBER` fail audit). Plain Markdown links `[label](https://...)`, GitHub alerts `[!IMPORTANT]`, and structural flags like `[Basis]` do not count as citations. In the compiled PDF, every `[N]` renders as a clickable internal link jumping directly to entry `[N]` in `## Sources`; legacy verbose `[Source A; Source B]` reports without `## Sources` are also auto-converted on PDF compilation unless `--no-auto-number-citations` is passed.
3. **Table column limit.** Keep tables to 7 or fewer columns whenever possible. `render_pdf.py` shrinks table typography to 7.2pt at 7 to 8 columns and 6.7pt at 9 or more columns. Split wide multi-year financial tables into two focused tables (Income and Margins in one table, Cash Flow and Balance Sheet in another).
4. **Short headers and numeric alignment.** Keep column headers short (1 to 3 words) and use Markdown alignment markers (`:---` for text, `---:` for numbers, `:---:` for compact flags).
5. **Explicit table scales and period labels.** Put the unit scale in the table header or the line immediately above the table (for example, `($ in millions)` or `($ in billions)`) and label the latest fiscal year column (`FY2025`), latest quarter, and LTM row explicitly. `scripts/audit_report.py` uses those hints to verify latest-FY Revenue, EBIT, CFO, CapEx, Statement FCF, Cash, and Total Debt plus latest-quarter Revenue and LTM Revenue against `company_anatomy.json`.
6. **Callout blockquotes.** Use standard blockquotes (`>`) for key structural insights (teal accent bar). Use `> [!IMPORTANT]` or `> [!WARNING]` for scope boundaries and blind-spot callouts (amber alert box).
7. **ASCII-safe punctuation, no inline highlight boxes, semantic numeric colors, and italics.** Use straight quotes (`"` and `'`), plain comparison operators (`>=`, `<=`, `!=`, `->`), zero em dashes, zero en dashes, and zero decorative emojis. Do not wrap numbers or prose references in inline code backticks (`scripts/render_pdf.py` renders even residual single-backtick spans as clean italic text with no background highlight box and no monospace font). Instead, apply two clean typographic conventions:
   - **Semantic color coding for numbers (`{{good:...}}` and `{{bad:...}}`).** Before coloring any number, first evaluate whether that figure is favorable (good / bullish operating or financial signal) or unfavorable (bad / bearish operating or financial signal) based on metric polarity, trend, peer benchmark, and business context. **Never** map `+` or `-` signs mechanically to green or red. Examples: a negative Cash Conversion Cycle (`{{good:-18.6d}}`), negative Net Debt/EBITDA (`{{good:-1.63x}}`), or declining OpEx ratio (`{{good:-1.1pp}}`) is **green** (`{{good:...}}`); an inventory surge while revenue falls (`{{bad:+145.7%}}`), a DIO jump (`{{bad:+32.2d}}`), a positive CCC flip (`{{bad:+10.5d}}`), a rising Sloan accrual ratio (`{{bad:+8.6%}}`), or a rising short-term debt share (`{{bad:38.6%}}`) is **red** (`{{bad:...}}`). Leave neutral baselines, dates, share or unit counts without a directional verdict, scale-only balances, and ambiguous figures in plain text. Put `[N]` citations outside tags (`{{bad:-5.2%}} [1]`). Both `**{{good:...}}**` and `{{good:**...**}}` render bold colored text; `scripts/audit_report.py` strips semantic tags transparently before tie-out, citation, Zone-D, and evidence-map checks and warns on unclosed tags (`MALFORMED_COLOR_TAG`). `render_pdf.py` enforces WCAG AA+ (`>= 4.5:1`) contrast for green and red text across light body/table rows, dark navy headers, and amber callouts, and prints a color-coding legend in the Page 1 footer box.
   - **Italics for non-numeric references (`*...*`).** Use standard Markdown italics (not backticks or highlights) for sources, dates, file names, product names, functions, methods, tickers, credit-rating codes, and technical identifiers (for example, `*HKEXnews*`, `*2026-09-30*`, `*company_anatomy.json*`, `*four_quarter_sum*`, `*1810.HK*`). Avoid nesting `*...*` inside an already italicized lead-in sentence. `render_pdf.py` targets WinAnsiEncoding Helvetica fonts, soft-wraps long underscored identifiers (`>= 14` characters) at underscores in narrow table columns, and truncates running headers at word boundaries.

### Chart image embedding rules

1. **Standalone Markdown image syntax.** Place each chart on its own line with blank lines above and below: `![Figure N: Descriptive caption (Source: Filing, Period)](charts/<filename>.png)`. Never indent an image line inside a bullet item or paragraph because `render_pdf.py` only parses standalone image lines into framed figure cards.
2. **Caption punctuation.** Never put square brackets `[...]` inside the alt-text caption. Both `audit_report.py` and `render_pdf.py` close alt text at the first `]`. Put source attribution inside parentheses in the caption and place bracketed `[Source, Period]` citations in the surrounding prose or table rows.
3. **Relative path resolution.** Keep chart paths relative to `ceo_company_report.md` (`charts/<filename>.png`). Both `audit_report.py` and `render_pdf.py` resolve relative paths against the report's parent folder (or `--base-dir` in `render_pdf.py`).
4. **Zero Zone-D terms.** Keep forecasts, valuation multiples, price targets, and ratings out of `overlay.json`, `company_anatomy.json`, chart titles, axis labels, and Markdown captions. `CompanyAnatomy` rejects Zone-D phrases at validation time, `render_charts.py` runs `assert_no_zone_d`, and `audit_report.py` scans every image caption alongside report prose.
5. **Omit unverified optional charts.** Leave unverified fields unset in `overlay.json` so `compile_dossier.py` and `render_charts.py` skip those PNG files rather than plotting invented numbers. Remove any matching Markdown image line from `ceo_company_report.md` so no missing path triggers `CHART_MISSING_FILE`.
6. **Human-readable company names only on charts.** Display clean company names on every chart title, subtitle, legend, and line endpoint label and never display ticker symbols. Label Figure 6 explicitly with its `IAS 21` FX-adjusted comparison currency (or same-currency or native-currency fallback).
7. **Required visual families.** Keep at least one valid chart in each of the seven families enforced by `audit_report.py --require-charts` (up to 12 figures total). The seven families are `historical_trends` (Figures 1, 2, 2b, and 3), `quarterly_momentum` (Figure 1b in Pillar 3), `geographic_distribution` (Figure 4 in Pillar 2 or Pillar 4), `competitor_and_comp_trends` (Figures 5 and 6 in Pillar 5), `capital_structure` (Figures 7 and 7b in Pillar 8), `company_structure` (Figure 8 in Pillar 1), and `management_governance` (Figure 9 in Pillar 9).
