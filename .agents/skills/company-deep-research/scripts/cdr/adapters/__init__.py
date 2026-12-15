"""Financial ingestion adapters emitting canonical BitemporalFact + ProvenanceRecord."""

from .fx_rates import fetch_annual_average_fx_rates, fetch_latest_fx_rate
from .pdf_parser import parse_accounting_number, parse_financial_pdf, parse_period_header
from .sec_edgar import (
    EdgarAdapter,
    compute_risk_diff,
    extract_bitemporal_facts,
    slice_html_filing,
)
from .yfinance_adapter import extract_yfinance_facts_from_dfs, fetch_yfinance_data

__all__ = [
    "EdgarAdapter",
    "compute_risk_diff",
    "extract_bitemporal_facts",
    "extract_yfinance_facts_from_dfs",
    "fetch_annual_average_fx_rates",
    "fetch_latest_fx_rate",
    "fetch_yfinance_data",
    "parse_accounting_number",
    "parse_financial_pdf",
    "parse_period_header",
    "slice_html_filing",
]
