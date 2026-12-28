import json
from pathlib import Path

from benchmarks.extraction.score import (
    format_summary_table,
    main,
    score_extraction,
)
from fastdocparse.schema import Schema

ROOT = Path(__file__).resolve().parent.parent


def _schema() -> Schema:
    return Schema.from_dict(
        {
            "name": "ScoringSample",
            "fields": [
                {"name": "name", "description": "Name."},
                {"name": "code", "description": "Text identifier."},
                {"name": "total", "description": "Total.", "type": "number"},
                {"name": "amount", "description": "Amount.", "type": "currency"},
                {"name": "invoice_date", "description": "Date.", "type": "date"},
                {
                    "name": "status",
                    "description": "Status.",
                    "enum": ["active", "inactive"],
                },
                {"name": "note", "description": "Optional note."},
                {
                    "name": "line_items",
                    "description": "Line items.",
                    "type": "list",
                    "sub_fields": [
                        {"name": "product_name", "description": "Product."},
                        {"name": "quantity", "description": "Quantity.", "type": "number"},
                        {
                            "name": "unit_price",
                            "description": "Unit price.",
                            "type": "currency",
                        },
                    ],
                },
            ],
        }
    )


def _envelope(value, flags=None):
    return {"value": value, "flags": flags or []}


def test_scoring_normalizes_text_numbers_dates_and_enum_case():
    schema = _schema()
    ground_truth = {
        "name": "Acme   Corp",
        "code": "0100",
        "total": 1234.5,
        "amount": "USD 1,234.50",
        "invoice_date": "2025-03-14",
        "status": "active",
        "note": None,
        "line_items": [],
    }
    prediction = {
        "_meta": {"truncated": False},
        "name": _envelope(" acme corp "),
        "code": _envelope("100"),
        "total": _envelope("$1,234.50"),
        "amount": _envelope(1234.5),
        "invoice_date": _envelope("14 Mar 2025"),
        "status": _envelope("Active"),
        "note": _envelope("   "),
        "line_items": _envelope([]),
    }

    result = score_extraction(prediction, ground_truth, schema)

    fields = result["fields"]
    assert fields["name"]["outcome"] == "match"
    assert fields["code"]["outcome"] == "mismatch"  # text ID, not a number
    assert fields["total"]["outcome"] == "match"
    assert fields["amount"]["outcome"] == "match"
    assert fields["invoice_date"]["outcome"] == "match"
    assert fields["status"]["outcome"] == "match"
    assert fields["note"]["outcome"] == "correct_null"  # blank == absent
    assert fields["line_items"]["outcome"] == "match"
    assert result["counts"]["match"] == 6
    assert result["counts"]["correct_null"] == 1
    assert result["counts"]["mismatch"] == 1
    assert result["aggregate"]["accuracy"] == 7 / 8


def test_scoring_reports_missing_extra_and_null_blank_distinctions():
    schema = Schema.from_dict(
        {
            "name": "EdgeCases",
            "fields": [
                {"name": "present", "description": "Present."},
                {"name": "blank_expected", "description": "Blank expected."},
                {"name": "null_expected", "description": "Null expected."},
                {"name": "hallucinated", "description": "Hallucinated."},
                {"name": "omitted", "description": "Omitted."},
            ],
        }
    )
    ground_truth = {
        "present": "x",
        "blank_expected": "hello",
        "null_expected": None,
        "hallucinated": None,
        "omitted": "expected",
    }
    prediction = {
        "present": _envelope("x", ["grounded"]),
        "blank_expected": _envelope("   "),
        "null_expected": _envelope(""),
        "hallucinated": _envelope("invented"),
        "unexpected": _envelope("extra", ["grounded"]),
    }

    result = score_extraction(prediction, ground_truth, schema)

    fields = result["fields"]
    assert fields["present"]["outcome"] == "match"
    assert fields["blank_expected"]["outcome"] == "missing"
    assert fields["null_expected"]["outcome"] == "correct_null"
    assert fields["hallucinated"]["outcome"] == "hallucination"
    assert fields["omitted"]["outcome"] == "missing"
    assert fields["omitted"]["reported"] is False
    assert fields["unexpected"]["outcome"] == "extra"
    assert result["extra_fields"] == ["unexpected"]
    assert result["counts"]["total"] == 6
    assert result["counts"]["match"] == 1
    assert result["counts"]["missing"] == 2
    assert result["counts"]["correct_null"] == 1
    assert result["counts"]["hallucination"] == 1
    assert result["counts"]["extra"] == 1
    assert result["aggregate"]["correct"] == 2
    assert result["aggregate"]["accuracy"] == 2 / 6


def test_list_fields_match_order_insensitively_by_default():
    schema = _schema()
    ground_truth = {
        "line_items": [
            {"product_name": "Mug", "quantity": 2, "unit_price": 3.5},
            {"product_name": "Tote", "quantity": 1, "unit_price": 10.0},
        ]
    }
    prediction = {
        "line_items": _envelope(
            [
                {"product_name": "TOTE", "quantity": "1", "unit_price": "$10.00"},
                {"product_name": " mug ", "quantity": 2.0, "unit_price": "3.50"},
            ],
            ["grounded"],
        )
    }

    result = score_extraction(prediction, ground_truth, schema)

    assert result["fields"]["line_items"]["outcome"] == "match"
    assert result["fields"]["line_items"]["list"]["order_sensitive"] is False
    assert result["fields"]["line_items"]["list"]["matched_rows"] == 2
    assert result["fields"]["line_items"]["list"]["matched_cells"] == 6
    assert result["list_cells"] == {
        "reference_cells": 6,
        "matched_cells": 6,
        "extra_rows": 0,
    }

    ordered = score_extraction(
        prediction, ground_truth, schema, list_order_sensitive=True
    )
    assert ordered["fields"]["line_items"]["outcome"] == "mismatch"
    assert ordered["fields"]["line_items"]["list"]["order_sensitive"] is True
    assert ordered["fields"]["line_items"]["list"]["matched_rows"] == 0


def test_order_insensitive_list_matching_handles_duplicates_and_extra_rows():
    schema = Schema.from_dict(
        {
            "name": "ListSample",
            "fields": [
                {
                    "name": "items",
                    "description": "Items.",
                    "type": "list",
                    "sub_fields": [{"name": "name", "description": "Name."}],
                }
            ],
        }
    )
    ground_truth = {"items": [{"name": "A"}, {"name": "A"}]}

    one = score_extraction(
        {"items": _envelope([{"name": "A"}])}, ground_truth, schema
    )
    assert one["fields"]["items"]["outcome"] == "mismatch"
    assert one["fields"]["items"]["list"]["matched_rows"] == 1
    assert one["fields"]["items"]["list"]["matched_cells"] == 1

    extra = score_extraction(
        {"items": _envelope([{"name": "A"}, {"name": "A"}, {"name": "B"}])},
        ground_truth,
        schema,
    )
    assert extra["fields"]["items"]["outcome"] == "mismatch"
    assert extra["fields"]["items"]["list"]["matched_rows"] == 2
    assert extra["fields"]["items"]["list"]["extra_rows"] == 1
    assert extra["list_cells"]["extra_rows"] == 1


def test_scalar_list_fields_match_order_insensitively_and_respect_order_flag():
    schema = Schema.from_dict(
        {
            "name": "ScalarList",
            "fields": [{"name": "tags", "description": "Tags.", "type": "list"}],
        }
    )
    ground_truth = {"tags": ["Alpha", "Beta"]}
    prediction = {"tags": _envelope([" beta ", "ALPHA"])}

    result = score_extraction(prediction, ground_truth, schema)

    assert result["fields"]["tags"]["outcome"] == "match"
    assert result["fields"]["tags"]["list"]["matched_cells"] == 2

    ordered = score_extraction(
        prediction, ground_truth, schema, list_order_sensitive=True
    )
    assert ordered["fields"]["tags"]["outcome"] == "mismatch"
    assert ordered["fields"]["tags"]["list"]["matched_cells"] == 0


def test_list_rows_treat_absent_subfields_as_equal():
    schema = Schema.from_dict(
        {
            "name": "NullableRow",
            "fields": [
                {
                    "name": "items",
                    "description": "Items.",
                    "type": "list",
                    "sub_fields": [
                        {"name": "name", "description": "Name."},
                        {"name": "quantity", "description": "Qty.", "type": "number"},
                    ],
                }
            ],
        }
    )
    ground_truth = {"items": [{"name": "Mug", "quantity": None}]}
    prediction = {"items": _envelope([{"name": "mug", "quantity": ""}])}

    result = score_extraction(prediction, ground_truth, schema)

    assert result["fields"]["items"]["outcome"] == "match"
    assert result["fields"]["items"]["list"]["matched_cells"] == 2


def test_grounding_shares_use_non_null_fastdocparse_fields():
    schema = Schema.from_dict(
        {
            "name": "GroundingSample",
            "fields": [
                {"name": "a", "description": "A."},
                {"name": "b", "description": "B."},
                {"name": "c", "description": "C."},
                {"name": "d", "description": "D."},
            ],
        }
    )
    ground_truth = {"a": "A", "b": "B", "c": "C", "d": None}
    prediction = {
        "a": _envelope("A", ["grounded"]),
        "b": _envelope("B", ["grounded", "failed_check"]),
        "c": _envelope("C", ["ungrounded"]),
        "d": _envelope(None, ["missing_required"]),
    }

    result = score_extraction(prediction, ground_truth, schema)

    grounding = result["grounding"]
    assert grounding["available"] is True
    assert grounding["non_null_fields"] == 3
    assert grounding["grounded"] == 2
    assert grounding["grounded_share"] == 2 / 3
    assert grounding["failed_check"] == 1
    assert grounding["failed_check_share"] == 1 / 3
    assert grounding["ungrounded"] == 1
    assert result["counts"]["non_null_fields"] == 3
    assert result["counts"]["grounded"] == 2
    assert result["counts"]["failed_check"] == 1


def test_plain_prediction_reports_grounding_unavailable():
    schema = Schema.from_dict(
        {
            "name": "PlainSample",
            "fields": [{"name": "a", "description": "A."}],
        }
    )

    result = score_extraction({"a": "A"}, {"a": "a"}, schema)

    assert result["fields"]["a"]["outcome"] == "match"
    assert result["grounding"]["available"] is False
    assert result["grounding"]["grounded_share"] is None
    assert result["grounding"]["failed_check_share"] is None


def test_schema_optional_infers_numeric_date_and_list_types():
    ground_truth = {
        "total": 1234.5,
        "date": "2025-03-14",
        "items": [{"name": "Mug", "qty": 2}, {"name": "Tote", "qty": 1}],
        "code": "0100",
    }
    prediction = {
        "total": "1,234.50",
        "date": "14 Mar 2025",
        "items": [
            {"name": "tote", "qty": "1"},
            {"name": "MUG", "qty": "2"},
        ],
        "code": "100",
    }

    result = score_extraction(prediction, ground_truth)

    assert result["fields"]["total"]["outcome"] == "match"
    assert result["fields"]["date"]["outcome"] == "match"
    assert result["fields"]["items"]["outcome"] == "match"
    assert result["fields"]["items"]["list"]["matched_cells"] == 4
    assert result["fields"]["code"]["outcome"] == "mismatch"


def test_summary_table_and_cli_json_output(tmp_path, capsys):
    schema = Schema.from_dict(
        {
            "name": "CliSample",
            "fields": [{"name": "invoice_number", "description": "Invoice number."}],
        }
    )
    prediction = {"invoice_number": _envelope("INV-1", ["grounded"])}
    ground_truth = {"invoice_number": "INV-1"}
    prediction_path = tmp_path / "prediction.json"
    ground_truth_path = tmp_path / "ground_truth.json"
    schema_path = tmp_path / "schema.json"
    output_path = tmp_path / "score.json"
    prediction_path.write_text(json.dumps(prediction), encoding="utf-8")
    ground_truth_path.write_text(json.dumps(ground_truth), encoding="utf-8")
    schema_path.write_text(json.dumps(schema.model_dump()), encoding="utf-8")

    assert (
        main(
            [
                str(prediction_path),
                str(ground_truth_path),
                "--schema",
                str(schema_path),
            ]
        )
        == 0
    )
    table = capsys.readouterr().out
    assert "Fields correct: 1/1 (100.0%)" in table
    assert "Field" in table and "Outcome" in table
    assert "invoice_number" in table
    assert "Grounding on non-null fields: 1/1 (100.0%) grounded" in table

    assert (
        main(
            [
                str(prediction_path),
                str(ground_truth_path),
                "--schema",
                str(schema_path),
                "--json",
                "--output",
                str(output_path),
            ]
        )
        == 0
    )
    payload = json.loads(capsys.readouterr().out)
    assert payload["aggregate"]["accuracy"] == 1.0
    assert json.loads(output_path.read_text(encoding="utf-8")) == payload

    assert "Fields correct" in format_summary_table(payload)


def test_real_eval_ground_truth_as_prediction_scores_perfect():
    manifest = json.loads(
        (ROOT / "benchmarks" / "eval_set" / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    entry = manifest[0]
    schema = Schema.from_file(ROOT / entry["schema"])
    ground_truth = json.loads(
        (ROOT / "benchmarks" / "eval_set" / entry["ground_truth"]).read_text(
            encoding="utf-8"
        )
    )
    prediction = {"_meta": {"truncated": False}}
    for field in schema.fields:
        value = ground_truth[field.name]
        prediction[field.name] = _envelope(
            value,
            ["grounded"] if value is not None else [],
        )

    result = score_extraction(prediction, ground_truth, schema)

    assert result["aggregate"]["accuracy"] == 1.0
    assert result["grounding"]["grounded_share"] == 1.0
    assert result["extra_fields"] == []
