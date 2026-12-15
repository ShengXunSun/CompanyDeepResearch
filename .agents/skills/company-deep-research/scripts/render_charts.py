"""Thin CLI entrypoint to render all institutional CDR v2 charts from company_anatomy.json."""

from __future__ import annotations

import argparse, json, sys
from pathlib import Path

_DIR = Path(__file__).resolve().parent
if str(_DIR) not in sys.path:
    sys.path.insert(0, str(_DIR))

from cdr.charts import render_all_charts  # noqa: E402
from cdr.io_utils import atomic_write_json  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Render CDR v2 charts from company_anatomy.json.")
    ap.add_argument("--anatomy", required=True, type=Path)
    ap.add_argument("--output-dir", type=Path)
    ap.add_argument("--update-anatomy", action="store_true")
    args = ap.parse_args(argv)
    p = args.anatomy.resolve()
    raw = json.loads(p.read_text(encoding="utf-8"))
    out = (args.output_dir or (p.parent / "charts")).resolve()
    manifest = render_all_charts(raw, out)
    if args.update_anatomy:
        raw["charts"] = manifest
        atomic_write_json(p, raw)
    print(json.dumps({"rendered": len(manifest), "output_dir": str(out), "charts": [m["filename"] for m in manifest]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
