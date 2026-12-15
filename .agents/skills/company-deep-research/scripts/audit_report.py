#!/usr/bin/env python3
"""CLI wrapper for the company-deep-research v2 AIS & epistemic report auditor."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from cdr.auditor import AuditResult, audit_report_markdown  # noqa: E402
from cdr.io_utils import atomic_write_json  # noqa: E402


def _load_json(path: Path, label: str) -> Any:
    if not path.is_file():
        raise FileNotFoundError(f"{label} file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _coerce_coverage(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, dict):
        for key in ("coverage", "source_manifest", "manifest", "sources"):
            if isinstance(val := raw.get(key), list):
                return [item for item in val if isinstance(item, dict)]
    raise ValueError("Coverage JSON must be a list of source entries or contain a 'coverage' list.")


def _format_summary(res: AuditResult) -> str:
    verified = sum(1 for t in res.numeric_tieouts if t.get("status") == "verified")
    a = res.ais_summary
    lines = [
        f"Audit Result: {'PASS' if res.passed else 'FAIL'} | Errors: {res.error_count} | Warnings: {res.warn_count}",
        f"Pillars: {len(res.checked_pillars)}/10 | Tie-Outs Verified: {verified}/{len(res.numeric_tieouts)} | Missing Blind Spots: {len(res.missing_blind_spots)} | Charts: {len(res.embedded_charts)}",
        f"AIS: citations={a.get('total_citations', 0)} (pillars={a.get('pillars_with_citations', 0)}/10), quant_cited={a.get('quant_paragraphs_cited', 0)}/{a.get('quant_paragraphs_total', 0)} (uncited={a.get('uncited_quant_paragraphs', 0)}), latest_q={a.get('latest_quarter_verified')}, ltm={a.get('ltm_verified')}, provenance_links={a.get('provenance_links_available', 0)}",
    ]
    for f in res.findings:
        loc = ", ".join(p for p in (f.section, f"line {f.line}" if f.line is not None else "") if p)
        lines.append(f"  [{f.severity}] {f.check_id}{f' ({loc})' if loc else ''}: {f.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AIS claim-level attribution & epistemic auditor for company-deep-research v2.")
    parser.add_argument("--report", required=True, type=Path, help="Path to Markdown report file.")
    parser.add_argument("--anatomy", "--dossier", dest="anatomy", type=Path, default=None, help="Optional path to company_anatomy.json (alias: --dossier).")
    parser.add_argument("--coverage", "--manifest", dest="coverage", type=Path, default=None, help="Optional path to standalone coverage JSON.")
    parser.add_argument("--require-charts", action="store_true", default=False, help="Require all 7 visual families.")
    parser.add_argument("--output", type=Path, default=None, help="Optional path to write audit JSON output.")
    args = parser.parse_args(argv)

    try:
        if not args.report.is_file():
            raise FileNotFoundError(f"Report file not found: {args.report}")
        report_md = args.report.read_text(encoding="utf-8")
        anatomy = _load_json(args.anatomy, "Anatomy") if args.anatomy else None
        if anatomy is not None and not isinstance(anatomy, dict):
            raise ValueError("Anatomy JSON must be a JSON object.")
        coverage = _coerce_coverage(_load_json(args.coverage, "Coverage")) if args.coverage else None
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    result = audit_report_markdown(
        report_md, anatomy=anatomy, coverage=coverage,
        base_dir=args.report.resolve().parent, require_charts=args.require_charts,
    )
    print(_format_summary(result))
    if args.output:
        atomic_write_json(args.output, result)
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
