from fastdocparse.evidence import find_field_evidence
from fastdocparse.parsing import BBox, ParsedDocument, ParsedElement, ParsedPage
from fastdocparse.schema import Field


def _document() -> ParsedDocument:
    line = ParsedElement(
        type="line",
        text="Invoice INV-42",
        bbox=BBox(0.1, 0.1, 0.5, 0.15),
        source="pdf_text",
        children=[
            ParsedElement(type="word", text="INV-42", source="pdf_text", id="p1-e4"),
        ],
        id="p1-e2",
    )
    block = ParsedElement(
        type="text_block",
        text="Invoice INV-42",
        bbox=BBox(0.1, 0.1, 0.5, 0.15),
        source="pdf_text",
        children=[line],
        id="p1-e1",
    )
    table = ParsedElement(
        type="table",
        source="pdf_table",
        id="p1-e5",
        children=[
            ParsedElement(
                type="table_row",
                source="pdf_table",
                id="p1-e6",
                children=[
                    ParsedElement(
                        type="table_cell",
                        text="Widget",
                        bbox=BBox(0.1, 0.3, 0.4, 0.35),
                        source="pdf_table",
                        id="p1-e7",
                    ),
                    ParsedElement(
                        type="table_cell",
                        text="$42.00",
                        bbox=BBox(0.5, 0.3, 0.8, 0.35),
                        source="pdf_table",
                        id="p1-e8",
                    ),
                ],
            ),
            ParsedElement(
                type="table_row",
                source="pdf_table",
                id="p1-e9",
                children=[
                    ParsedElement(
                        type="table_cell",
                        text="1,234.50",
                        source="pdf_table",
                        id="p1-e10",
                    ),
                    ParsedElement(
                        type="table_cell",
                        text="22Apr2021",
                        source="pdf_table",
                        id="p1-e11",
                    ),
                ],
            ),
        ],
    )
    return ParsedDocument(
        source_format="pdf",
        pages=[ParsedPage(number=1, width=300, height=200, units="pt", elements=[block, table])],
    )


def test_find_field_evidence_matches_block_and_does_not_duplicate_children():
    evidence = find_field_evidence(
        "INV-42",
        Field(name="invoice_number", description="invoice number"),
        _document(),
    )

    assert evidence == [
        {
            "page": 1,
            "type": "text_block",
            "source": "pdf_text",
            "text": "Invoice INV-42",
            "element_id": "p1-e1",
            "bbox": {"x0": 0.1, "y0": 0.1, "x1": 0.5, "y1": 0.15},
        }
    ]


def test_find_field_evidence_matches_table_cells():
    evidence = find_field_evidence(
        "$42.00",
        Field(name="price", description="price"),
        _document(),
    )

    assert len(evidence) == 1
    assert evidence[0]["type"] == "table_cell"
    assert evidence[0]["element_id"] == "p1-e8"
    assert evidence[0]["text"] == "$42.00"


def test_find_field_evidence_handles_list_values_and_source_order():
    evidence = find_field_evidence(
        [{"description": "Widget", "price": "$42.00"}],
        Field(name="items", description="items", type="list"),
        _document(),
    )

    assert [item["element_id"] for item in evidence] == ["p1-e7", "p1-e8"]


def test_find_field_evidence_uses_numeric_and_date_matching():
    document = _document()

    assert find_field_evidence(
        "1234.5",
        Field(name="total", description="total", type="number"),
        document,
    )[0]["element_id"] == "p1-e10"
    assert find_field_evidence(
        "2021-04-22",
        Field(name="date", description="date", type="date"),
        document,
    )[0]["element_id"] == "p1-e11"


def test_find_field_evidence_returns_empty_for_missing_value_or_parse():
    field = Field(name="invoice_number", description="invoice number")

    assert find_field_evidence(None, field, _document()) == []
    assert find_field_evidence("", field, _document()) == []
    assert find_field_evidence("INV-42", field, None) == []
    assert find_field_evidence("not present", field, _document()) == []


def test_find_field_evidence_respects_max_matches():
    document = ParsedDocument(
        source_format="pdf",
        pages=[
            ParsedPage(
                number=page_number,
                width=100,
                height=100,
                units="pt",
                elements=[
                    ParsedElement(
                        type="text_block",
                        text="Total 10.00",
                        source="pdf_text",
                        id=f"p{page_number}-e1",
                    )
                ],
            )
            for page_number in range(1, 4)
        ],
    )

    evidence = find_field_evidence(
        "10.00",
        Field(name="total", description="total", type="number"),
        document,
        max_matches=2,
    )

    assert [item["page"] for item in evidence] == [1, 2]
