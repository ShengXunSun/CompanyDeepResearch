#!/usr/bin/env python3
"""CLI wrapper for the company-deep-research v2 structure, Zone-D, citation-presence, causal-discipline, and dossier tie-out auditor."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from cdr.auditor import AuditResult, audit_report_markdown, render_data_integrity_markdown  # noqa: E402
from cdr.io_utils import atomic_write_json, atomic_write_text  # noqa: E402


def _load_json(path: Path, label: str) -> Any:
    if not path.is_file():
        raise FileNotFoundError(f"{label} file not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _rel_display(path: Path, base_dir: Path) -> str:
    resolved = path.resolve()
    try:
        return resolved.relative_to(base_dir.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _build_artifact_hashes(
    report_path: Path,
    base_dir: Path,
    result: AuditResult,
    *,
    anatomy_path: Path | None = None,
    evidence_map_path: Path | None = None,
) -> dict[str, Any]:
    hashes: dict[str, Any] = {
        "report_md_path": _rel_display(report_path, base_dir),
        "report_md_sha256": _sha256_file(report_path),
    }
    if anatomy_path is not None and anatomy_path.is_file():
        hashes["anatomy_path"] = _rel_display(anatomy_path, base_dir)
        hashes["anatomy_json_sha256"] = _sha256_file(anatomy_path)
    if evidence_map_path is not None and evidence_map_path.is_file():
        hashes["evidence_map_path"] = _rel_display(evidence_map_path, base_dir)
        hashes["evidence_map_sha256"] = _sha256_file(evidence_map_path)
    charts_sha256: dict[str, str] = {}
    for emb in result.embedded_charts:
        if not emb.get("exists"):
            continue
        raw_ps = str(emb.get("path") or "").strip()
        if not raw_ps:
            continue
        raw_p = Path(raw_ps)
        chart_file = raw_p if raw_p.is_absolute() else (base_dir / raw_p)
        if chart_file.is_file():
            charts_sha256[raw_ps] = _sha256_file(chart_file)
    hashes["charts_sha256"] = charts_sha256
    return hashes


def _coerce_coverage(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    if isinstance(raw, dict):
        for key in ("coverage", "source_manifest", "manifest", "sources"):
            if isinstance(val := raw.get(key), list):
                return [item for item in val if isinstance(item, dict)]
    raise ValueError("Coverage JSON must be a list of source entries or contain a 'coverage' list.")


def _format_summary(res: AuditResult) -> str:
    di = res.data_integrity_summary
    verified = di.get("dossier_tieouts_verified", 0)
    checked = di.get("dossier_tieouts_checked", 0)
    missing = di.get("dossier_tieouts_missing", 0)
    contradictory = di.get("dossier_tieouts_contradictory", 0)
    excluded = di.get("dossier_tieouts_excluded", 0)
    lines = [
        f"Audit Result: {'PASS' if res.passed else 'FAIL'} | Status: {res.audit_status} | Errors: {res.error_count} | Warnings: {res.warn_count}",
        f"Scope: structure, Zone-D, citation-presence, causal-discipline, and rounding-aware dossier tie-outs ({di.get('semantic_source_verification', 'not_performed_manual_review_required')}).",
        f"Pillars: {len(res.checked_pillars)}/10 | Tie-Outs: verified={verified}/{checked} (missing={missing}, contradictory={contradictory}, excluded={excluded}) | Missing Blind Spots: {len(res.missing_blind_spots)} | Charts: {len(res.embedded_charts)}",
        f"Data Integrity: quant_cited={di.get('quant_paragraphs_with_citation', 0)}/{di.get('quant_paragraphs_total', 0)}, assumptions={di.get('assumption_dependent_items', 0)}, causal_flags={di.get('unsupported_causal_flags', 0)}, zone_d={di.get('zone_d_violations', 0)}, evidence_map={di.get('evidence_passages_located', 0)}/{di.get('evidence_map_claims_total', 0)} located ({di.get('evidence_map_completeness', 'not_provided')})",
    ]
    for f in res.findings:
        loc = ", ".join(p for p in (f.section, f"line {f.line}" if f.line is not None else "") if p)
        lines.append(f"  [{f.severity}] {f.check_id}{f' ({loc})' if loc else ''}: {f.message}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Deterministic structure, Zone-D, citation-presence, causal-discipline, and dossier tie-out auditor for company-deep-research v2."
    )
    parser.add_argument("--report", required=True, type=Path, help="Path to Markdown report file.")
    parser.add_argument("--anatomy", "--dossier", dest="anatomy", type=Path, default=None, help="Optional path to company_anatomy.json (alias: --dossier).")
    parser.add_argument("--coverage", "--manifest", dest="coverage", type=Path, default=None, help="Optional path to standalone coverage JSON.")
    parser.add_argument("--evidence-map", dest="evidence_map", type=Path, default=None, help="Optional path to claim_evidence.json mapping material claims to passages.")
    parser.add_argument("--require-charts", action="store_true", default=False, help="Require all 7 visual families.")
    parser.add_argument("--output", type=Path, default=None, help="Optional path to write audit JSON output.")
    parser.add_argument("--write-integrity-md", dest="write_integrity_md", type=Path, default=None, help="Optional path to write deterministic Data Integrity Markdown table.")
    args = parser.parse_args(argv)

    try:
        if not args.report.is_file():
            raise FileNotFoundError(f"Report file not found: {args.report}")
        report_md = args.report.read_text(encoding="utf-8")
        anatomy = _load_json(args.anatomy, "Anatomy") if args.anatomy else None
        if anatomy is not None and not isinstance(anatomy, dict):
            raise ValueError("Anatomy JSON must be a JSON object.")
        coverage = _coerce_coverage(_load_json(args.coverage, "Coverage")) if args.coverage else None
        evidence_map = _load_json(args.evidence_map, "Evidence Map") if args.evidence_map else None
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    base_dir = args.report.resolve().parent
    result = audit_report_markdown(
        report_md,
        anatomy=anatomy,
        coverage=coverage,
        evidence_map=evidence_map,
        base_dir=base_dir,
        require_charts=args.require_charts,
    )
    hashes = _build_artifact_hashes(
        args.report,
        base_dir,
        result,
        anatomy_path=args.anatomy,
        evidence_map_path=args.evidence_map,
    )
    result = result.model_copy(update={"artifact_hashes": hashes})
    print(_format_summary(result))
    if args.output:
        atomic_write_json(args.output, result)
    if args.write_integrity_md:
        atomic_write_text(args.write_integrity_md, render_data_integrity_markdown(result))
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
