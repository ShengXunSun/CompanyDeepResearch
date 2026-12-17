# CompanyDeepResearch

A standalone, claim-grounded **Founder & CEO Company Operating Anatomy Compiler**, **AIS Epistemic Auditor**, **Institutional PDF Renderer**, and **AI Agent Skill** for global public companies (US domestic, US-listed ADRs and FPIs, UK, Japan, EU, and Hong Kong).

Built on primary regulatory filings and open public agency APIs (`SEC EDGAR`, `Yahoo Finance`, `ECB / Frankfurter FX`, `GLEIF`, `EU ESEF`, `FDIC`, `CFPB`, `openFDA`, `ClinicalTrials.gov`, `EPA ECHO`, `USAspending`, `DOJ`, `NHTSA`, `GitHub`, `Statuspage`, `Apple App Store`, public ATS job boards, plus optional free keys for `UK Companies House`, `Japan FSA EDINET v2`, `USPTO ODP`, `CourtListener`, `DOL OSHA`, `EIA`, and `FRED`).

Instead of generating speculative price targets or generic summaries, `CompanyDeepResearch` breaks down how a business physically and financially operates from first principles: legal and VIE ownership structure, granular current assets and PP&E/factory footprints, quarterly-first P&L and cash-flow momentum, causal Price-Volume-Mix trend diagnostics, IAS 21 FX-adjusted peer comparisons, Dual Operating vs. Total-Capital ROIC, 5-step DuPont and 29 peer-benchmarked CFO ratios, Zone-B CapEx and debt plans, governance and executive incentives, and an explicit Blind-Spot Register of what public data cannot observe.

---

## Strict Four-Zone Epistemic Boundary

Every schema object, chart caption, and report paragraph is validated deterministically against a strict epistemic boundary:

| Zone | Scope | Policy |
| :--- | :--- | :--- |
| **Zone A** | Verifiable historical facts (audited annual filings, unaudited interim/quarterly filings, agency registries) | **Required** (cited inline; every mention tied within half-ULP display rounding to `company_anatomy.json`) |
| **Zone B** | Attributed management commitments (contractual CapEx under `IAS 16.74(c)` / `Reg S-K Item 303(b)(1)`, debt maturity schedules, undrawn facilities, disclosed goals) | **Permitted** only with explicit filing attribution and historical phrasing |
| **Zone C** | Observable structural mechanics, causal trend attribution, peer-median operational/credit verdicts, and bilateral monitoring triggers (`Clears >= X` vs. `Escalates <= Y`) | **Permitted** (strictly non-predictive) |
| **Zone D** | Forward financial forecasts (`FY20XXE`, `projected revenue`), DCF valuations, price targets, and Buy / Hold / Sell ratings | **Forbidden** (blocked at Pydantic model validation, chart export, and report audit time) |

---

## Architecture Overview

```text
Inputs: --ticker  --peers  [--comp-currency USD]  [--pdf <FILING.pdf>]  [--overlay <OVERLAY.json>]
                                          |
                                          v
+---------------------------------------------------------------------------------------------------+
| 1. MULTI-JURISDICTION INGESTION & BITEMPORAL LEDGER (scripts/compile_dossier.py)                  |
|   - SEC EDGAR XBRL + 10-K/10-Q/20-F/6-K/DEF 14A/8-K/Form 4 slicing                                |
|   - Yahoo Finance annual + quarterly fallback, pdfplumber/docling PDF tables with bbox lineage    |
|   - 53 cross-taxonomy metrics (config/taxonomy_map.yaml) + 20 sector blueprints (11 families)     |
|   - Bitemporal deduplication (as_reported_value, is_restated, restatement & taxonomy drift)       |
|   - Probabilistic entity resolution (LEI/CIK/token scoring) across 23 Tier-A agency registries    |
+-----------------------------------------+---------------------------------------------------------+
                                          v
+---------------------------------------------------------------------------------------------------+
| 2. DETERMINISTIC FINANCIAL & DIAGNOSTIC ENGINE (scripts/cdr/metrics.py)                           |
|   - Quarterly/interim-first baseline + IAS 34 mixed-cadence stub LTM normalization                |
|   - Dual ROIC: Operating ROIC (ex-non-operating LT financial inv.) vs. Total-Capital ROIC         |
|   - Granular Asset & PP&E Anatomy (inventory tiers, valuation reserve, CIP %, asset age)          |
|   - IAS 21 period-average & rolling 12-month FX-adjusted symmetric peer calendarization           |
|   - 29 peer-benchmarked CFO ratios (Sections 5A-5D: peer medians, ex-outlier medians, `*` FY      |
|     fallbacks, BS dates, thin/negative-equity guards, bank/insurer exemptions)                    |
|   - Polarity-aware multi-year trajectories & EBIT basis-break sentinels (Section 5E)              |
+-----------------------------------------+---------------------------------------------------------+
                                          v
+---------------------------------------------------------------------------------------------------+
| 3. CANONICAL TRUTH + 12 CHARTS + AIS AUDITOR + INSTITUTIONAL PDF                                  |
|   - company_anatomy.json (validated against Draft 2020-12 JSON Schema, zero Zone D)               |
|   - financial_anatomy_tables.md (Sections 1-8) + collection_brief.md + coverage_manifest.json     |
|   - Up to 12 ticker-free, company-name-only charts across 7 visual families (Altair + Matplotlib) |
|   - scripts/audit_report.py: structure, Zone-D, every-mention half-ULP tie-outs, evidence map     |
|   - scripts/render_pdf.py: release-gated SHA-256 PDF, semantic green/red numbers, italic refs, TOC  |
+---------------------------------------------------------------------------------------------------+
```

---

## Quick Start (CLI Pipeline)

### 1. Install Dependencies (Python >= 3.10)

Using [`uv`](https://docs.astral.sh/uv/) *(recommended, reproducible via committed `uv.lock`)*:

```bash
git clone https://github.com/ShengXunSun/CompanyDeepResearch.git
cd CompanyDeepResearch
uv sync --frozen
```

Or with standard `pip` *(pinned via exported `requirements.txt`)*:

```bash
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

*(Optional)* Install Docling if you want `--prefer-docling` for complex non-US PDF layouts (default uses lightweight `pdfplumber`):

```bash
uv sync --extra docling
```

*(Recommended for US SEC EDGAR)* Copy `.env.example` to `.env`, uncomment `SEC_EDGAR_USER_AGENT` with your own real contact email (`compile_dossier.py` loads `.env` automatically from the working directory or repo root without overwriting exported shell variables and warns once if a placeholder `example.com` header is used on live SEC requests), or export it in your shell. `SEC_EDGAR_USER_AGENT` is sent only to SEC EDGAR (`sec.gov`) and never to other public registries or company status pages:

```bash
# Linux/macOS
export SEC_EDGAR_USER_AGENT="MyResearchApp/1.0 (your-real-email@your-domain.com)"

# Windows PowerShell
$env:SEC_EDGAR_USER_AGENT = "MyResearchApp/1.0 (your-real-email@your-domain.com)"
```

### 2. Compile a Company Dossier (`compile_dossier.py`)

Zero-key US domestic example (`Microsoft` benchmarked against `Apple` and `Alphabet`):

```bash
uv run python .agents/skills/company-deep-research/scripts/compile_dossier.py \
  --ticker MSFT \
  --peers AAPL,GOOGL \
  --output-dir research_output/MSFT
```

Cross-border mixed-currency example (Hong Kong / China, Japan, UK, or EU issuer with IAS 21 USD peer normalization and optional primary filing PDF):

```bash
uv run python .agents/skills/company-deep-research/scripts/compile_dossier.py \
  --ticker 1810.HK \
  --peers AAPL,1211.HK,005930.KS,TSLA \
  --comp-currency USD \
  --output-dir research_output/1810.HK
```

To add verified Zone-A/B overlay disclosures (such as facilities, capital plans, or governance records), copy [`examples/sample_overlay.json`](examples/sample_overlay.json) into `research_output/<TICKER>/overlay.json`, replace every illustrative field with primary-filing facts for your target issuer, set `"target_ticker": "<TICKER>"`, keep explicit `"source"` citations on every curated section and fact, remove `"is_demo"` and `"overlay_kind"`, and pass `--overlay research_output/<TICKER>/overlay.json`. Live compiler runs enforce strict overlay validation (rejecting demo/template overlays, missing or conflicting `target_ticker` / `identity.ticker` / `facts[].ticker`, mixed overlay currencies, and unsourced sections) and apply point-in-time `data_cutoff_date` filtering before bitemporal deduplication.

Outputs written to `research_output/<TICKER>/`:
- `company_anatomy.json`: canonical Pydantic-validated dossier (`schema_version: "2.0"`)
- `financial_anatomy_tables.md`: audited annual, quarterly, LTM, Asset/PP&E Anatomy, 5-Step DuPont, CFO Ratios, Target vs. Peer Ratio Benchmark Matrix (`5D`), Multi-Year Trend & Trajectory Diagnostics (`5E`), FX-Adjusted Peers (`6`), Drift Events (`7`), and Assumptions & Adjustments Register (`8`, annual + LTM)
- `collection_brief.md`: concise CEO/CFO research brief with sector blueprint, trajectory health (`Improving` / `Deteriorating` / `Basis-Break`), entity-resolution rejections, prompt-injection flags, and coverage audit
- `coverage_manifest.json`: Tier A/B/C coverage and blind-spot tracker
- `evidence/slices/`: untrusted-data-wrapped compact filing section extracts (`10-K`, `10-Q`, `20-F`, `DEF 14A`, `8-K`, `6-K`)
- `charts/`: up to 12 PNG figures across all seven visual families (company names only; zero ticker symbols)

### 3. Re-render Charts, Run the Deterministic Audit, and Compile the Release-Gated PDF

```bash
# Re-render charts after updating company_anatomy.json
uv run python .agents/skills/company-deep-research/scripts/render_charts.py \
  --anatomy research_output/<TICKER>/company_anatomy.json \
  --update-anatomy

# Run deterministic structure, Zone-D, citation-presence, causal-inference, and every-mention half-ULP dossier tie-out audit
# Optionally pass --evidence-map research_output/<TICKER>/claim_evidence.json to verify supporting passages against saved evidence
uv run python .agents/skills/company-deep-research/scripts/audit_report.py \
  --report research_output/<TICKER>/ceo_company_report.md \
  --anatomy research_output/<TICKER>/company_anatomy.json \
  --require-charts \
  --output research_output/<TICKER>/audit_report.json

# Compile the release-gated institutional executive PDF (SHA-256 artifact binding, Page 1 Integrity Summary + clickable Index + clickable [N] -> Sources links)
uv run python .agents/skills/company-deep-research/scripts/render_pdf.py \
  --input research_output/<TICKER>/ceo_company_report.md \
  --output research_output/<TICKER>/ceo_company_report.pdf \
  --company "<Company Name>" \
  --ticker "<TICKER>" \
  --jurisdiction "<Jurisdiction>" \
  --archetype "<Sector Blueprint>" \
  --as-of YYYY-MM-DD \
  --anatomy research_output/<TICKER>/company_anatomy.json \
  --audit-json research_output/<TICKER>/audit_report.json \
  --release
```

---

## Using `company-deep-research` as an AI Agent Skill

This repository packages the complete skill at [`.agents/skills/company-deep-research/`](.agents/skills/company-deep-research/SKILL.md) with progressive-disclosure reference guides:
- [`SKILL.md`](.agents/skills/company-deep-research/SKILL.md): 5-step execution workflow and compiler/auditor/PDF contract
- [`references/ten-pillars-template.md`](.agents/skills/company-deep-research/references/ten-pillars-template.md): 10-pillar report skeleton, causal trend evaluation, peer ratio matrix, bilateral Zone-C watchpoints, and PDF layout rules
- [`references/epistemic-guardrails.md`](.agents/skills/company-deep-research/references/epistemic-guardrails.md): Zones A to D statutory boundaries, AIS audit gates, bitemporal lineage, IAS 21 peer FX normalization, accounting effective-date cliffs (`ASU 2023-07`, `ASU 2023-09`, `ASU 2024-03`, `IFRS 18`, `HFIAA`), and cross-border disclosure regimes
- [`schema/company_anatomy.schema.json`](.agents/skills/company-deep-research/schema/company_anatomy.schema.json): Draft 2020-12 JSON Schema for downstream pipeline integration

### Installing the Skill in Your Agent Environment

- **Project-level (Antigravity, Claude Code, Codex, Cursor, or any Agent-Skills workspace):** Keep or copy `.agents/skills/company-deep-research/` into your workspace's `.agents/skills/` directory and install Python dependencies via `uv sync`.
- **Global (machine-wide):** Copy `.agents/skills/company-deep-research/` into your global skills directory (for example, `~/.gemini/config/skills/company-deep-research/` or `~/.claude/skills/company-deep-research/`).

### Example Prompts in Chat
- *"Use `/company-deep-research` on `MSFT` with peers `AAPL,GOOGL,AMZN` and compile the 10-pillar CEO operating anatomy PDF."*
- *"Run `/company-deep-research` on `1810.HK` (`--peers AAPL,1211.HK,005930.KS,TSLA --comp-currency USD`), lead with the latest quarterly/interim filings, compare every financial ratio against peers, and build the audited PDF."*
- *"Use `/company-deep-research` on `7203.T` (`Toyota`) with `--peers TM,BYD,TSLA,HMC` and pass the latest quarterly Kessan Tanshin PDF to `--pdf`."*

---

## Seven Visual Families (Up to 12 Auto-Rendered Charts)

Every chart uses human-readable company names across titles, subtitles, legends, and series labels and never prints ticker symbols:

| Visual family | Figures | Key operational signals |
| :--- | :--- | :--- |
| **1. Historical Trends** | `01`, `02`, `02b`, `03` | Multi-year Revenue/EBIT/Margins, Cash Flow Bridge & 3Y R&D-Cap ROIC, Working Capital CCC through LTM & Cumulative Capital Uses/Retention, Segment Mix & Core CEO KPI |
| **2. Quarterly Momentum** | `01b` | 8-quarter YoY growth inflection, quarterly revenue bars, and margin trajectory through the latest quarter |
| **3. Geographic Distribution** | `04` | Regional market share rankings and 100%-stacked geographic operating mix |
| **4. Competitor & Comp Trends** | `05`, `06` | Multi-arena competitor market share and IAS 21 FX-adjusted calendarized indexed revenue & EBIT margin through LTM |
| **5. Capital Structure & Ratios** | `07`, `07b` | Multi-year + interim Net Cash / Debt & lease-deduped Claims Hierarchy, plus Asset/PP&E Anatomy & DuPont/ROIC/Solvency panel with EBIT basis-break marker |
| **6. Company Structure** | `08` | BODS legal-entity hierarchy, control wedge, VIE contractual links, and Grove hybrid operating divisions |
| **7. Management & Governance** | `09` | Economic ownership vs. voting control wedge and C-suite leadership tenure & pedigree |

---

## Optional API Keys (Zero-Key Default Works Out of the Box)

All core financial compilation, SEC EDGAR ingestion, ECB/Frankfurter IAS 21 FX translation, chart generation, AIS auditing, and PDF rendering run with **zero paid or private API keys**. Optional free keys in [`.env.example`](.env.example) expand Tier-A registry coverage:

| Environment variable | Data source | Default when unset |
| :--- | :--- | :--- |
| `SEC_EDGAR_USER_AGENT` | SEC EDGAR Fair Access header (sent to `sec.gov` only) | Falls back to generic research UA (set your own per SEC policy) |
| `UK_COMPANIES_HOUSE_API_KEY` | UK Companies House (officers, PSCs, charges) | Logged as `skipped_no_key` in Blind-Spot Register |
| `EDINET_API_KEY` | Japan FSA EDINET v2 filings | Logged as `skipped_no_key` in Blind-Spot Register |
| `USPTO_ODP_API_KEY` | USPTO Open Data Portal patent records | Logged as `skipped_no_key` (single-flight lock enforced when set) |
| `COURTLISTENER_TOKEN` | CourtListener federal RECAP dockets | Logged as `skipped_no_key` in Blind-Spot Register |
| `DOL_API_KEY` | US DOL OSHA workplace safety records | Logged as `skipped_no_key` in Blind-Spot Register |
| `OPENFDA_API_KEY` | openFDA higher rate limit | Runs zero-key with standard public rate limit |
| `GITHUB_TOKEN` | GitHub public repo telemetry higher limit | Runs zero-key with standard public rate limit |
| `EIA_API_KEY` | US Energy Information Administration data | Logged as `skipped_no_key` in Blind-Spot Register |
| `FRED_API_KEY` | Federal Reserve Economic Data macro series | Logged as `skipped_no_key` in Blind-Spot Register |

---

## Running the Offline Behavioral Test Suite

The offline test suite runs automatically on GitHub Actions (`.github/workflows/tests.yml`) with zero network calls and validates schema integrity, bitemporal restatements and `overlay_override` drift, point-in-time cutoff filtering, LTM normalization, IAS 21 FX calendarization, Dual ROIC with disclosed annual and LTM assumptions, neutral Altman Z'' bands, peer ratio medians, basis-break protection, strict overlay validation and demo-overlay rejection, untrusted-text sanitization, secret redaction and SEC placeholder UA warnings, EU ESEF missing-LEI guards, `.env` loading, chart generation, every-mention half-ULP global-currency tie-outs, passage-checked evidence maps (including comma-grouped numerals), release-gated SHA-256 PDF binding, numbered citations (`[N]` -> `## Sources`), Page 1 Integrity Summary and Index accuracy, PDF bookmarks/links, semantic `{{good:...}}` / `{{bad:...}}` green/red numeric color coding (polarity-based, no `+`/`-` auto-coloring), highlight-free italic inline formatting, and WCAG PDF contrast:

```bash
uv run python -m unittest discover -s .agents/skills/company-deep-research/scripts/tests -v
```

---

## Disclaimer

This tool produces strictly historical and structural operating research (Zones A, B, and C) from public regulatory filings and open government datasets. It does **not** provide financial forecasts, valuation models, price targets, or investment advice.

## License

MIT License. See [LICENSE](LICENSE).
