import json
from pathlib import Path

import pytest

from benchmarks.eval_set.benchmark_extraction import (
    _to_number,
    aggregate_scores,
    run_benchmark,
    score_document,
)
from fastdocparse.schema import Schema

ROOT = Path(__file__).resolve().parent.parent


def _schema() -> Schema:
    return Schema.from_dict(
        {
            "name": "Sample",
            "fields": [
                {"name": "invoice_number", "description": "Invoice number."},
                {"name": "invoice_date", "description": "Invoice date.", "type": "date"},
                {"name": "total_price", "description": "Total price.", "type": "number"},
                {"name": "currency", "description": "Currency.", "enum": ["USD", "EUR"]},
                {"name": "importer_address", "description": "Importer address."},
                {"name": "on_document", "description": "Text on the document."},
                {
                    "name": "line_items",
                    "description": "Line items.",
                    "type": "list",
                    "sub_fields": [
                        {"name": "product_name", "description": "Product name."},
                        {"name": "quantity", "description": "Quantity."},
                    ],
                },
            ],
        }
    )


def test_to_number_tolerates_currency_prefix_and_separators():
    assert _to_number("USD 1,234.50") == 1234.5
    assert _to_number("$-5.00") == -5.0
    assert _to_number(True) is None
    assert _to_number("not a number") is None


def test_score_document_classifies_matches_missing_hallucinations_and_list_cells():
    schema = _schema()
    ground_truth = {
        "invoice_number": "INV-1",
        "invoice_date": "2025-03-14",
        "total_price": 1234.5,
        "currency": "USD",
        "importer_address": None,
        "on_document": "Hello",
        "line_items": [
            {"product_name": "Mug", "quantity": 2},
            {"product_name": "Tote", "quantity": 1},
        ],
    }
    result = {
        "invoice_number": {"value": "INV-1", "flags": ["grounded"], "evidence": [{"text": "INV-1"}]},
        "invoice_date": {"value": "2025-03-14", "flags": ["grounded"]},
        "total_price": {"value": "$1,234.50", "flags": ["grounded"], "evidence": []},
        "currency": {"value": "usd", "flags": ["grounded"]},
        "importer_address": {"value": "1 Fake St", "flags": []},
        "on_document": {"value": "", "flags": []},
        "line_items": {
            "value": [{"product_name": "Mug", "quantity": 2}],
            "flags": ["grounded"],
        },
    }

    score = score_document(result, ground_truth, schema)

    counts = score["counts"]
    assert counts["total"] == 7
    assert counts["match"] == 4  # invoice number, date, numeric total, enum case
    assert counts["hallucination"] == 1  # importer_address should be null
    assert counts["missing"] == 1  # on_document was blank
    assert counts["correct_null"] == 0
    assert counts["mismatch"] == 1  # line_items length differs
    assert counts["grounded"] == 5
    assert counts["ungrounded"] == 0
    assert score["list_cells"] == {
        "reference_cells": 4,
        "matched_cells": 2,
        "extra_rows": 0,
    }
    assert score["fields"]["currency"]["outcome"] == "match"
    assert score["fields"]["total_price"]["evidence_count"] == 0

    aggregate = aggregate_scores({"doc-1": {"format": "pdf", "score": score}})
    assert aggregate["top_level"]["accuracy"] == pytest.approx(4 / 7)
    assert aggregate["list_cells"]["recall"] == 0.5
    assert aggregate["by_format"]["pdf"]["top_level"]["total"] == 7


def test_aggregate_scores_splits_formats_and_computes_evidence_rate():
    one = {
        "counts": {
            "total": 2,
            "match": 1,
            "correct_null": 1,
            "missing": 0,
            "hallucination": 0,
            "mismatch": 0,
            "grounded": 1,
            "fields_with_evidence_key": 2,
            "fields_with_evidence": 1,
            "non_null_fields": 1,
            "non_null_fields_with_evidence": 1,
        },
        "list_cells": {"reference_cells": 0, "matched_cells": 0, "extra_rows": 0},
        "fields": {
            "a": {"outcome": "match"},
            "b": {"outcome": "correct_null"},
        },
    }
    two = {
        "counts": {
            "total": 1,
            "match": 0,
            "missing": 1,
            "non_null_fields": 1,
        },
        "list_cells": {"reference_cells": 1, "matched_cells": 1, "extra_rows": 0},
        "fields": {"a": {"outcome": "missing"}},
    }

    aggregate = aggregate_scores(
        {
            "pdf": {"format": "pdf", **one},
            "png": {"format": "png", **two},
        }
    )

    assert aggregate["top_level"]["total"] == 3
    assert aggregate["top_level"]["accuracy"] == pytest.approx(2 / 3)
    assert aggregate["by_format"]["pdf"]["top_level"]["accuracy"] == 1.0
    assert aggregate["by_format"]["png"]["top_level"]["accuracy"] == 0.0
    assert aggregate["by_format"]["png"]["documents"] == 1
    assert aggregate["evidence"]["non_null_evidence_rate"] == 0.5
    assert aggregate["by_field"]["a"]["accuracy"] == 0.5


class _FakeLLMClient:
    def __init__(self, payload: dict):
        self.payload = payload
        self.prompts: list[str] = []

    def extract(self, prompt: str, document_text: str, **_kwargs) -> str:
        self.prompts.append(prompt)
        return json.dumps(self.payload)


def test_run_benchmark_compares_variants_on_real_eval_document_with_fake_client():
    ground_truth = json.loads(
        (ROOT / "benchmarks" / "eval_set" / "ground_truth" / "inv_01_clean.json").read_text(encoding="utf-8")
    )
    client = _FakeLLMClient(ground_truth)

    report = run_benchmark(
        variants=["legacy", "structured+evidence"],
        ids=["inv_01_clean"],
        model="fake-model",
        client=client,
    )

    assert report["documents"] == 1
    assert report["request_timeout_seconds"] == 60.0
    assert set(report["variants"]) == {"legacy", "structured+evidence"}
    legacy = report["variants"]["legacy"]
    structured = report["variants"]["structured+evidence"]
    assert legacy["aggregate"]["top_level"]["accuracy"] == 1.0
    assert structured["aggregate"]["top_level"]["accuracy"] == 1.0
    assert legacy["aggregate"]["evidence"]["fields_with_evidence_key"] == 0
    assert structured["aggregate"]["evidence"]["fields_with_evidence_key"] == 9
    assert structured["aggregate"]["evidence"]["non_null_fields_with_evidence"] > 0
    assert structured["per_document"]["inv_01_clean"]["result"]["invoice_number"]["evidence"]
    assert structured["per_document"]["inv_01_clean"]["result"]["_meta"]["ingest"]["source"] == "pdf_structured"
    assert "structured Markdown rendering" not in client.prompts[0]
    assert "structured Markdown rendering" in client.prompts[-1]


def test_run_benchmark_rejects_unknown_variant_and_document_id():
    with pytest.raises(ValueError, match="Unknown variant"):
        run_benchmark(variants=["nope"], client=object())

    with pytest.raises(ValueError, match="Unknown document id"):
        run_benchmark(ids=["missing_doc"], client=object())

    with pytest.raises(ValueError, match="request_timeout"):
        run_benchmark(request_timeout=0, client=object())
