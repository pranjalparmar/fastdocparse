"""Map extracted field values back to positioned parsed-document elements."""

from __future__ import annotations

from typing import Any

from .grounding import _is_present, check_substring
from .parsing import ParsedDocument, ParsedElement, ParsedPage
from .schema import Field


def _scalar_values(value: Any) -> list[Any]:
    """Flatten scalar or nested field values into values worth locating."""
    if not _is_present(value):
        return []
    if isinstance(value, dict):
        nested: list[Any] = []
        for item in value.values():
            nested.extend(_scalar_values(item))
        return nested
    if isinstance(value, (list, tuple, set)):
        nested = []
        for item in value:
            nested.extend(_scalar_values(item))
        return nested
    return [value]


def _iter_table_cells(element: ParsedElement):
    for child in element.children:
        if child.type == "table_cell":
            yield child
        elif child.type == "table_row":
            for cell in child.children:
                if cell.type == "table_cell":
                    yield cell


def _element_matches(element: ParsedElement, values: list[Any], field: Field) -> bool:
    if not element.text.strip():
        return False
    return any(
        check_substring(value, element.text, numeric=field.is_numeric, date=field.is_date)
        for value in values
    )


def _element_evidence(page: ParsedPage, element: ParsedElement) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "page": page.number,
        "type": element.type,
        "source": element.source,
        "text": element.text.strip(),
    }
    if element.id:
        evidence["element_id"] = element.id
    if element.bbox is not None:
        evidence["bbox"] = element.bbox.to_dict()
    if element.confidence is not None:
        evidence["confidence"] = element.confidence
    return evidence


def find_field_evidence(
    value: Any,
    field: Field,
    parsed: ParsedDocument | None,
    *,
    max_matches: int = 5,
) -> list[dict[str, Any]]:
    """Return positioned elements whose text grounds an extracted field value.

    Evidence is page-scoped and uses the same tolerant matching rules as grounding
    (numeric/date aware, case-insensitive, layout-tag free). Table containers are
    searched at cell granularity so evidence points to the cell rather than the
    whole grid. Both ``bbox`` (normalized) and the source page number are included.
    """
    if parsed is None or max_matches <= 0:
        return []
    values = _scalar_values(value)
    if not values:
        return []

    matches: list[dict[str, Any]] = []

    def visit_elements(page: ParsedPage, elements: list[ParsedElement]) -> None:
        for element in elements:
            if len(matches) >= max_matches:
                return
            if element.type == "table":
                for cell in _iter_table_cells(element):
                    if len(matches) >= max_matches:
                        return
                    if _element_matches(cell, values, field):
                        matches.append(_element_evidence(page, cell))
                continue
            if element.type == "table_row":
                visit_elements(page, element.children)
                continue
            if element.text.strip() and _element_matches(element, values, field):
                matches.append(_element_evidence(page, element))
                # A matching line/block already covers its children; don't duplicate.
                continue
            visit_elements(page, element.children)

    for page in parsed.pages:
        visit_elements(page, page.elements)
        if len(matches) >= max_matches:
            break
    return matches
