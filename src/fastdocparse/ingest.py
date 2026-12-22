"""Ingestion result carried from a format adapter into extraction.

The extraction pipeline still needs a text view for prompting, chunking, and
grounding. ``IngestedDocument`` keeps that text together with the optional
geometry-preserving parse, so structured evidence can travel through the
pipeline without changing the extraction contract for every caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .parsing import ParsedDocument, ParsedElement


def _count_elements(elements: list[ParsedElement]) -> int:
    """Count an element tree, including nested words and table cells."""
    return sum(1 + _count_elements(element.children) for element in elements)


@dataclass
class IngestedDocument:
    """A document's extraction text plus optional structured parse evidence.

    ``text`` is always present because it is what the existing LLM extraction and
    grounding stages consume. ``parsed`` is populated only when an ingestion route
    produced a geometry-preserving parse (currently the opt-in structured PDF
    route). Adapters may return a plain string instead; the parser normalizes that
    into an ``IngestedDocument`` with no structured evidence.
    """

    text: str
    parsed: ParsedDocument | None = None
    source: str = "text"
    diagnostics: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise TypeError("IngestedDocument.text must be a string")
        if not self.source.strip():
            raise ValueError("IngestedDocument.source must not be empty")

    @property
    def has_structured_parse(self) -> bool:
        """True when a non-empty structured document is available."""
        return self.parsed is not None and bool(self.parsed.pages)

    def to_metadata(self) -> dict[str, Any]:
        """Return a compact, JSON-safe summary for the extraction result's ``_meta``."""
        metadata: dict[str, Any] = {"source": self.source}
        if self.parsed is not None:
            metadata["pages"] = len(self.parsed.pages)
            metadata["elements"] = sum(
                _count_elements(page.elements) for page in self.parsed.pages
            )
            metadata["tables"] = sum(
                1
                for page in self.parsed.pages
                for element in page.elements
                if element.type == "table"
            )
            if "truncated" in self.parsed.metadata:
                metadata["parsed_truncated"] = bool(self.parsed.metadata["truncated"])
        if self.diagnostics:
            metadata["diagnostics"] = dict(self.diagnostics)
        return metadata
