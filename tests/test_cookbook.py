"""Tests that keep the docs/cookbook examples in sync with the code."""

import json
from pathlib import Path
from unittest.mock import MagicMock

from fastdocparse.parser import DocumentParser
from fastdocparse.schema import Schema

COOKBOOK_DIR = Path(__file__).resolve().parent.parent / "docs" / "cookbook"


def _recorded_llm_response(published: dict) -> str:
    return json.dumps({name: entry["value"] for name, entry in published.items() if name != "_meta"})


def test_resume_cookbook_schema_loads():
    """Checks that the cookbook's resume schema loads and has the fields the page relies on."""
    schema = Schema.from_file(COOKBOOK_DIR / "resume.json")

    assert schema.get_field("full_name").required
    assert schema.get_field("email").required
    assert schema.get_field("work_experience").type == "list"
    assert schema.get_field("work_experience").sub_fields


def test_resume_cookbook_published_flags_match_the_pipeline():
    """Checks that replaying the recorded LLM answers through the real pipeline reproduces
    the published output, so a grounding change can't leave the page showing stale flags."""
    schema = Schema.from_file(COOKBOOK_DIR / "resume.json")
    published = json.loads((COOKBOOK_DIR / "sample_resume_output.json").read_text(encoding="utf-8"))
    client = MagicMock()
    client.extract.return_value = _recorded_llm_response(published)

    result = DocumentParser(client=client).extract((COOKBOOK_DIR / "sample_resume.pdf").read_bytes(), schema)

    assert result == published


def test_resume_cookbook_page_embeds_the_recorded_output():
    """Checks that the JSON shown on the page is the recorded output file, not a hand-edited copy."""
    page = (COOKBOOK_DIR / "resume-parsing.md").read_text(encoding="utf-8")
    recorded = (COOKBOOK_DIR / "sample_resume_output.json").read_text(encoding="utf-8").strip()

    assert f"```json\n{recorded}\n```" in page
