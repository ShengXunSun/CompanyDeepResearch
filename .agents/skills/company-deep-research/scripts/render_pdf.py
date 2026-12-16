#!/usr/bin/env python3
"""CLI wrapper for compiling a company-deep-research Markdown report to institutional PDF."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from cdr.pdf_compiler import render_markdown_to_pdf  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Compile a CEO Company Deep Research Markdown report into an institutional ReportLab PDF."
    )
    parser.add_argument("--input", required=True, type=Path, help="Input Markdown report path.")
    parser.add_argument("--output", required=True, type=Path, help="Output PDF path.")
    parser.add_argument("--company", default=None, help="Company display name for masthead/header.")
    parser.add_argument("--ticker", default=None, help="Ticker symbol for masthead/header.")
    parser.add_argument("--subtitle", default=None, help="Optional subtitle on Page 1 masthead.")
    parser.add_argument("--jurisdiction", default=None, help="Jurisdiction label (e.g. US, UK, JP).")
    parser.add_argument("--archetype", default=None, help="Sector archetype label.")
    parser.add_argument(
        "--as-of", dest="as_of_date", default=None,
        help="Optional data cut-off date displayed on the masthead and running header (e.g. 2026-06-30).",
    )
    parser.add_argument(
        "--base-dir", type=Path, default=None,
        help="Base directory for resolving relative embedded image paths (defaults to input Markdown parent).",
    )
    parser.add_argument(
        "--allow-missing-images", action="store_true", default=False,
        help="Render an amber warning callout instead of failing when an embedded chart image is missing.",
    )
    parser.add_argument(
        "--no-title-page", action="store_true", default=False,
        help="Disable the automatic Page 1 Title Page + clickable Index.",
    )
    parser.add_argument(
        "--no-auto-number-citations", action="store_true", default=False,
        help="Keep verbose inline [Source] brackets as-is instead of auto-converting to numbered [1] citations + Sources.",
    )
    parser.add_argument(
        "--audit-json", dest="audit_json", type=Path, default=None,
        help="Path to audit_report.json to verify against Markdown SHA-256 and bind the integrity summary onto Page 1.",
    )
    parser.add_argument(
        "--release", action="store_true", default=False,
        help="Enforce strict release gate (requires --audit-json with 0 errors and exact SHA-256 matches for Markdown, dossier, evidence map, and charts).",
    )
    parser.add_argument(
        "--anatomy", type=Path, default=None,
        help="Optional path override for company_anatomy.json during --release hash verification.",
    )
    parser.add_argument(
        "--evidence-map", dest="evidence_map", type=Path, default=None,
        help="Optional path override for claim_evidence.json during --release hash verification.",
    )
    args = parser.parse_args(argv)

    if args.release and args.audit_json is None:
        print(
            "Error: --release requires --audit-json pointing to a passing audit_report.json.",
            file=sys.stderr,
        )
        return 1

    try:
        meta = render_markdown_to_pdf(
            args.input,
            args.output,
            company_name=args.company,
            ticker=args.ticker,
            subtitle=args.subtitle,
            jurisdiction=args.jurisdiction,
            archetype=args.archetype,
            as_of_date=args.as_of_date,
            base_dir=args.base_dir,
            allow_missing_images=args.allow_missing_images,
            include_title_page=False if args.no_title_page else None,
            auto_number_citations=not args.no_auto_number_citations,
            audit_json_path=args.audit_json,
            is_release=args.release,
            anatomy_path=args.anatomy,
            evidence_map_path=args.evidence_map,
        )
    except Exception as exc:
        print(f"Error rendering PDF: {exc}", file=sys.stderr)
        return 1

    mode_tag = " [release gate verified]" if args.release else (" [audit-bound draft]" if args.audit_json else "")
    print(f"Rendered {meta['pages']} pages ({meta['bytes']} bytes){mode_tag} -> {meta['output_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
