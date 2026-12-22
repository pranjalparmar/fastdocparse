#!/usr/bin/env python3
"""Run paired extraction configs against the synthetic eval set.

Compares the legacy text/OCR route with the opt-in structured PDF path on the
same documents and ground truth. The harness records per-field outcomes
(match / missing / hallucination / mismatch), grounding flags, list-cell
recall, evidence coverage, and wall-clock time. It does not call an LLM for
the legacy vs structured decision itself; both variants use the same model.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import json
import platform
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable

from openai import OpenAI

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastdocparse.config import ExtractionConfig  # noqa: E402
from fastdocparse.llm_client import LLMClient  # noqa: E402
from fastdocparse.parser import DocumentParser  # noqa: E402
from fastdocparse.schema import Field, Schema  # noqa: E402

VARIANTS: dict[str, dict[str, bool]] = {
    "legacy": {"structured_pdf": False, "include_evidence": False},
    "structured": {"structured_pdf": True, "include_evidence": False},
    "structured+evidence": {"structured_pdf": True, "include_evidence": True},
}


class _BenchmarkLLMClient(LLMClient):
    """LLMClient with a benchmark-configurable HTTP timeout for slow local models."""

    def __init__(
        self,
        *,
        request_timeout: float,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ):
        super().__init__(base_url=base_url, api_key=api_key, model=model)
        self.client = OpenAI(
            base_url=self.base_url,
            api_key=self.api_key,
            timeout=request_timeout,
        )


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _normalize_string(value: str) -> str:
    return " ".join(value.split()).strip()


_NUMBER_RE = re.compile(r"-?\d[\d,]*\.?\d*")


def _to_number(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = _NUMBER_RE.search(value.strip())
        if match is None:
            return None
        try:
            return float(match.group(0).replace(",", ""))
        except ValueError:
            return None
    return None


def _scalar_equal(expected: Any, actual: Any, field: Field) -> bool:
    if field.is_numeric:
        expected_number = _to_number(expected)
        actual_number = _to_number(actual)
        if expected_number is not None and actual_number is not None:
            return abs(expected_number - actual_number) <= 0.01
        return False
    if field.is_date:
        return isinstance(actual, str) and _normalize_string(actual) == _normalize_string(str(expected))
    if field.enum and isinstance(expected, str) and isinstance(actual, str):
        return expected.strip().casefold() == actual.strip().casefold()
    if isinstance(expected, str) and isinstance(actual, str):
        return _normalize_string(expected) == _normalize_string(actual)
    return expected == actual


def _values_equal(expected: Any, actual: Any, field: Field) -> bool:
    if field.type == "list" and field.sub_fields:
        if not isinstance(actual, list) or len(actual) != len(expected or []):
            return False
        for expected_row, actual_row in zip(expected or [], actual):
            if not isinstance(actual_row, dict):
                return False
            for sub_field in field.sub_fields:
                if not _values_equal(
                    expected_row.get(sub_field.name),
                    actual_row.get(sub_field.name),
                    sub_field,
                ):
                    return False
        return True
    return _scalar_equal(expected, actual, field)


def _list_cell_counts(
    expected_rows: Any,
    actual_rows: Any,
    sub_fields: list[Field],
) -> dict[str, int]:
    expected_list = expected_rows if isinstance(expected_rows, list) else []
    actual_list = actual_rows if isinstance(actual_rows, list) else []
    total = len(expected_list) * len(sub_fields)
    matched = 0
    for index, expected_row in enumerate(expected_list):
        if index >= len(actual_list) or not isinstance(actual_list[index], dict):
            continue
        actual_row = actual_list[index]
        for sub_field in sub_fields:
            if _values_equal(
                expected_row.get(sub_field.name) if isinstance(expected_row, dict) else None,
                actual_row.get(sub_field.name),
                sub_field,
            ):
                matched += 1
    return {
        "reference_cells": total,
        "matched_cells": matched,
        "extra_rows": max(0, len(actual_list) - len(expected_list)),
    }


def score_document(
    result: dict[str, Any],
    ground_truth: dict[str, Any],
    schema: Schema,
) -> dict[str, Any]:
    """Score one extraction result against its ground truth."""
    counts = {
        "total": 0,
        "match": 0,
        "correct_null": 0,
        "missing": 0,
        "hallucination": 0,
        "mismatch": 0,
        "grounded": 0,
        "ungrounded": 0,
        "missing_required": 0,
        "invalid_format": 0,
        "failed_check": 0,
        "fields_with_evidence_key": 0,
        "fields_with_evidence": 0,
        "non_null_fields_with_evidence": 0,
        "non_null_fields": 0,
    }
    list_cells = {"reference_cells": 0, "matched_cells": 0, "extra_rows": 0}
    fields: dict[str, Any] = {}

    for field in schema.fields:
        raw_entry = result.get(field.name)
        entry = raw_entry if isinstance(raw_entry, dict) else {}
        actual = entry.get("value")
        expected = ground_truth.get(field.name)
        expected_missing = _is_missing(expected)
        actual_missing = _is_missing(actual)

        if expected_missing and actual_missing:
            outcome = "correct_null"
        elif expected_missing:
            outcome = "hallucination"
        elif actual_missing:
            outcome = "missing"
        elif _values_equal(expected, actual, field):
            outcome = "match"
        else:
            outcome = "mismatch"

        flags = entry.get("flags") if isinstance(entry.get("flags"), list) else []
        if "grounded" in flags:
            counts["grounded"] += 1
        if "ungrounded" in flags:
            counts["ungrounded"] += 1
        for flag in ("missing_required", "invalid_format", "failed_check"):
            if flag in flags:
                counts[flag] += 1

        evidence = entry.get("evidence")
        if isinstance(evidence, list):
            counts["fields_with_evidence_key"] += 1
            if evidence:
                counts["fields_with_evidence"] += 1
        if not actual_missing:
            counts["non_null_fields"] += 1
            if isinstance(evidence, list) and evidence:
                counts["non_null_fields_with_evidence"] += 1

        if field.type == "list" and field.sub_fields:
            cell_score = _list_cell_counts(expected, actual, field.sub_fields)
            for key in list_cells:
                list_cells[key] += cell_score[key]

        counts["total"] += 1
        counts[outcome] += 1
        fields[field.name] = {
            "expected": expected,
            "actual": actual,
            "outcome": outcome,
            "flags": flags,
            "evidence_count": len(evidence) if isinstance(evidence, list) else None,
        }

    return {"counts": counts, "list_cells": list_cells, "fields": fields}


def _aggregate_subset(per_document: dict[str, dict[str, Any]]) -> dict[str, Any]:
    count_keys = (
        "total",
        "match",
        "correct_null",
        "missing",
        "hallucination",
        "mismatch",
        "grounded",
        "ungrounded",
        "missing_required",
        "invalid_format",
        "failed_check",
        "fields_with_evidence_key",
        "fields_with_evidence",
        "non_null_fields",
        "non_null_fields_with_evidence",
    )
    totals = {key: 0 for key in count_keys}
    list_cells = {"reference_cells": 0, "matched_cells": 0, "extra_rows": 0}
    by_field: dict[str, dict[str, Any]] = {}

    for payload in per_document.values():
        score_payload = payload.get("score", payload)
        counts = score_payload.get("counts", {})
        for key in count_keys:
            totals[key] += int(counts.get(key, 0))
        for key in list_cells:
            list_cells[key] += int(score_payload.get("list_cells", {}).get(key, 0))
        for field_name, field_score in score_payload.get("fields", {}).items():
            bucket = by_field.setdefault(
                field_name,
                {"total": 0, "match": 0, "correct_null": 0, "missing": 0, "hallucination": 0, "mismatch": 0},
            )
            bucket["total"] += 1
            bucket[field_score["outcome"]] += 1

    total = totals["total"]
    correct = totals["match"] + totals["correct_null"]
    present_total = totals["match"] + totals["missing"] + totals["mismatch"]
    for bucket in by_field.values():
        bucket["accuracy"] = (
            (bucket["match"] + bucket["correct_null"]) / bucket["total"] if bucket["total"] else 0.0
        )

    return {
        "top_level": {
            **totals,
            "correct": correct,
            "accuracy": correct / total if total else 0.0,
            "present_value_accuracy": totals["match"] / present_total if present_total else 0.0,
        },
        "grounding": {
            "grounded": totals["grounded"],
            "ungrounded": totals["ungrounded"],
            "missing_required": totals["missing_required"],
            "invalid_format": totals["invalid_format"],
            "failed_check": totals["failed_check"],
        },
        "list_cells": {
            **list_cells,
            "recall": (
                list_cells["matched_cells"] / list_cells["reference_cells"]
                if list_cells["reference_cells"]
                else 0.0
            ),
        },
        "evidence": {
            "fields_with_evidence_key": totals["fields_with_evidence_key"],
            "fields_with_evidence": totals["fields_with_evidence"],
            "non_null_fields": totals["non_null_fields"],
            "non_null_fields_with_evidence": totals["non_null_fields_with_evidence"],
            "non_null_evidence_rate": (
                totals["non_null_fields_with_evidence"] / totals["non_null_fields"]
                if totals["non_null_fields"]
                else 0.0
            ),
        },
        "by_field": by_field,
    }


def aggregate_scores(per_document: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-document score payloads into overall and per-format metrics."""
    aggregate = _aggregate_subset(per_document)
    by_format: dict[str, dict[str, Any]] = {}
    formats = sorted({payload.get("format", "unknown") for payload in per_document.values()})
    for format_name in formats:
        subset = {
            doc_id: payload
            for doc_id, payload in per_document.items()
            if payload.get("format", "unknown") == format_name
        }
        by_format[format_name] = {"documents": len(subset), **_aggregate_subset(subset)}
    aggregate["by_format"] = by_format
    return aggregate


def _runtime_metadata() -> dict[str, str | None]:
    versions: dict[str, str | None] = {"python": platform.python_version()}
    for package in ("fastdocparse", "pymupdf", "rapidocr-onnxruntime"):
        try:
            versions[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            versions[package] = None
    return versions


def run_benchmark(
    eval_dir: Path = REPO_ROOT / "benchmarks" / "eval_set",
    *,
    variants: list[str] | None = None,
    model: str = "gpt-4o-mini",
    base_url: str | None = None,
    api_key: str | None = None,
    client: Any | None = None,
    ids: list[str] | None = None,
    limit: int | None = None,
    chunk_max_tokens: int = 3000,
    request_timeout: float = 60.0,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the selected variants over the eval set and return a JSON-safe report."""
    selected_variants = variants or list(VARIANTS)
    unknown = [name for name in selected_variants if name not in VARIANTS]
    if unknown:
        raise ValueError(f"Unknown variant(s): {', '.join(unknown)}")
    if request_timeout <= 0:
        raise ValueError("request_timeout must be positive")

    manifest = json.loads((eval_dir / "manifest.json").read_text(encoding="utf-8"))
    if ids:
        wanted = set(ids)
        entries = [entry for entry in manifest if entry["id"] in wanted]
        missing = wanted - {entry["id"] for entry in entries}
        if missing:
            raise ValueError(f"Unknown document id(s): {', '.join(sorted(missing))}")
    else:
        entries = list(manifest)
    if limit is not None:
        entries = entries[:limit]

    llm_client = client or _BenchmarkLLMClient(
        request_timeout=request_timeout,
        base_url=base_url,
        api_key=api_key,
        model=model,
    )
    report: dict[str, Any] = {
        "benchmark": "synthetic eval set extraction A/B",
        "model": model,
        "base_url": base_url,
        "request_timeout_seconds": request_timeout,
        "documents": len(entries),
        "runtime": _runtime_metadata(),
        "variants": {},
    }

    for variant_name in selected_variants:
        preset = VARIANTS[variant_name]
        config = ExtractionConfig(chunk_max_tokens=chunk_max_tokens, **preset)
        per_document: dict[str, Any] = {}
        for index, entry in enumerate(entries, start=1):
            doc_id = entry["id"]
            document_bytes = (eval_dir / entry["document"]).read_bytes()
            schema = Schema.from_file(REPO_ROOT / entry["schema"])
            ground_truth = json.loads((eval_dir / entry["ground_truth"]).read_text(encoding="utf-8"))
            parser = DocumentParser(client=llm_client, config=config)
            started = time.perf_counter()
            error = None
            result: dict[str, Any] = {}
            try:
                result = parser.extract(
                    document_bytes,
                    schema,
                    is_image=entry["format"] == "png",
                )
            except Exception as exc:  # noqa: BLE001 - report per-document failure, keep comparing
                error = f"{type(exc).__name__}: {exc}"
            elapsed = time.perf_counter() - started
            score = score_document(result, ground_truth, schema)
            per_document[doc_id] = {
                "format": entry["format"],
                "category": entry["category"],
                "schema": entry["schema"],
                "elapsed_seconds": round(elapsed, 3),
                "error": error,
                "score": score,
                "result": result,
            }
            if progress:
                progress(
                    f"[{variant_name}] {index}/{len(entries)} {doc_id}: "
                    f"{score['counts']['match']}/{score['counts']['total']} matched"
                    + (f" ({error})" if error else "")
                )
        report["variants"][variant_name] = {
            "config": preset,
            "aggregate": aggregate_scores(per_document),
            "per_document": per_document,
        }
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--eval-dir", type=Path, default=REPO_ROOT / "benchmarks" / "eval_set")
    parser.add_argument("--model", default="gpt-4o-mini")
    parser.add_argument("--base-url")
    parser.add_argument("--api-key")
    parser.add_argument(
        "--variants",
        default=",".join(VARIANTS),
        help=f"Comma-separated variants to run (default: {','.join(VARIANTS)})",
    )
    parser.add_argument("--ids", help="Comma-separated document IDs to run")
    parser.add_argument("--limit", type=int, help="Run only the first N documents")
    parser.add_argument("--chunk-max-tokens", type=int, default=3000)
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=60.0,
        help="Per-request LLM HTTP timeout in seconds (default: 60, matching LLMClient).",
    )
    parser.add_argument("--output", type=Path, help="Write the full JSON report to this path")
    args = parser.parse_args()

    variants = [name.strip() for name in args.variants.split(",") if name.strip()]
    ids = [name.strip() for name in args.ids.split(",") if name.strip()] if args.ids else None
    report = run_benchmark(
        args.eval_dir,
        variants=variants,
        model=args.model,
        base_url=args.base_url,
        api_key=args.api_key,
        ids=ids,
        limit=args.limit,
        chunk_max_tokens=args.chunk_max_tokens,
        request_timeout=args.request_timeout,
        progress=lambda message: print(message, file=sys.stderr),
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    summary = {
        "model": report["model"],
        "request_timeout_seconds": report["request_timeout_seconds"],
        "documents": report["documents"],
        "variants": {
            name: payload["aggregate"] for name, payload in report["variants"].items()
        },
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
