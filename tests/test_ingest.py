import pytest

from fastdocparse.ingest import IngestedDocument
from fastdocparse.parsing import ParsedDocument, ParsedElement, ParsedPage


def _parsed_document() -> ParsedDocument:
    return ParsedDocument(
        source_format="pdf",
        metadata={"truncated": False},
        pages=[
            ParsedPage(
                number=1,
                width=300,
                height=200,
                units="pt",
                elements=[
                    ParsedElement(
                        type="text_block",
                        text="Invoice INV-42",
                        source="pdf_text",
                        children=[
                            ParsedElement(type="word", text="Invoice", source="pdf_text"),
                        ],
                    ),
                    ParsedElement(
                        type="table",
                        source="pdf_table",
                        children=[
                            ParsedElement(type="table_cell", text="4.00", source="pdf_table"),
                        ],
                    ),
                ],
            )
        ],
    )


def test_ingested_document_requires_text_and_source():
    with pytest.raises(TypeError, match="text"):
        IngestedDocument(text=None)  # type: ignore[arg-type]

    with pytest.raises(ValueError, match="source"):
        IngestedDocument(text="text", source="  ")


def test_ingested_document_has_structured_parse_only_when_pages_exist():
    assert not IngestedDocument(text="plain text").has_structured_parse
    assert not IngestedDocument(text="plain text", parsed=ParsedDocument()).has_structured_parse
    assert IngestedDocument(text="parsed text", parsed=_parsed_document()).has_structured_parse


def test_ingested_document_metadata_counts_nested_elements_and_tables():
    ingested = IngestedDocument(
        text="parsed text",
        parsed=_parsed_document(),
        source="pdf_structured",
        diagnostics={"structured_fallback": None},
    )

    assert ingested.to_metadata() == {
        "source": "pdf_structured",
        "pages": 1,
        "elements": 4,
        "tables": 1,
        "parsed_truncated": False,
        "diagnostics": {"structured_fallback": None},
    }


def test_ingested_document_metadata_omits_parse_counts_for_text_only_routes():
    assert IngestedDocument(text="plain text", source="pdf_text").to_metadata() == {
        "source": "pdf_text"
    }
