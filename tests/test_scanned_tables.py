from io import BytesIO
from unittest.mock import patch

import pymupdf
import pytest
from PIL import Image, ImageDraw

from fastdocparse.parsing import parse_pdf_document
from fastdocparse.parsing.scanned_tables import (
    ScannedTableCell,
    ScannedTable,
    build_scanned_table_elements,
    detect_scanned_tables,
)


def _png_bytes(image: Image.Image) -> bytes:
    stream = BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def _grid_image(*, merged: bool = False) -> Image.Image:
    image = Image.new("RGB", (600, 400), "white")
    draw = ImageDraw.Draw(image)
    xs = [60, 180, 300, 420, 540]
    ys = [40, 140, 240, 360]
    for x in xs:
        if merged and x == 300:
            # Leave the middle segment open to create a 1x2 merged cell.
            draw.line([(x, ys[0]), (x, ys[1])], fill="black", width=3)
            draw.line([(x, ys[2]), (x, ys[-1])], fill="black", width=3)
        else:
            draw.line([(x, ys[0]), (x, ys[-1])], fill="black", width=3)
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill="black", width=3)
    return image


def test_detect_scanned_tables_finds_ruled_grid():
    tables = detect_scanned_tables(_png_bytes(_grid_image()))

    assert len(tables) == 1
    table = tables[0]
    assert table.bbox == pytest.approx((0.1, 0.1, 0.9, 0.9), abs=0.01)
    assert len(table.cells) == 12
    assert all(cell.row_span == 1 and cell.column_span == 1 for cell in table.cells)
    assert {(cell.row, cell.column) for cell in table.cells} == {
        (row, column) for row in range(3) for column in range(4)
    }


def test_detect_scanned_tables_recovers_missing_rule_as_span():
    tables = detect_scanned_tables(_png_bytes(_grid_image(merged=True)))

    assert len(tables) == 1
    merged_cells = [
        cell for cell in tables[0].cells if cell.row_span > 1 or cell.column_span > 1
    ]
    assert [(cell.row, cell.column, cell.row_span, cell.column_span) for cell in merged_cells] == [
        (1, 1, 1, 2)
    ]
    assert len(tables[0].cells) == 11


def test_detect_scanned_tables_returns_empty_for_blank_or_invalid_image():
    assert detect_scanned_tables(_png_bytes(Image.new("RGB", (600, 400), "white"))) == []
    assert detect_scanned_tables(b"not-an-image") == []


def test_build_scanned_table_elements_maps_ocr_to_cells_in_reading_order():
    table = ScannedTable(
        bbox=(0.1, 0.1, 0.9, 0.6),
        cells=(
            ScannedTableCell(bbox=(0.1, 0.1, 0.5, 0.3), row=0, column=0, column_span=2),
            ScannedTableCell(bbox=(0.1, 0.3, 0.5, 0.6), row=1, column=0),
            ScannedTableCell(bbox=(0.5, 0.3, 0.9, 0.6), row=1, column=1),
        ),
    )
    detections = [
        ("12.50", (300.0, 300.0, 420.0, 330.0), 0.8),
        ("Description", (120.0, 120.0, 300.0, 150.0), 0.9),
        ("Free", (100.0, 10.0, 200.0, 30.0), 0.95),
        ("Second line", (120.0, 170.0, 320.0, 195.0), 0.7),
        ("Unit price", (200.0, 130.0, 380.0, 155.0), 1.0),
        ("Qty", (520.0, 350.0, 600.0, 380.0), 0.6),
    ]

    elements, consumed = build_scanned_table_elements(
        [table], detections, image_width=1000, image_height=1000
    )

    assert consumed == {0, 1, 3, 4, 5}
    assert len(elements) == 1
    table_element = elements[0]
    assert table_element.type == "table"
    assert table_element.source == "scanned_table"
    assert table_element.attributes["row_count"] == 2
    assert table_element.attributes["column_count"] == 2
    assert table_element.attributes["cell_count"] == 3
    cells = table_element.children
    assert [cell.text for cell in cells] == [
        "Description Unit price\nSecond line",
        "12.50",
        "Qty",
    ]
    assert cells[0].confidence == pytest.approx((0.9 + 1.0 + 0.7) / 3)
    assert cells[0].attributes == {
        "row": 0,
        "column": 0,
        "row_span": 1,
        "column_span": 2,
    }
    assert cells[1].text == "12.50"
    assert cells[1].confidence == pytest.approx(0.8)
    assert cells[2].confidence == pytest.approx(0.6)


def test_parse_scanned_pdf_emits_table_cells_and_suppresses_duplicate_ocr_text():
    image_stream = BytesIO()
    _grid_image().save(image_stream, format="PNG")
    pdf = pymupdf.open()
    page = pdf.new_page(width=600, height=400)
    page.insert_image(page.rect, stream=image_stream.getvalue())
    data = pdf.tobytes()
    pdf.close()

    # OCR coordinates are in the 2x (1200x800) rendered pixmap.
    detections = [
        ("Title", (200.0, 20.0, 500.0, 60.0), 0.98),
        ("Item", (240.0, 160.0, 420.0, 200.0), 0.92),
        ("Qty", (960.0, 640.0, 1040.0, 680.0), 0.88),
    ]
    with patch(
        "fastdocparse.ocr_engine.extract_positioned_text_from_image_ocr",
        return_value=detections,
    ):
        parsed = parse_pdf_document(data)

    elements = parsed.pages[0].elements
    tables = [element for element in elements if element.type == "table"]
    assert len(tables) == 1
    assert tables[0].source == "scanned_table"
    assert tables[0].bbox is not None
    assert (
        tables[0].bbox.x0,
        tables[0].bbox.y0,
        tables[0].bbox.x1,
        tables[0].bbox.y1,
    ) == pytest.approx((0.1, 0.1, 0.9, 0.9), abs=0.02)
    cell_texts = [cell.text for cell in tables[0].children]
    assert "Item" in cell_texts
    assert "Qty" in cell_texts

    ocr_blocks = [element for element in elements if element.source == "positioned_ocr"]
    assert len(ocr_blocks) == 1
    assert ocr_blocks[0].text == "Title"
