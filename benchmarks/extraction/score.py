#!/usr/bin/env python3
"""Score a predicted extraction JSON against ground truth, per field and overall.

The scorer works on either fastdocparse's normal result shape (field values wrapped
with ``value``/``flags``/``confidence``) or a plain mapping of field names to values.
It needs no LLM or network access, so it can be used offline in benchmarks and tests.

Comparison rules:
- Text is compared case-insensitively with collapsed/trimmed whitespace.
- Numeric fields compare parsed values with a 0.01 absolute tolerance, tolerating
  thousands separators and currency prefixes (using fastdocparse's grounding helpers).
- Date fields compare parsed calendar dates, so equivalent date formats match.
- List fields are matched order-insensitively by default. Pass
  ``list_order_sensitive=True`` (or ``--order-sensitive-lists`` on the CLI) to require
  the same order.
- null/None and blank/whitespace-only strings count as absent.
- Extra fields in the prediction that are not in ground truth/schema are reported with
  outcome ``extra`` and count against aggregate accuracy.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]
REPO_SRC = REPO_ROOT / "src"
if str(REPO_SRC) not in sys.path:
    sys.path.insert(0, str(REPO_SRC))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from fastdocparse.grounding import _as_number, _is_present, _parse_date_any  # noqa: E402
from fastdocparse.schema import Field, Schema  # noqa: E402

_OUTCOME_KEYS = (
    "match",
    "correct_null",
    "missing",
    "hallucination",
    "mismatch",
    "extra",
)
_FLAG_KEYS = (
    "grounded",
    "ungrounded",
    "missing_required",
    "invalid_format",
    "failed_check",
)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip().casefold()


def _text_equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, str) and isinstance(actual, str):
        return _normalize_text(expected) == _normalize_text(actual)
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(expected) is type(actual) and expected == actual
    return expected == actual


def _numbers_equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return False
    expected_number = _as_number(expected)
    actual_number = _as_number(actual)
    if expected_number is None or actual_number is None:
        return False
    return math.isclose(expected_number, actual_number, rel_tol=0.0, abs_tol=0.01)


def _dates_equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, str) and isinstance(actual, str):
        expected_date = _parse_date_any(expected)
        actual_date = _parse_date_any(actual)
        if expected_date is not None and actual_date is not None:
            return expected_date == actual_date
    return _text_equal(expected, actual)


def _looks_formatted_number(value: str) -> bool:
    if not any(character in value for character in ".,$€£¥"):
        return False
    return _as_number(value) is not None


def _infer_scalar_equal(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return type(expected) is type(actual) and expected == actual
    if isinstance(expected, (int, float)) or isinstance(actual, (int, float)):
        return _numbers_equal(expected, actual)
    if isinstance(expected, str) and isinstance(actual, str):
        expected_date = _parse_date_any(expected)
        actual_date = _parse_date_any(actual)
        if expected_date is not None and actual_date is not None:
            return expected_date == actual_date
        if _text_equal(expected, actual):
            return True
        if (
            _looks_formatted_number(expected) or _looks_formatted_number(actual)
        ) and _numbers_equal(expected, actual):
            return True
        return False
    return expected == actual


def _scalar_equal(expected: Any, actual: Any, field: Field | None) -> bool:
    if field is None:
        return _infer_scalar_equal(expected, actual)
    if field.is_numeric:
        return _numbers_equal(expected, actual)
    if field.is_date:
        return _dates_equal(expected, actual)
    if field.enum and isinstance(expected, str) and isinstance(actual, str):
        return _normalize_text(expected) == _normalize_text(actual)
    return _text_equal(expected, actual)


def _cell_values_equal(
    expected: Any,
    actual: Any,
    field: Field | None,
    order_sensitive: bool = False,
) -> bool:
    if not _is_present(expected) and not _is_present(actual):
        return True
    return _values_equal(expected, actual, field, order_sensitive)


def _compare_dict(
    expected: Any,
    actual: Any,
    sub_fields: list[Field] | None,
    order_sensitive: bool = False,
) -> bool:
    if not isinstance(expected, dict) or not isinstance(actual, dict):
        return False
    if sub_fields:
        return all(
            _cell_values_equal(
                expected.get(sub_field.name),
                actual.get(sub_field.name),
                sub_field,
                order_sensitive,
            )
            for sub_field in sub_fields
        )
    if set(expected) != set(actual):
        return False
    return all(
        _cell_values_equal(
            expected[key], actual[key], None, order_sensitive
        )
        for key in expected
    )


def _maximum_bipartite_matching(
    expected: list[Any],
    actual: list[Any],
    equal: Callable[[Any, Any], bool],
) -> list[int | None]:
    """Return, for each expected item, the index of a distinct matching actual item."""
    matched_actual: list[int | None] = [None] * len(actual)

    def augment(expected_index: int, seen: list[bool]) -> bool:
        for actual_index in range(len(actual)):
            if seen[actual_index] or not equal(
                expected[expected_index], actual[actual_index]
            ):
                continue
            seen[actual_index] = True
            other = matched_actual[actual_index]
            if other is None or augment(other, seen):
                matched_actual[actual_index] = expected_index
                return True
        return False

    for expected_index in range(len(expected)):
        augment(expected_index, [False] * len(actual))

    matched_expected: list[int | None] = [None] * len(expected)
    for actual_index, expected_index in enumerate(matched_actual):
        if expected_index is not None:
            matched_expected[expected_index] = actual_index
    return matched_expected


def _max_weight_assignment(weights: list[list[int]]) -> list[int | None]:
    """Maximum-weight one-to-one assignment between rows and columns.

    Rectangular matrices are padded with zero-weight dummy rows/columns. Uses the
    Hungarian algorithm for minimum cost on negated weights.
    """
    if not weights:
        return []
    rows = len(weights)
    cols = max((len(row) for row in weights), default=0)
    size = max(rows, cols)
    if size == 0:
        return [None] * rows
    cost = [[0.0] * size for _ in range(size)]
    for row_index, row in enumerate(weights):
        for col_index, weight in enumerate(row):
            cost[row_index][col_index] = -float(weight)

    u = [0.0] * (size + 1)
    v = [0.0] * (size + 1)
    p = [0] * (size + 1)
    way = [0] * (size + 1)
    infinity = float("inf")

    for row_index in range(1, size + 1):
        p[0] = row_index
        col_index = 0
        minv = [infinity] * (size + 1)
        used = [False] * (size + 1)
        while True:
            used[col_index] = True
            current_row = p[col_index]
            delta = infinity
            next_col = 0
            for candidate in range(1, size + 1):
                if not used[candidate]:
                    reduced = (
                        cost[current_row - 1][candidate - 1]
                        - u[current_row]
                        - v[candidate]
                    )
                    if reduced < minv[candidate]:
                        minv[candidate] = reduced
                        way[candidate] = col_index
                    if minv[candidate] < delta:
                        delta = minv[candidate]
                        next_col = candidate
            for candidate in range(size + 1):
                if used[candidate]:
                    u[p[candidate]] += delta
                    v[candidate] -= delta
                else:
                    minv[candidate] -= delta
            col_index = next_col
            if p[col_index] == 0:
                break
        while True:
            previous_col = way[col_index]
            p[col_index] = p[previous_col]
            col_index = previous_col
            if col_index == 0:
                break

    assignment: list[int | None] = [None] * rows
    for col_index in range(1, size + 1):
        row_index = p[col_index]
        if 1 <= row_index <= rows and col_index <= cols:
            assignment[row_index - 1] = col_index - 1
    return assignment


def _row_equal(
    expected_row: Any,
    actual_row: Any,
    sub_fields: list[Field] | None,
    order_sensitive: bool,
) -> bool:
    if isinstance(expected_row, dict) or isinstance(actual_row, dict):
        return _compare_dict(expected_row, actual_row, sub_fields, order_sensitive)
    return _cell_values_equal(expected_row, actual_row, None, order_sensitive)


def _match_list_rows(
    expected_rows: list[Any],
    actual_rows: list[Any],
    sub_fields: list[Field] | None,
    order_sensitive: bool,
) -> list[int | None]:
    if order_sensitive:
        matched: list[int | None] = [None] * len(expected_rows)
        for index in range(min(len(expected_rows), len(actual_rows))):
            if _row_equal(
                expected_rows[index], actual_rows[index], sub_fields, order_sensitive
            ):
                matched[index] = index
        return matched
    return _maximum_bipartite_matching(
        expected_rows,
        actual_rows,
        lambda expected_row, actual_row: _row_equal(
            expected_row, actual_row, sub_fields, order_sensitive
        ),
    )


def _list_matches(
    expected: Any,
    actual: Any,
    field: Field | None,
    order_sensitive: bool,
) -> bool:
    if not isinstance(expected, list) or not isinstance(actual, list):
        return False
    if len(expected) != len(actual):
        return False
    sub_fields = field.sub_fields if field is not None else None
    matched = _match_list_rows(expected, actual, sub_fields, order_sensitive)
    return all(index is not None for index in matched)


def _values_equal(
    expected: Any,
    actual: Any,
    field: Field | None,
    order_sensitive: bool = False,
) -> bool:
    if field is not None and field.type == "list":
        return _list_matches(expected, actual, field, order_sensitive)
    if isinstance(expected, list) or isinstance(actual, list):
        return _list_matches(expected, actual, None, order_sensitive)
    if isinstance(expected, dict) or isinstance(actual, dict):
        return _compare_dict(expected, actual, None, order_sensitive)
    return _scalar_equal(expected, actual, field)


def _assignment_weight(
    weights: list[list[int]], order_sensitive: bool
) -> int:
    if not weights:
        return 0
    if order_sensitive:
        return sum(
            weights[index][index]
            for index in range(min(len(weights), len(weights[0])))
        )
    assignment = _max_weight_assignment(weights)
    total = 0
    for row_index, col_index in enumerate(assignment):
        if col_index is None:
            continue
        if row_index < len(weights) and col_index < len(weights[row_index]):
            total += weights[row_index][col_index]
    return total


def _inferred_sub_field_names(expected_rows: list[Any]) -> list[str]:
    names: list[str] = []
    for row in expected_rows:
        if isinstance(row, dict):
            for key in row:
                if key not in names:
                    names.append(key)
    return names


def _list_details(
    expected: Any,
    actual: Any,
    field: Field | None,
    order_sensitive: bool,
) -> dict[str, Any]:
    expected_rows = expected if isinstance(expected, list) else []
    actual_rows = actual if isinstance(actual, list) else []
    sub_fields = field.sub_fields if field is not None else None
    matched = _match_list_rows(expected_rows, actual_rows, sub_fields, order_sensitive)
    matched_rows = sum(1 for index in matched if index is not None)
    extra_rows = max(0, len(actual_rows) - len(expected_rows))

    if sub_fields:
        sub_field_names = [sub_field.name for sub_field in sub_fields]
        sub_field_defs: list[Field | None] = list(sub_fields)
    elif expected_rows and all(isinstance(row, dict) for row in expected_rows):
        inferred_names = _inferred_sub_field_names(expected_rows)
        sub_field_names = inferred_names
        sub_field_defs = [None] * len(inferred_names)
    else:
        sub_field_names = []
        sub_field_defs = []

    if sub_field_names:
        weights: list[list[int]] = []
        for expected_row in expected_rows:
            row_weights: list[int] = []
            for actual_row in actual_rows:
                if not isinstance(expected_row, dict) or not isinstance(actual_row, dict):
                    row_weights.append(0)
                    continue
                row_weights.append(
                    sum(
                        1
                        for name, sub_field in zip(sub_field_names, sub_field_defs)
                        if _cell_values_equal(
                            expected_row.get(name),
                            actual_row.get(name),
                            sub_field,
                            order_sensitive,
                        )
                    )
                )
            weights.append(row_weights)
        reference_cells = len(expected_rows) * len(sub_field_names)
        matched_cells = _assignment_weight(weights, order_sensitive)
    else:
        reference_cells = len(expected_rows)
        matched_cells = matched_rows

    return {
        "order_sensitive": order_sensitive,
        "reference_rows": len(expected_rows),
        "matched_rows": matched_rows,
        "extra_rows": extra_rows,
        "row_recall": (
            matched_rows / len(expected_rows) if expected_rows else 0.0
        ),
        "rows_all_matched": (
            len(expected_rows) == len(actual_rows)
            and matched_rows == len(expected_rows)
        ),
        "reference_cells": reference_cells,
        "matched_cells": matched_cells,
        "cell_recall": (
            matched_cells / reference_cells if reference_cells else 0.0
        ),
    }


def _is_envelope(entry: Any) -> bool:
    return (
        isinstance(entry, dict)
        and "value" in entry
        and isinstance(entry.get("flags"), list)
    )


def _extract_prediction(
    prediction: dict[str, Any], name: str
) -> tuple[bool, Any, dict[str, Any] | None]:
    if name not in prediction:
        return False, None, None
    raw = prediction[name]
    if _is_envelope(raw):
        return True, raw.get("value"), raw
    return True, raw, None


def _format_value(value: Any, limit: int = 60) -> str:
    if value is None:
        text = "null"
    elif isinstance(value, str):
        text = json.dumps(value, ensure_ascii=False)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            text = repr(value)
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return text


def _format_share(numerator: int, denominator: int, share: float | None) -> str:
    if share is None:
        return f"{numerator}/{denominator} (n/a)"
    return f"{numerator}/{denominator} ({share * 100:.1f}%)"


def format_summary_table(score: dict[str, Any]) -> str:
    """Render a readable per-field and aggregate summary of a score result."""
    aggregate = score["aggregate"]
    counts = score["counts"]
    lines = [
        (
            f"Fields correct: {aggregate['correct']}/{aggregate['total']} "
            f"({aggregate['accuracy'] * 100:.1f}%)"
        )
    ]
    present_total = counts["match"] + counts["missing"] + counts["mismatch"]
    if present_total:
        lines.append(
            f"Present-value accuracy: {counts['match']}/{present_total} "
            f"({counts['match'] / present_total * 100:.1f}%)"
        )
    list_cells = score.get("list_cells", {})
    if list_cells.get("reference_cells"):
        matched_cells = list_cells["matched_cells"]
        reference_cells = list_cells["reference_cells"]
        lines.append(
            f"List cells matched: {matched_cells}/{reference_cells} "
            f"({matched_cells / reference_cells * 100:.1f}%)"
        )
    grounding = score.get("grounding", {})
    if grounding.get("available"):
        lines.append(
            "Grounding on non-null fields: "
            f"{_format_share(grounding['grounded'], grounding['non_null_fields'], grounding['grounded_share'])} grounded; "
            f"{_format_share(grounding['failed_check'], grounding['non_null_fields'], grounding['failed_check_share'])} failed_check"
        )
    else:
        lines.append("Grounding: unavailable (prediction has no fastdocparse flags)")

    headers = ("Field", "Outcome", "Expected", "Predicted", "Flags")
    rows: list[tuple[str, str, str, str, str]] = []
    for name, field_score in score["fields"].items():
        flags = ",".join(field_score.get("flags", []))
        rows.append(
            (
                name,
                field_score["outcome"],
                _format_value(field_score.get("expected")),
                _format_value(field_score.get("actual")),
                flags or "-",
            )
        )
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        if rows
        else len(headers[index])
        for index in range(len(headers))
    ]
    lines.append("")
    lines.append(
        "  ".join(header.ljust(widths[index]) for index, header in enumerate(headers))
    )
    lines.append("  ".join("-" * width for width in widths))
    for row in rows:
        lines.append(
            "  ".join(value.ljust(widths[index]) for index, value in enumerate(row))
        )
    return "\n".join(lines)


def score_extraction(
    prediction: dict[str, Any],
    ground_truth: dict[str, Any],
    schema: Schema | dict[str, Any] | None = None,
    *,
    list_order_sensitive: bool = False,
) -> dict[str, Any]:
    """Score one predicted extraction JSON object against ground-truth JSON.

    ``prediction`` may be a fastdocparse result (per-field ``value``/``flags``/``evidence``
    envelopes) or a plain field-to-value mapping. ``schema`` is optional; when supplied
    it determines field types and list sub-fields. Without it, comparison types are
    inferred from the values.
    """
    if not isinstance(prediction, dict):
        raise TypeError("prediction must be a JSON object")
    if not isinstance(ground_truth, dict):
        raise TypeError("ground_truth must be a JSON object")
    if schema is not None and not isinstance(schema, Schema):
        schema = Schema.from_dict(schema)

    schema_fields = {field.name: field for field in schema.fields} if schema else {}
    reference_names: list[str] = []
    if schema:
        reference_names.extend(field.name for field in schema.fields)
    for name in ground_truth:
        if name not in reference_names:
            reference_names.append(name)
    reference_set = set(reference_names)
    extra_names = [
        name for name in prediction if name != "_meta" and name not in reference_set
    ]

    fastdocparse_flags = any(
        _is_envelope(value)
        for name, value in prediction.items()
        if name != "_meta"
    )
    counts: dict[str, int] = {
        "total": 0,
        **{key: 0 for key in _OUTCOME_KEYS},
        **{key: 0 for key in _FLAG_KEYS},
        "fields_with_evidence_key": 0,
        "fields_with_evidence": 0,
        "non_null_fields": 0,
        "non_null_fields_with_evidence": 0,
    }
    list_cells = {"reference_cells": 0, "matched_cells": 0, "extra_rows": 0}
    fields: dict[str, Any] = {}
    non_null_flag_counts = {key: 0 for key in _FLAG_KEYS}

    def record_field(
        name: str,
        expected: Any,
        reported: bool,
        actual: Any,
        entry: dict[str, Any] | None,
        outcome: str,
        field: Field | None,
    ) -> None:
        flags = (
            list(entry.get("flags", []))
            if entry is not None and isinstance(entry.get("flags"), list)
            else []
        )
        actual_present = _is_present(actual)
        for flag in _FLAG_KEYS:
            if flag in flags:
                counts[flag] += 1
                if actual_present:
                    non_null_flag_counts[flag] += 1

        evidence = entry.get("evidence") if entry is not None else None
        if isinstance(evidence, list):
            counts["fields_with_evidence_key"] += 1
            if evidence:
                counts["fields_with_evidence"] += 1
        if actual_present:
            counts["non_null_fields"] += 1
            if isinstance(evidence, list) and evidence:
                counts["non_null_fields_with_evidence"] += 1

        field_score: dict[str, Any] = {
            "expected": expected,
            "actual": actual,
            "reported": reported,
            "outcome": outcome,
            "flags": flags,
            "evidence_count": len(evidence) if isinstance(evidence, list) else None,
        }
        is_list_field = (field is not None and field.type == "list") or isinstance(
            expected, list
        ) or isinstance(actual, list)
        if is_list_field:
            details = _list_details(
                expected, actual, field, list_order_sensitive
            )
            field_score["list"] = details
            if (field is not None and field.type == "list") or name in ground_truth:
                list_cells["reference_cells"] += details["reference_cells"]
                list_cells["matched_cells"] += details["matched_cells"]
                list_cells["extra_rows"] += details["extra_rows"]

        fields[name] = field_score
        counts["total"] += 1
        counts[outcome] += 1

    for name in reference_names:
        field = schema_fields.get(name)
        expected = ground_truth.get(name)
        reported, actual, entry = _extract_prediction(prediction, name)
        expected_present = _is_present(expected)
        actual_present = _is_present(actual)
        if not expected_present and not actual_present:
            outcome = "correct_null"
        elif not expected_present:
            outcome = "hallucination"
        elif not actual_present:
            outcome = "missing"
        elif _values_equal(expected, actual, field, list_order_sensitive):
            outcome = "match"
        else:
            outcome = "mismatch"
        record_field(name, expected, reported, actual, entry, outcome, field)

    for name in extra_names:
        reported, actual, entry = _extract_prediction(prediction, name)
        record_field(name, None, reported, actual, entry, "extra", None)

    correct = counts["match"] + counts["correct_null"]
    total = counts["total"]
    present_total = counts["match"] + counts["missing"] + counts["mismatch"]
    non_null_fields = counts["non_null_fields"]
    grounding_available = fastdocparse_flags
    grounding = {
        "available": grounding_available,
        "non_null_fields": non_null_fields,
        **non_null_flag_counts,
        "grounded_share": (
            non_null_flag_counts["grounded"] / non_null_fields
            if grounding_available and non_null_fields
            else None
        ),
        "failed_check_share": (
            non_null_flag_counts["failed_check"] / non_null_fields
            if grounding_available and non_null_fields
            else None
        ),
    }
    return {
        "options": {"list_order_sensitive": list_order_sensitive},
        "counts": counts,
        "aggregate": {
            "total": total,
            "correct": correct,
            "accuracy": correct / total if total else 0.0,
            "present_value_accuracy": (
                counts["match"] / present_total if present_total else 0.0
            ),
        },
        "grounding": grounding,
        "list_cells": list_cells,
        "extra_fields": extra_names,
        "fields": fields,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prediction", type=Path, help="Predicted extraction JSON file.")
    parser.add_argument("ground_truth", type=Path, help="Ground-truth JSON file.")
    parser.add_argument(
        "--schema",
        type=Path,
        help="Optional schema JSON/YAML file; field types and list sub-fields come from it.",
    )
    parser.add_argument(
        "--order-sensitive-lists",
        action="store_true",
        help="Require list fields (e.g. line items) to match in order.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the machine-readable JSON result instead of the summary table.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write the machine-readable JSON result to this path as well.",
    )
    args = parser.parse_args(argv)

    prediction = json.loads(args.prediction.read_text(encoding="utf-8"))
    ground_truth = json.loads(args.ground_truth.read_text(encoding="utf-8"))
    schema = Schema.from_file(args.schema) if args.schema else None
    result = score_extraction(
        prediction,
        ground_truth,
        schema,
        list_order_sensitive=args.order_sensitive_lists,
    )
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    if args.json:
        sys.stdout.write(payload)
    else:
        print(format_summary_table(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
