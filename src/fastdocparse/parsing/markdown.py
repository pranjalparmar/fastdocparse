"""Render the parsed document model as readable, page-aware Markdown."""

from __future__ import annotations

from dataclasses import dataclass

from .models import ParsedDocument, ParsedElement, ParsedPage

_INFERRED_TABLE_NOTE = "> Inferred table; row grouping and headers may be approximate."


def parsed_document_to_markdown(document: ParsedDocument, structured_mode: bool = False) -> str:
    """Render parsed structure for text-based consumers such as LLM extraction.

    The structured document remains the canonical representation; this is a
    convenient view that preserves page boundaries and table rows/cells. It is
    intentionally not a replacement for the source geometry or provenance.
    """
    pages: list[str] = []
    for page in document.pages:
        body = _page_to_markdown(page, structured_mode=structured_mode)
        if body:
            pages.append(f"--- PAGE {page.number} ---\n{body}")
    return "\n\n".join(pages)


def _page_to_markdown(page: ParsedPage, structured_mode: bool = False) -> str:
    elements = sorted(
        page.elements,
        key=lambda element: (
            element.bbox.y0 if element.bbox is not None else 0.0,
            element.bbox.x0 if element.bbox is not None else 0.0,
        ),
    )
    rendered = [
        text
        for element in elements
        if (text := _element_to_markdown(element, page, structured_mode=structured_mode))
    ]
    return "\n\n".join(rendered)


def _element_to_markdown(element: ParsedElement, page: ParsedPage, structured_mode: bool = False) -> str:
    if element.type == "table":
        table = _table_to_markdown(element)
        if table and element.source == "pdf_layout_inference":
            return _INFERRED_TABLE_NOTE + "\n\n" + table
        return table
    if element.type in {"text_block", "line", "paragraph", "heading", "title", "caption"}:
        text = element.text.strip()
        if structured_mode and element.bbox is not None:
            x_position = int(element.bbox.x0 * page.width)
            return f"[X:{x_position}] {text}"
        return text
    # Words are children of lines and blocks, and images have no recognized text.
    # Emitting either here would duplicate text or suggest image content we do not have.
    return ""


def _table_to_markdown(table: ParsedElement) -> str:
    if not table.children:
        return ""

    if all(child.type == "table_row" for child in table.children):
        rows = [
            [cell.text.strip().replace("\n", " ") for cell in row.children]
            for row in table.children
        ]
        headers = table.attributes.get("column_headers")
        if isinstance(headers, list) and headers:
            header = [str(value).strip() for value in headers]
        else:
            header = []
    else:
        # PyMuPDF's table adapter stores cells as children with row/column indexes.
        indexed: dict[int, dict[int, str]] = {}
        for cell in table.children:
            if cell.type != "table_cell":
                continue
            row_index = cell.attributes.get("row")
            column_index = cell.attributes.get("column")
            if isinstance(row_index, int) and isinstance(column_index, int):
                indexed.setdefault(row_index, {})[column_index] = cell.text.strip().replace("\n", " ")
        if not indexed:
            return ""
        width = max((max(row) for row in indexed.values()), default=-1) + 1
        rows = [
            [indexed.get(row_index, {}).get(column_index, "") for column_index in range(width)]
            for row_index in range(max(indexed) + 1)
        ]
        # Detected PDF grids have no separate header annotation; use the first
        # extracted row as a header only when there are further data rows.
        # One-row layouts (for example seller/buyer contact panels) have no
        # evidence that their only row contains column names.
        header = rows.pop(0) if len(rows) > 1 else []

    width = max([len(header), *(len(row) for row in rows)], default=0)
    if width == 0:
        return ""
    if not header:
        header = [f"Column {index + 1}" for index in range(width)]
    header = (header + [""] * width)[:width]
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join(["---"] * width) + " |"]
    for row in rows:
        padded = (row + [""] * width)[:width]
        if any(padded):
            lines.append("| " + " | ".join(padded) + " |")
    return "\n".join(lines)


@dataclass
class _ElementUnit:
    """One rendered block that can be packed into a chunk without splitting mid-line."""

    text: str
    caveat: str | None = None
    table_lines: list[str] | None = None

    def full_text(self) -> str:
        if self.caveat:
            return f"{self.caveat}\n\n{self.text}"
        return self.text


def _page_units(page: ParsedPage, structured_mode: bool) -> list[_ElementUnit]:
    elements = sorted(
        page.elements,
        key=lambda element: (
            element.bbox.y0 if element.bbox is not None else 0.0,
            element.bbox.x0 if element.bbox is not None else 0.0,
        ),
    )
    units: list[_ElementUnit] = []
    for element in elements:
        if element.type == "table":
            table = _table_to_markdown(element)
            if not table:
                continue
            caveat = _INFERRED_TABLE_NOTE if element.source == "pdf_layout_inference" else None
            units.append(_ElementUnit(text=table, caveat=caveat, table_lines=table.splitlines()))
            continue
        text = _element_to_markdown(element, page, structured_mode=structured_mode)
        if text:
            units.append(_ElementUnit(text=text))
    return units


def _hard_split(header: str, text: str, budget: int) -> list[str]:
    return [
        f"{header}\n{text[start:start + budget]}"
        for start in range(0, len(text), budget)
    ]


def _split_table(unit: _ElementUnit, budget: int) -> list[str] | None:
    """Split an oversized table at row boundaries, repeating its header and caveat.

    Returns None when even a single row plus header exceeds the budget, so the
    caller can fall back to a character-level split.
    """
    lines = unit.table_lines
    if not lines or len(lines) < 3:
        return None
    prefix = f"{unit.caveat}\n\n" if unit.caveat else ""
    header = prefix + "\n".join(lines[:2])
    if len(header) > budget:
        return None
    rows = lines[2:]
    split: list[str] = []
    body = header
    for row in rows:
        candidate = f"{body}\n{row}"
        if len(candidate) <= budget:
            body = candidate
            continue
        if body == header or len(header) + 1 + len(row) > budget:
            return None
        split.append(body)
        body = f"{header}\n{row}"
    split.append(body)
    return split


def _chunk_page(header: str, units: list[_ElementUnit], max_chars: int) -> list[str]:
    """Pack one page's rendered blocks into chunks that respect ``max_chars``."""
    if len(header) + 1 >= max_chars:
        page_text = "\n\n".join(unit.full_text() for unit in units)
        return _hard_split(header, page_text, max_chars)

    budget = max_chars - len(header) - 1
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0

    def flush() -> None:
        nonlocal current, current_len
        if current:
            chunks.append(header + "\n" + "\n\n".join(current))
            current = []
            current_len = 0

    def append_current(text: str) -> bool:
        nonlocal current_len
        separator = 2 if current else 0
        if current_len + separator + len(text) <= budget:
            current.append(text)
            current_len += separator + len(text)
            return True
        return False

    for unit in units:
        full_text = unit.full_text()
        if append_current(full_text):
            continue

        flush()
        if append_current(full_text):
            continue

        if unit.table_lines is None:
            chunks.extend(_hard_split(header, full_text, budget))
            continue

        table_parts = _split_table(unit, budget)
        if table_parts is None:
            chunks.extend(_hard_split(header, full_text, budget))
        else:
            chunks.extend(f"{header}\n{part}" for part in table_parts)

    flush()
    return [chunk for chunk in chunks if chunk.strip()]


def chunk_parsed_document(
    document: ParsedDocument,
    *,
    max_tokens: int = 3000,
    structured_mode: bool = False,
) -> list[str]:
    """Split a parsed document into page-aware chunks at element boundaries.

    Unlike a character cutoff on rendered Markdown, this keeps text blocks and
    table rows intact, repeats the page header on every chunk, and repeats a
    table's header row (plus any inferred-table caveat) when a large table has
    to span chunks. Character-level splitting is only a last resort for a single
    block or row that exceeds the budget on its own.
    """
    if max_tokens <= 0:
        raise ValueError(f"max_tokens must be positive, got {max_tokens}")
    max_chars = max_tokens * 4
    chunks: list[str] = []
    for page in document.pages:
        units = _page_units(page, structured_mode=structured_mode)
        if not units:
            continue
        chunks.extend(_chunk_page(f"--- PAGE {page.number} ---", units, max_chars))
    return chunks
