"""Consistency checks for the synthetic benchmark eval set in benchmarks/eval_set/ (#99).

These don't run any extraction. They guard the set itself: every document has ground
truth, the ground truth matches its schema's field names, the committed files are what
the generator produces, and every text value in a digital PDF's ground truth is actually
printed in that PDF (so the answer key can't silently drift away from the document).
"""
import importlib.util
import json
import re
import sys
from pathlib import Path

import pymupdf
import pytest

from fastdocparse.schema import Schema

ROOT = Path(__file__).resolve().parent.parent
EVAL_DIR = ROOT / "benchmarks" / "eval_set"
MANIFEST = json.loads((EVAL_DIR / "manifest.json").read_text(encoding="utf-8"))


def _load_generator():
    spec = importlib.util.spec_from_file_location("eval_set_generate", EVAL_DIR / "generate.py")
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules, so register before exec.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def _pdf_text(path: Path) -> str:
    with pymupdf.open(path) as doc:
        return "".join(page.get_text() for page in doc)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def test_manifest_covers_the_requested_mix():
    assert 10 <= len(MANIFEST) <= 15
    ids = [e["id"] for e in MANIFEST]
    assert len(ids) == len(set(ids))
    assert any("handwritten" in i for i in ids)
    assert any("multicolumn" in i for i in ids)
    assert {e["category"] for e in MANIFEST} == {"sweet_spot", "weak_spot"}


@pytest.mark.parametrize("entry", MANIFEST, ids=lambda e: e["id"])
def test_ground_truth_matches_schema(entry):
    assert (EVAL_DIR / entry["document"]).is_file()
    schema = Schema.from_file(ROOT / entry["schema"])
    gt = json.loads((EVAL_DIR / entry["ground_truth"]).read_text(encoding="utf-8"))
    assert set(gt) == {f.name for f in schema.fields}
    for f in schema.fields:
        if f.required:
            assert gt[f.name] is not None, f"required field {f.name} has no ground truth"
        if f.enum and gt[f.name] is not None:
            assert gt[f.name] in f.enum
        if f.sub_fields:
            for row in gt[f.name]:
                assert set(row) == {s.name for s in f.sub_fields}


@pytest.mark.parametrize("entry", [e for e in MANIFEST if e["format"] == "pdf"], ids=lambda e: e["id"])
def test_pdf_ground_truth_text_is_printed_in_document(entry):
    schema = Schema.from_file(ROOT / entry["schema"])
    gt = json.loads((EVAL_DIR / entry["ground_truth"]).read_text(encoding="utf-8"))
    text = _norm(_pdf_text(EVAL_DIR / entry["document"]))

    def check(value, field):
        # Dates are normalized and numbers are formatted in the document, so only
        # plain text values are expected verbatim (case-insensitive: enums are title-cased).
        if isinstance(value, str) and not field.is_date:
            assert _norm(value) in text, f"{field.name}={value!r} not found in {entry['document']}"

    for f in schema.fields:
        if f.sub_fields:
            for row in gt[f.name]:
                for s in f.sub_fields:
                    check(row[s.name], s)
        else:
            check(gt[f.name], f)


def test_committed_files_match_generator_output(tmp_path):
    _load_generator().generate(tmp_path)
    assert json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8")) == MANIFEST
    for entry in MANIFEST:
        fresh = json.loads((tmp_path / entry["ground_truth"]).read_text(encoding="utf-8"))
        committed = json.loads((EVAL_DIR / entry["ground_truth"]).read_text(encoding="utf-8"))
        assert fresh == committed, f"{entry['ground_truth']} is stale: rerun generate.py"
        if entry["format"] == "pdf":
            # Compare text, not bytes: PyMuPDF versions may serialize differently.
            assert _pdf_text(tmp_path / entry["document"]) == _pdf_text(EVAL_DIR / entry["document"])
