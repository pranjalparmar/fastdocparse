"""Offline ruled-table detection for image-only/scanned pages.

The detector uses classical OpenCV morphology: adaptive binarization followed
by horizontal/vertical line opening, coarse grid localization, and per-table
line/merged-cell reconstruction. OCR text stays in the separate OCR engine; this
module only maps OCR boxes into detected cells and suppresses free-flow OCR text
that belongs to a table.

Coordinates exposed by the public dataclasses are normalized to the image:
``(0, 0)`` is top-left and ``(1, 1)`` is bottom-right.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

try:
    import cv2
    import numpy as np
except ImportError:  # pragma: no cover - rapidocr normally installs both
    cv2 = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]

from .models import BBox, ParsedElement

logger = logging.getLogger(__name__)

_MAX_PROCESS_DIM = 2000
_ADAPTIVE_BLOCK_SIZE = 31
_ADAPTIVE_C = 4
_HORIZONTAL_FRACTION = 0.03
_VERTICAL_FRACTION = 0.02
_MIN_HORIZONTAL_LINE = 20
_MIN_VERTICAL_LINE = 15
_PROJECTION_THRESHOLD = 0.22
_LINE_CLUSTER_GAP = 4
_BOUNDARY_PRESENCE_THRESHOLD = 0.45


@dataclass(frozen=True)
class ScannedTableCell:
    """One detected cell, with normalized geometry and zero-based grid indices."""

    bbox: tuple[float, float, float, float]
    row: int
    column: int
    row_span: int = 1
    column_span: int = 1


@dataclass(frozen=True)
class ScannedTable:
    """One detected ruled table on a scanned page."""

    bbox: tuple[float, float, float, float]
    cells: tuple[ScannedTableCell, ...]


@dataclass(frozen=True)
class _OCRDetection:
    index: int
    text: str
    bbox: tuple[float, float, float, float]
    confidence: float


def detect_scanned_tables(image_bytes: bytes) -> list[ScannedTable]:
    """Detect ruled tables and cells in an encoded image.

    Returns an empty list when OpenCV/NumPy is unavailable or the image is
    blank, invalid, or contains no grid-like table lines.
    """
    if cv2 is None or np is None:
        logger.debug("OpenCV/NumPy unavailable; skipping scanned-table detection.")
        return []
    try:
        encoded = np.frombuffer(image_bytes, dtype=np.uint8)
        gray = cv2.imdecode(encoded, cv2.IMREAD_GRAYSCALE)
    except (TypeError, ValueError, cv2.error):
        logger.debug("Could not decode image for scanned-table detection.", exc_info=True)
        return []
    if gray is None or gray.size == 0:
        return []
    try:
        return _detect_from_grayscale(gray)
    except (cv2.error, TypeError, ValueError, MemoryError):
        logger.debug("Scanned-table detection failed; skipping tables.", exc_info=True)
        return []


def _detect_from_grayscale(gray) -> list[ScannedTable]:
    height, width = gray.shape[:2]
    if min(height, width) < _ADAPTIVE_BLOCK_SIZE:
        return []

    scale = min(1.0, _MAX_PROCESS_DIM / max(height, width))
    if scale < 1.0:
        resized = cv2.resize(
            gray,
            (max(1, round(width * scale)), max(1, round(height * scale))),
            interpolation=cv2.INTER_AREA,
        )
    else:
        resized = gray
    process_height, process_width = resized.shape[:2]

    tables: list[ScannedTable] = []
    for coarse_box in _coarse_table_regions(resized):
        refined = _refine_table(resized, coarse_box)
        if refined is None:
            continue
        table_box, cell_specs = refined
        normalized_table = _normalize_box(table_box, process_width, process_height)
        if normalized_table is None:
            continue
        cells: list[ScannedTableCell] = []
        for cell_box, row_start, row_end, col_start, col_end in cell_specs:
            normalized_cell = _normalize_box(cell_box, process_width, process_height)
            if normalized_cell is None:
                continue
            cells.append(
                ScannedTableCell(
                    bbox=normalized_cell,
                    row=row_start,
                    column=col_start,
                    row_span=row_end - row_start + 1,
                    column_span=col_end - col_start + 1,
                )
            )
        if cells:
            tables.append(ScannedTable(bbox=normalized_table, cells=tuple(cells)))
    return tables


def _adaptive_binary(gray):
    return cv2.adaptiveThreshold(
        gray,
        255,
        cv2.ADAPTIVE_THRESH_MEAN_C,
        cv2.THRESH_BINARY_INV,
        _ADAPTIVE_BLOCK_SIZE,
        _ADAPTIVE_C,
    )


def _remove_frame_lines(line_mask, axis: int):
    """Remove page-edge frame lines that would otherwise colonize a full scan.

    A page border is a very long line almost touching an image edge. Tables can
    also sit near an edge, so only lines within 1.2% of the border and spanning
    at least 88% of the page are discarded.
    """
    height, width = line_mask.shape[:2]
    count, labels, stats, _ = cv2.connectedComponentsWithStats(line_mask, connectivity=8)
    cleaned = np.zeros_like(line_mask)
    for component in range(1, count):
        x, y, comp_width, comp_height, _ = stats[component]
        if axis == 0:
            near_edge = y < 0.012 * height or y + comp_height > 0.988 * height
            is_frame = near_edge and comp_width > 0.88 * width
        else:
            near_edge = x < 0.012 * width or x + comp_width > 0.988 * width
            is_frame = near_edge and comp_height > 0.88 * height
        if not is_frame:
            cleaned[labels == component] = 255
    return cleaned


def _coarse_table_regions(gray) -> list[list[int]]:
    """Find connected line-grid components that may contain ruled tables."""
    height, width = gray.shape[:2]
    binary = _adaptive_binary(gray)
    horizontal = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(
            cv2.MORPH_RECT, (max(_MIN_HORIZONTAL_LINE, int(width * _HORIZONTAL_FRACTION)), 1)
        ),
    )
    vertical = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(
            cv2.MORPH_RECT, (1, max(_MIN_VERTICAL_LINE, int(height * _VERTICAL_FRACTION)))
        ),
    )
    horizontal = _remove_frame_lines(horizontal, axis=0)
    vertical = _remove_frame_lines(vertical, axis=1)

    grid = cv2.bitwise_or(horizontal, vertical)
    grid = cv2.dilate(grid, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3)), iterations=1)
    count, _, stats, _ = cv2.connectedComponentsWithStats(grid, connectivity=8)
    regions: list[list[int]] = []
    for component in range(1, count):
        x, y, comp_width, comp_height, area = stats[component]
        if comp_width < width * 0.05 or comp_height < height * 0.02:
            continue
        if comp_width * comp_height < width * height * 0.004:
            continue
        regions.append([int(x), int(y), int(x + comp_width), int(y + comp_height), int(area)])

    # Prefer larger regions when one component is mostly nested inside another,
    # then merge horizontally aligned panels split by a scan seam (spreads).
    regions.sort(key=lambda region: (region[2] - region[0]) * (region[3] - region[1]), reverse=True)
    kept: list[list[int]] = []
    for region in regions:
        region_area = max(1, (region[2] - region[0]) * (region[3] - region[1]))
        contained = False
        for larger in kept:
            overlap_width = max(0, min(region[2], larger[2]) - max(region[0], larger[0]))
            overlap_height = max(0, min(region[3], larger[3]) - max(region[1], larger[1]))
            if overlap_width * overlap_height / region_area > 0.8:
                contained = True
                break
        if not contained:
            kept.append(region)

    merged = True
    while merged:
        merged = False
        for left_index in range(len(kept)):
            for right_index in range(left_index + 1, len(kept)):
                left, right = kept[left_index], kept[right_index]
                vertical_overlap = min(left[3], right[3]) - max(left[1], right[1])
                min_height = max(1, min(left[3] - left[1], right[3] - right[1]))
                horizontal_gap = max(left[0], right[0]) - min(left[2], right[2])
                if (
                    vertical_overlap / min_height > 0.65
                    and horizontal_gap <= max(width * 0.035, 15)
                    and abs(left[1] - right[1]) < height * 0.08
                    and abs(left[3] - right[3]) < height * 0.08
                ):
                    kept[left_index] = [
                        min(left[0], right[0]),
                        min(left[1], right[1]),
                        max(left[2], right[2]),
                        max(left[3], right[3]),
                        left[4] + right[4],
                    ]
                    kept.pop(right_index)
                    merged = True
                    break
            if merged:
                break
    kept.sort(key=lambda region: (region[1], region[0]))
    return kept


def _cluster_positions(profile, threshold: float, min_gap: int = _LINE_CLUSTER_GAP) -> list[float]:
    indices = np.where(profile >= threshold)[0]
    if len(indices) == 0:
        return []
    groups: list[list[int]] = [[int(indices[0])]]
    for position in indices[1:]:
        if int(position) - groups[-1][-1] <= min_gap:
            groups[-1].append(int(position))
        else:
            groups.append([int(position)])
    centers = [float(np.average(group, weights=profile[group])) for group in groups]
    merged: list[float] = []
    for center in centers:
        if merged and center - merged[-1] <= min_gap:
            merged[-1] = (merged[-1] + center) / 2
        else:
            merged.append(center)
    return merged


def _refine_table(gray, coarse_box: list[int]):
    """Recover row/column lines and rectangular merged cells for one candidate."""
    height, width = gray.shape[:2]
    x0, y0, x1, y1 = coarse_box[:4]
    margin = 6
    crop_x0 = max(0, x0 - margin)
    crop_y0 = max(0, y0 - margin)
    crop_x1 = min(width, x1 + margin)
    crop_y1 = min(height, y1 + margin)
    crop = gray[crop_y0:crop_y1, crop_x0:crop_x1]
    crop_height, crop_width = crop.shape[:2]
    if min(crop_height, crop_width) < 12:
        return None

    binary = _adaptive_binary(crop)
    horizontal_kernel = max(10, min(18, int(crop_width * 0.02)))
    vertical_kernel = max(6, min(15, int(crop_height * 0.008)))
    horizontal = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (horizontal_kernel, 1)),
    )
    vertical = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, vertical_kernel)),
    )
    horizontal = cv2.morphologyEx(
        horizontal,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (7, 1)),
    )
    vertical = cv2.morphologyEx(
        vertical,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (1, 7)),
    )
    horizontal_projection_mask = cv2.dilate(
        horizontal, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3))
    )
    vertical_projection_mask = cv2.dilate(
        vertical, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))
    )
    horizontal_profile = horizontal_projection_mask.sum(axis=1) / 255.0 / crop_width
    vertical_profile = vertical_projection_mask.sum(axis=0) / 255.0 / crop_height
    y_lines = [
        crop_y0 + position
        for position in _cluster_positions(horizontal_profile, _PROJECTION_THRESHOLD)
    ]
    x_lines = [
        crop_x0 + position
        for position in _cluster_positions(vertical_profile, _PROJECTION_THRESHOLD)
    ]
    if len(x_lines) < 2 or len(y_lines) < 2:
        return None
    if len(x_lines) < 3 and len(y_lines) < 3:
        return None

    table_box = [min(x_lines), min(y_lines), max(x_lines), max(y_lines)]
    if (
        table_box[3] - table_box[1] < height * 0.025
        or table_box[2] - table_box[0] < width * 0.04
    ):
        return None

    row_count = len(y_lines) - 1
    column_count = len(x_lines) - 1
    vertical_boundary_exists = np.zeros((row_count, max(0, column_count - 1)), dtype=bool)
    horizontal_boundary_exists = np.zeros((max(0, row_count - 1), column_count), dtype=bool)
    radius = 3

    for row in range(row_count):
        top = round(y_lines[row] - crop_y0)
        bottom = round(y_lines[row + 1] - crop_y0)
        start = min(top + 3, bottom)
        end = max(top + 3, bottom - 3)
        if end <= start:
            start, end = top, bottom
        for column in range(column_count - 1):
            boundary_x = round(x_lines[column + 1] - crop_x0)
            strip = vertical[
                max(0, start) : max(0, end),
                max(0, boundary_x - radius) : min(crop_width, boundary_x + radius + 1),
            ]
            presence = (strip.max(axis=1) > 0).mean() if strip.size else 0.0
            vertical_boundary_exists[row, column] = presence >= _BOUNDARY_PRESENCE_THRESHOLD

    for row in range(row_count - 1):
        boundary_y = round(y_lines[row + 1] - crop_y0)
        start_y = max(0, boundary_y - radius)
        end_y = min(crop_height, boundary_y + radius + 1)
        for column in range(column_count):
            left = round(x_lines[column] - crop_x0)
            right = round(x_lines[column + 1] - crop_x0)
            start_x = min(left + 3, right)
            end_x = max(left + 3, right - 3)
            if end_x <= start_x:
                start_x, end_x = left, right
            strip = horizontal[
                start_y:end_y,
                max(0, start_x) : max(0, end_x),
            ]
            presence = (strip.max(axis=0) > 0).mean() if strip.size else 0.0
            horizontal_boundary_exists[row, column] = presence >= _BOUNDARY_PRESENCE_THRESHOLD

    # Union adjacent grid slots when the separating rule is missing. This
    # recovers merged/spanned cells without needing a learned structure model.
    parent = list(range(row_count * column_count))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(first: int, second: int) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parent[second_root] = first_root

    for row in range(row_count):
        for column in range(column_count):
            current = row * column_count + column
            if column < column_count - 1 and not vertical_boundary_exists[row, column]:
                union(current, current + 1)
            if row < row_count - 1 and not horizontal_boundary_exists[row, column]:
                union(current, current + column_count)

    components: dict[int, list[int]] = {}
    for row in range(row_count):
        for column in range(column_count):
            root = find(row * column_count + column)
            if root not in components:
                components[root] = [row, row, column, column]
            else:
                bounds = components[root]
                bounds[0] = min(bounds[0], row)
                bounds[1] = max(bounds[1], row)
                bounds[2] = min(bounds[2], column)
                bounds[3] = max(bounds[3], column)

    cell_specs = [
        ((x_lines[col_start], y_lines[row_start], x_lines[col_end + 1], y_lines[row_end + 1]),
         row_start, row_end, col_start, col_end)
        for row_start, row_end, col_start, col_end in components.values()
    ]
    cell_specs.sort(key=lambda item: (item[1], item[3]))
    if len(cell_specs) < 2:
        return None
    return table_box, cell_specs


def _normalize_box(
    box: tuple[float, float, float, float] | list[float], width: int, height: int
) -> tuple[float, float, float, float] | None:
    if width <= 0 or height <= 0:
        return None
    x0 = max(0.0, min(1.0, float(box[0]) / width))
    y0 = max(0.0, min(1.0, float(box[1]) / height))
    x1 = max(0.0, min(1.0, float(box[2]) / width))
    y1 = max(0.0, min(1.0, float(box[3]) / height))
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _intersection_area(
    first: tuple[float, float, float, float], second: tuple[float, float, float, float]
) -> float:
    width = max(0.0, min(first[2], second[2]) - max(first[0], second[0]))
    height = max(0.0, min(first[3], second[3]) - max(first[1], second[1]))
    return width * height


def _contains_point(
    box: tuple[float, float, float, float], x: float, y: float
) -> bool:
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _cell_text(detections: list[_OCRDetection]) -> str:
    if not detections:
        return ""
    ordered = sorted(
        detections,
        key=lambda detection: (
            (detection.bbox[1] + detection.bbox[3]) / 2,
            detection.bbox[0],
        ),
    )
    lines: list[list[_OCRDetection]] = []
    for detection in ordered:
        detection_height = max(1e-4, detection.bbox[3] - detection.bbox[1])
        matching_line: list[_OCRDetection] | None = None
        for line in lines:
            line_top = min(item.bbox[1] for item in line)
            line_bottom = max(item.bbox[3] for item in line)
            overlap = max(0.0, min(detection.bbox[3], line_bottom) - max(detection.bbox[1], line_top))
            line_height = max(1e-4, line_bottom - line_top)
            if overlap / min(detection_height, line_height) >= 0.4:
                matching_line = line
                break
        if matching_line is None:
            lines.append([detection])
        else:
            matching_line.append(detection)
    lines.sort(
        key=lambda line: (
            sum((item.bbox[1] + item.bbox[3]) / 2 for item in line) / len(line),
            min(item.bbox[0] for item in line),
        )
    )
    rendered_lines = []
    for line in lines:
        line.sort(key=lambda item: item.bbox[0])
        rendered_lines.append(" ".join(item.text for item in line if item.text))
    return "\n".join(text for text in rendered_lines if text)


def build_scanned_table_elements(
    tables: list[ScannedTable],
    detections: list[tuple[str, tuple[float, float, float, float], float]],
    image_width: int,
    image_height: int,
) -> tuple[list[ParsedElement], set[int]]:
    """Attach OCR text to detected cells and suppress duplicate free OCR text.

    Returns the table elements plus the set of original detection indexes that
    were consumed by tables (their center falls inside a detected table region).
    """
    normalized_detections: list[_OCRDetection] = []
    if image_width > 0 and image_height > 0:
        for index, (text, raw_bbox, detection_confidence) in enumerate(detections):
            normalized_bbox = _normalize_box(raw_bbox, image_width, image_height)
            clean_text = str(text or "").strip()
            if normalized_bbox is None or not clean_text:
                continue
            normalized_detections.append(
                _OCRDetection(
                    index=index,
                    text=clean_text,
                    bbox=normalized_bbox,
                    confidence=max(0.0, min(1.0, float(detection_confidence))),
                )
            )

    consumed: set[int] = set()
    elements: list[ParsedElement] = []
    for table_index, table in enumerate(tables):
        table_detections: dict[int, list[_OCRDetection]] = {
            cell_index: [] for cell_index in range(len(table.cells))
        }
        for detection in normalized_detections:
            if detection.index in consumed:
                continue
            center_x = (detection.bbox[0] + detection.bbox[2]) / 2
            center_y = (detection.bbox[1] + detection.bbox[3]) / 2
            if not _contains_point(table.bbox, center_x, center_y):
                continue
            consumed.add(detection.index)
            target_index: int | None = None
            for cell_index, cell in enumerate(table.cells):
                if _contains_point(cell.bbox, center_x, center_y):
                    target_index = cell_index
                    break
            if target_index is None:
                best_overlap = 0.0
                for cell_index, cell in enumerate(table.cells):
                    overlap = _intersection_area(detection.bbox, cell.bbox)
                    if overlap > best_overlap:
                        best_overlap = overlap
                        target_index = cell_index
            if target_index is not None:
                table_detections[target_index].append(detection)

        cell_elements: list[ParsedElement] = []
        for cell_index, cell in enumerate(table.cells):
            assigned = table_detections[cell_index]
            confidence: float | None = (
                sum(detection.confidence for detection in assigned) / len(assigned)
                if assigned
                else None
            )
            cell_elements.append(
                ParsedElement(
                    type="table_cell",
                    text=_cell_text(assigned),
                    bbox=BBox(*cell.bbox),
                    source="scanned_table",
                    confidence=confidence,
                    attributes={
                        "row": cell.row,
                        "column": cell.column,
                        "row_span": cell.row_span,
                        "column_span": cell.column_span,
                    },
                )
            )
        row_count = max((cell.row + cell.row_span for cell in table.cells), default=0)
        column_count = max(
            (cell.column + cell.column_span for cell in table.cells), default=0
        )
        elements.append(
            ParsedElement(
                type="table",
                bbox=BBox(*table.bbox),
                source="scanned_table",
                children=cell_elements,
                attributes={
                    "table_index": table_index,
                    "row_count": row_count,
                    "column_count": column_count,
                    "cell_count": len(cell_elements),
                },
            )
        )
    return elements, consumed
