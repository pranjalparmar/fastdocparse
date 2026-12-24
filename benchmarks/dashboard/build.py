#!/usr/bin/env python3
"""Build the Markdown + SVG benchmark dashboard under docs/benchmarks/ and README preview."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.dashboard import charts, extra_pages, report_pages, validation  # noqa: E402
from benchmarks.dashboard.common import load_json  # noqa: E402

REPORT_EVAL = report_pages.REPORT_EVAL
REPORT_FUNSD = report_pages.REPORT_FUNSD
REPORT_CORD_TEST = extra_pages.REPORT_CORD_TEST
REPORT_CORD_VALIDATION = extra_pages.REPORT_CORD_VALIDATION
REPORT_CORD_SWEEP = extra_pages.REPORT_CORD_SWEEP
REPORT_CORD_DIAG = extra_pages.REPORT_CORD_DIAG
REPORT_CTDAR = extra_pages.REPORT_CTDAR


def load_dashboard_data(root: Path = ROOT) -> tuple[dict[str, Any], dict[str, Any]]:
    data = {
        "eval": load_json(root, f"reports/{REPORT_EVAL}"),
        "funsd": load_json(root, f"reports/{REPORT_FUNSD}"),
        "cord_test": load_json(root, f"reports/{REPORT_CORD_TEST}"),
        "cord_validation": load_json(root, f"reports/{REPORT_CORD_VALIDATION}"),
        "cord_sweep": load_json(root, f"reports/{REPORT_CORD_SWEEP}"),
        "cord_diag": load_json(root, f"reports/{REPORT_CORD_DIAG}"),
        "ctdar": load_json(root, f"reports/{REPORT_CTDAR}"),
    }
    status = load_json(root, "benchmarks/dashboard/status.json")
    status_errors = validation.validate_status_data(status)
    if status_errors:
        raise ValueError("Invalid status.json:\n" + "\n".join(status_errors))
    manifest_errors = validation.validate_manifest_file(
        root, root / "benchmarks" / "dashboard" / "submission.example.json"
    )
    if manifest_errors:
        raise ValueError(
            "Invalid submission.example.json:\n" + "\n".join(manifest_errors)
        )
    return data, status


def build_outputs(root: Path = ROOT) -> dict[str, str]:
    data, status = load_dashboard_data(root)
    readme_path = root / "README.md"
    readme_text = readme_path.read_text(encoding="utf-8")
    return {
        "README.md": report_pages.apply_readme_preview(readme_text),
        "docs/benchmarks/README.md": report_pages.render_overview_page(data, status),
        "docs/benchmarks/eval-set.md": report_pages.render_eval_page(data),
        "docs/benchmarks/funsd.md": report_pages.render_funsd_page(data),
        "docs/benchmarks/cord-v2.md": extra_pages.render_cord_page(data),
        "docs/benchmarks/ctdar.md": extra_pages.render_ctdar_page(data),
        "docs/benchmarks/submissions.md": extra_pages.render_submissions_page(root),
        "docs/benchmarks/assets/readme-preview.svg": (
            charts.render_readme_preview_svg(data)
        ),
        "docs/benchmarks/assets/overview.svg": charts.render_overview_svg(data),
        "docs/benchmarks/assets/eval-set-accuracy.svg": (
            charts.render_eval_accuracy_svg(data["eval"])
        ),
        "docs/benchmarks/assets/eval-set-outcomes.svg": (
            charts.render_eval_outcomes_svg(data["eval"])
        ),
        "docs/benchmarks/assets/funsd-metrics.svg": (
            charts.render_funsd_metrics_svg(data["funsd"])
        ),
        "docs/benchmarks/assets/funsd-doc-f1.svg": (
            charts.render_funsd_histogram_svg(data["funsd"])
        ),
        "docs/benchmarks/assets/cord-v2-baselines.svg": (
            charts.render_cord_baselines_svg(
                data["cord_test"], data["cord_validation"]
            )
        ),
        "docs/benchmarks/assets/cord-v2-cer.svg": charts.render_cord_cer_svg(
            data["cord_test"], data["cord_validation"], data["cord_sweep"]
        ),
        "docs/benchmarks/assets/cord-v2-sweep.svg": charts.render_cord_sweep_svg(
            data["cord_sweep"], data["cord_validation"]
        ),
        "docs/benchmarks/assets/ctdar-counts.svg": charts.render_ctdar_counts_svg(
            data["ctdar"]
        ),
    }


def write_outputs(root: Path, outputs: dict[str, str]) -> None:
    for relative, content in outputs.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)


def stale_outputs(root: Path, outputs: dict[str, str]) -> list[str]:
    stale = []
    for relative, content in outputs.items():
        path = root / relative
        if not path.is_file():
            stale.append(relative)
            continue
        if path.read_text(encoding="utf-8") != content:
            stale.append(relative)
    return stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=ROOT,
        help="Repository root (defaults to this checkout).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if any generated dashboard file is missing or stale.",
    )
    action = parser.add_mutually_exclusive_group()
    action.add_argument(
        "--validate-submission",
        metavar="MANIFEST",
        help="Validate a submission manifest JSON file and exit.",
    )
    action.add_argument(
        "--hash-artifact",
        metavar="REPORT",
        help="Print the portable SHA-256 hash for a report artifact and exit.",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    if args.hash_artifact:
        artifact_path = Path(args.hash_artifact).resolve()
        try:
            print(validation.artifact_sha256(artifact_path))
        except OSError as exc:
            print(f"Could not hash artifact: {exc}", file=sys.stderr)
            return 1
        return 0
    if args.validate_submission:
        manifest_path = Path(args.validate_submission).resolve()
        errors = validation.validate_manifest_file(root, manifest_path)
        if errors:
            print("Submission manifest is invalid:", file=sys.stderr)
            for error in errors:
                print(f"  - {error}", file=sys.stderr)
            return 1
        print(f"Submission manifest is valid: {manifest_path}")
        return 0
    try:
        outputs = build_outputs(root)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(f"Could not build dashboard: {exc}", file=sys.stderr)
        return 1
    if args.check:
        stale = stale_outputs(root, outputs)
        if stale:
            print("Dashboard files are missing or stale:", file=sys.stderr)
            for relative in stale:
                print(f"  - {relative}", file=sys.stderr)
            print("Run: python benchmarks/dashboard/build.py", file=sys.stderr)
            return 1
        print(f"Dashboard is up to date ({len(outputs)} files).")
        return 0
    write_outputs(root, outputs)
    print(f"Wrote {len(outputs)} generated dashboard files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
