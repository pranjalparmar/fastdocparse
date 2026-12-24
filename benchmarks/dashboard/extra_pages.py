#!/usr/bin/env python3
"""CORD v2, cTDaR, and submissions Markdown pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import GENERATED, details, pct, table

REPORT_CORD_TEST = "cord-v2-test-baseline.json"
REPORT_CORD_VALIDATION = "cord-v2-validation-baseline.json"
REPORT_CORD_SWEEP = "cord-v2-validation-grouping-sweep.json"
REPORT_CORD_DIAG = "cord-v2-failure-diagnostics.json"
REPORT_CTDAR = "ctdar-trackb1-baseline.json"

CORD_CATEGORY_INFO = [
    (
        "under-detection_or_excessive_line_merging",
        "Fewer predicted blocks than reference lines.",
    ),
    (
        "possible_line_merging_or_over-grouping",
        "One unmatched OCR block geometrically covers multiple reference lines.",
    ),
    (
        "over-detection_or_excessive_line-splitting",
        "More predicted blocks than reference lines.",
    ),
    (
        "possible_line_splitting_or_fragmentation",
        "One reference line is geometrically covered by multiple OCR boxes.",
    ),
    (
        "loose_box_localization",
        "A matched line's IoU is in the 0.50-0.75 band.",
    ),
    (
        "recognition_errors_on_spatially_matched_lines",
        "A spatially matched line has normalized text error above 25%.",
    ),
]

CORD_MANUAL_AUDIT = [
    (
        "Clear recognition/visibility failure",
        "`0039`",
        "Very faint, dense receipt; only a small fragment was recovered.",
    ),
    (
        "Annotation-granularity or row/box disagreement",
        "`0054`, `0076`, `0038`, `0093`, `0043`",
        "OCR reads a visual row while CORD labels split description and amount segments.",
    ),
    (
        "Mostly successful with small missed tokens",
        "`0077`, `0062`, `0015`",
        "Main descriptions and totals align; small quantity marks are missed.",
    ),
    (
        "Mixed recognition and segmentation issues",
        "`0098`, `0068`, `0064`",
        "Occlusion, blur, digit errors, or mixed columns alongside box mismatches.",
    ),
]


def _cord_leaderboard_row(
    split: str, report: dict[str, Any], status: str
) -> list[Any]:
    aggregate = report["aggregate"]
    low = aggregate["line_iou_0.50"]
    high = aggregate["line_iou_0.75"]
    return [
        split,
        status,
        report["documents"],
        f"{low['precision']:.3f}",
        f"{low['recall']:.3f}",
        f"{low['f1']:.3f}",
        f"{high['f1']:.3f}",
        pct(aggregate["cer_iou_0.50"]["cer"]),
        f"{aggregate['line_counts']['reference']}/{aggregate['line_counts']['prediction']}",
        f"{report['grouping_aggregate']['line_group_recall_at_iou_0.50']:.3f}",
    ]


def _cord_document_rows(
    report: dict[str, Any]
) -> list[list[Any]]:
    rows = []
    grouping = report["grouping_per_document"]
    for document_id, item in report["per_document"].items():
        group = grouping.get(document_id, {})
        rows.append(
            [
                f"`{document_id}`",
                f"{item['line_counts']['reference']}/{item['line_counts']['prediction']}",
                f"{item['line_iou_0.50']['precision']:.3f}",
                f"{item['line_iou_0.50']['recall']:.3f}",
                f"{item['line_iou_0.50']['f1']:.3f}",
                f"{item['line_iou_0.75']['f1']:.3f}",
                pct(item["cer_iou_0.50"]["cer"]),
                (
                    f"{group['line_group_recall_at_iou_0.50']:.3f}"
                    if "line_group_recall_at_iou_0.50" in group
                    else "—"
                ),
            ]
        )
    return rows


def render_cord_page(data: dict[str, Any]) -> str:
    test = data["cord_test"]
    validation = data["cord_validation"]
    sweep = data["cord_sweep"]
    diagnostics = data["cord_diag"]

    leaderboard_rows = [
        _cord_leaderboard_row("Test", test, "**Verified baseline** (primary)"),
        _cord_leaderboard_row(
            "Validation", validation, "**Verified baseline** (development)"
        ),
    ]
    baseline_low = validation["aggregate"]["line_iou_0.50"]
    baseline_cer = validation["aggregate"]["cer_iou_0.50"]["cer"]
    baseline_counts = validation["aggregate"]["line_counts"]
    best = sweep["best_setting"]
    best_low = best["line_iou_0.50"]
    sweep_rows = [
        [
            "Validation baseline",
            "Current parser",
            baseline_counts["prediction"],
            f"{baseline_low['f1']:.3f}",
            f"{baseline_low['precision']:.3f}",
            f"{baseline_low['recall']:.3f}",
            f"{validation['aggregate']['line_iou_0.75']['f1']:.3f}",
            pct(baseline_cer),
        ],
        [
            (
                f"Selected sweep setting (vertical overlap >= "
                f"{best['min_vertical_overlap']}, horizontal gap <= "
                f"{best['max_horizontal_gap_in_heights']} heights)"
            ),
            "Best of 16 — **not adopted**",
            best["line_counts"]["prediction"],
            f"{best_low['f1']:.3f}",
            f"{best_low['precision']:.3f}",
            f"{best_low['recall']:.3f}",
            f"{best['line_iou_0.75']['f1']:.3f}",
            pct(best["cer_iou_0.50"]["cer"]),
        ],
    ]

    doc_test_rows = _cord_document_rows(test)
    doc_val_rows = _cord_document_rows(validation)

    category_counts = diagnostics["category_document_counts"]
    sample_docs = diagnostics["sample_selection"]["unique_documents"]
    category_rows = []
    for key, meaning in CORD_CATEGORY_INFO:
        category_rows.append(
            [
                f"`{key}`",
                f"{category_counts.get(key, 0)}/{sample_docs}",
                meaning,
            ]
        )
    manual_rows = [
        [label, receipts, finding]
        for label, receipts, finding in CORD_MANUAL_AUDIT
    ]

    lines = [
        GENERATED,
        "# CORD v2 receipt OCR baseline",
        "",
        "[← Benchmark dashboard](README.md)",
        "",
        "OCR text and line-localization baselines on the 100-receipt CORD v2 `test`",
        "split and 100-receipt `validation` split. CORD's `valid_line` annotations are",
        "used as line references; this is a project diagnostic, **not** an official CORD",
        "leaderboard score and **not** key-value receipt extraction.",
        "",
        f"- Test report: [`{REPORT_CORD_TEST}`](../../reports/{REPORT_CORD_TEST})",
        f"- Validation report: [`{REPORT_CORD_VALIDATION}`](../../reports/{REPORT_CORD_VALIDATION})",
        f"- Validation grouping sweep: [`{REPORT_CORD_SWEEP}`](../../reports/{REPORT_CORD_SWEEP})",
        "- Harness: [`benchmarks/cord/benchmark_receipts.py`](../../benchmarks/cord/benchmark_receipts.py)",
        "- Dataset and scoring notes: [`benchmarks/cord/README.md`](../../benchmarks/cord/README.md)",
        "",
        "## Leaderboard",
        "",
        table(
            [
                "Split",
                "Status",
                "Docs",
                "P @ 0.50",
                "R @ 0.50",
                "F1 @ 0.50",
                "F1 @ 0.75",
                "CER @ 0.50",
                "Ref/pred lines",
                "Grouping recall",
            ],
            leaderboard_rows,
        ),
        "",
        "Test and validation are separate splits with a **single baseline each**; they",
        "are not two systems being ranked against each other. The validation sweep",
        "below is exploratory and is not adopted as parser behavior.",
        "",
        "## Charts",
        "",
        "![CORD v2 line metrics for test and validation](assets/cord-v2-baselines.svg)",
        "",
        "![CORD v2 matched-line character error rate](assets/cord-v2-cer.svg)",
        "",
        "![CORD v2 validation grouping sweep](assets/cord-v2-sweep.svg)",
        "",
        "## Metric definitions and caveats",
        "",
        "- **Reference lines**: CORD `valid_line` entries. Word quadrilaterals are",
        "  enveloped into axis-aligned boxes. OCR detections without a matched",
        "  `valid_line` count as insertions, including detections on content outside",
        "  `valid_line`.",
        "- **Line match**: maximum-cardinality, one-to-one bounding-box IoU matching at",
        "  thresholds 0.50 and 0.75.",
        "- **CER**: whitespace-normalized character error rate after IoU >= 0.50",
        "  spatial matching; unmatched reference and predicted line text counts as",
        "  deletions and insertions. CER can exceed 100% because of those insertions.",
        "- **Grouping recall**: reference annotation lines recovered as OCR text blocks",
        "  at IoU >= 0.50. Semantic `group_id` and menu `row_id` assignment is not",
        "  predicted and is not scored.",
        "- **Not measured**: receipt key-value extraction (`gt_parse`), semantic",
        "  `group_id` prediction, and menu `row_id` prediction.",
        "- **Annotation granularity**: a manual audit found that several misses are",
        "  OCR rows spanning multiple `valid_line` segments (for example description",
        "  plus price), so this score conflates OCR with agreement to `valid_line` box",
        "  segmentation. It is not a clean measure of semantic line grouping.",
        "- CORD v2 is CC BY 4.0; attribute NAVER CLOVA and follow the dataset card.",
        "  Receipt images and extracted data remain outside the repository.",
        "",
        "## Validation-only grouping sweep — not adopted",
        "",
        table(
            [
                "Setting",
                "Status",
                "Pred lines",
                "F1 @ 0.50",
                "P @ 0.50",
                "R @ 0.50",
                "F1 @ 0.75",
                "CER @ 0.50",
            ],
            sweep_rows,
        ),
        "",
        f"The sweep tested {len(sweep['all_settings'])} post-hoc grouping settings on",
        "validation raw OCR detections while leaving the production parser unchanged.",
        f"Even its selected best setting lowered line F1 from {baseline_low['f1']:.3f} "
        f"to {best_low['f1']:.3f}, lowered precision from {baseline_low['precision']:.3f} "
        f"to {best_low['precision']:.3f}, and raised CER from {pct(baseline_cer)} to "
        f"{pct(best['cer_iou_0.50']['cer'])}, while predicted lines rose from "
        f"{baseline_counts['prediction']} to {best['line_counts']['prediction']}. It is",
        "**not adopted**; keep CORD test reserved for a final evaluation after metrics",
        "and changes are frozen.",
        "",
        "## Failure diagnosis",
        "",
        f"A stratified diagnostic sample of {sample_docs} test receipts was selected",
        "from the saved report (highest CER, lowest line F1, and highest line F1).",
        "These categories are geometric heuristics for manual triage, not ground-truth",
        "failure labels, and they overlap:",
        "",
        table(["Diagnostic category", "Receipts", "Heuristic meaning"], category_rows),
        "",
        "The visual manual audit of the same sample found:",
        "",
        table(["Finding", "Receipts", "What was visible"], manual_rows),
        "",
        "The audit supports reading CORD misses as a mix of genuine OCR difficulty",
        "(for example faint receipt `0039`) and annotation-granularity mismatch, rather",
        "than assuming every miss is a parser grouping bug. See the full",
        "[manual failure audit](../../reports/cord-v2-manual-failure-audit.md) and",
        f"[`{REPORT_CORD_DIAG}`](../../reports/{REPORT_CORD_DIAG}).",
        "",
        "## Per-document drilldown",
        "",
        details(
            f"Test split — all {len(doc_test_rows)} receipts",
            table(
                [
                    "Receipt",
                    "Ref/pred lines",
                    "Precision @ 0.50",
                    "Recall @ 0.50",
                    "F1 @ 0.50",
                    "F1 @ 0.75",
                    "CER @ 0.50",
                    "Grouping recall",
                ],
                doc_test_rows,
            ),
        ),
        "",
        details(
            f"Validation split — all {len(doc_val_rows)} receipts",
            table(
                [
                    "Receipt",
                    "Ref/pred lines",
                    "Precision @ 0.50",
                    "Recall @ 0.50",
                    "F1 @ 0.50",
                    "F1 @ 0.75",
                    "CER @ 0.50",
                    "Grouping recall",
                ],
                doc_val_rows,
            ),
        ),
        "",
    ]
    return "\n".join(lines)


def _relation_recall(record: dict[str, Any]) -> float:
    reference = record.get("reference_relations", 0)
    if not reference:
        return 0.0
    return record.get("correct_relations", 0) / reference


def render_ctdar_page(data: dict[str, Any]) -> str:
    report = data["ctdar"]
    aggregate = report["aggregate"]
    tables = aggregate["table_detection_iou_0.50"]
    cells = aggregate["cell_envelope_iou_0.50"]
    relations = aggregate["official_structure_adjacency_relations_by_cell_iou"]["0.8"]
    relation_precision = (
        "undefined (0 emitted)"
        if relations["prediction_relations"] == 0
        else pct(relations["precision"])
    )

    threshold_rows = []
    for threshold in ("0.6", "0.7", "0.8", "0.9"):
        record = aggregate["official_detection_by_polygon_iou"][threshold]
        threshold_rows.append(
            [
                threshold,
                f"{record['matched']}/{record['reference']}",
                record["prediction"],
                f"{record['recall']:.3f}",
                pct(record["precision"]) if record["prediction"] else "undefined*",
            ]
        )
    relation_rows = []
    for threshold in ("0.6", "0.7", "0.8", "0.9"):
        record = aggregate["official_structure_adjacency_relations_by_cell_iou"][
            threshold
        ]
        precision = (
            "undefined*"
            if record["prediction_relations"] == 0
            else f"{record['precision']:.3f}"
        )
        relation_rows.append(
            [
                threshold,
                record["matched_tables"],
                record["reference_relations"],
                record["prediction_relations"],
                record["correct_relations"],
                f"{record['recall']:.3f}",
                precision,
            ]
        )

    doc_rows = []
    for item in report["per_document"]:
        relation = item["official_structure_relation_counts_by_cell_iou"]["0.8"]
        doc_rows.append(
            [
                f"`{item['document']}`",
                f"{item['reference_tables']}/{item['predicted_tables']}",
                f"{item['table_detection_iou_0.50']['recall']:.3f}",
                f"{item['reference_cells']}/{item['predicted_cells']}",
                f"{item['cell_envelope_iou_0.50']['recall']:.3f}",
                f"{relation['reference_relations']}/{relation['prediction_relations']}",
                f"{_relation_recall(relation):.3f}",
            ]
        )

    limitations = report["definitions"].get("limitations", [])
    limitations_text = "\n".join(f"- {item.rstrip('.')}." for item in limitations)

    lines = [
        GENERATED,
        "# cTDaR Track B1 scanned-table baseline",
        "",
        "[← Benchmark dashboard](README.md)",
        "",
        "Evaluates whether the parser emits table regions, cells, and Track B1",
        "adjacency relations for image-only scanned tables. The offline backend",
        "detects ruled grids with OpenCV morphology and maps RapidOCR boxes into",
        "cells with row/column spans. This is a ruled-line baseline, not a",
        "comparison with cTDaR leaderboard systems.",
        "",
        f"- Raw report: [`{REPORT_CTDAR}`](../../reports/{REPORT_CTDAR})",
        "- Harness: [`benchmarks/ctdar/benchmark_tables.py`](../../benchmarks/ctdar/benchmark_tables.py)",
        "- Dataset and scoring notes: [`benchmarks/ctdar/README.md`](../../benchmarks/ctdar/README.md)",
        "",
        "## Leaderboard",
        "",
        table(
            [
                "Run",
                "Status",
                "Docs",
                "Tables (matched/ref)",
                "Table recall @ 0.50",
                "Table F1 @ 0.50",
                "Cells (matched/ref)",
                "Cell recall @ 0.50",
                "Relation recall @ 0.8",
            ],
            [
                [
                    "**Verified baseline** (single)",
                    "Offline ruled-grid detector",
                    report["documents"],
                    f"{tables['matched']}/{tables['reference_tables']}",
                    f"{tables['recall']:.3f}",
                    f"{tables['f1']:.3f}",
                    f"{cells['matched']:,}/{cells['reference_cells']:,}",
                    f"{cells['recall']:.3f}",
                    f"{relations['recall']:.3f}",
                ]
            ],
        ),
        "",
        "This is a **single offline ruled-grid baseline** on a seeded 30-page sample",
        "of public training/development data, not a held-out test split. Precision is",
        "undefined when nothing is emitted; the raw JSON stores zero so metrics serialize",
        "cleanly.",
        "",
        "### cTDaR polygon table detection by threshold",
        "",
        table(
            ["Polygon IoU", "Matched/ref", "Predicted", "Recall", "Precision"],
            threshold_rows,
        ),
        "",
        "### Track B1 adjacency relations by cell IoU threshold",
        "",
        table(
            [
                "Cell IoU",
                "Matched tables",
                "Ref relations",
                "Emitted relations",
                "Correct relations",
                "Recall",
                "Precision",
            ],
            relation_rows,
        ),
        "",
        "*`undefined*` means there were no emitted predictions to divide by; the report",
        "serializes precision as `0.0` in that case.",
        "",
        "## Chart",
        "",
        "![cTDaR reference vs emitted counts](assets/ctdar-counts.svg)",
        "",
        "## Metric definitions",
        "",
        "- **Table detection (diagnostic)**: one-to-one axis-aligned envelope IoU >= 0.50.",
        "- **Cell structure (diagnostic)**: one-to-one axis-aligned cell-envelope IoU >= 0.50.",
        "- **Official table polygon thresholds**: precision/recall/F1 at polygon IoU",
        "  0.6, 0.7, 0.8, and 0.9.",
        "- **Official Track B1 structure**: table matching at polygon IoU >= 0.8; cells",
        "  matched at each reported IoU; directed horizontal/vertical adjacency-relation",
        "  precision and recall follow the public evaluator logic.",
        "- **Grid spans**: exact start/end row and column span agreement among matched",
        "  cells, using parser `row`/`column`/span attributes normalized to the",
        "  cTDaR grid contract.",
        "- Relation precision is reported as " + relation_precision + " at the 0.8 threshold.",
        "",
        "## Caveats",
        "",
        limitations_text,
        "- The sample uses seed 2019; images are not committed to this repository.",
        "- The dataset repository does not clearly state a license in its README; check",
        "  with organizers before redistribution or non-research use.",
        "- The scanned-table backend is a classical ruled-line detector, not a learned",
        "  model; it targets full-page scans and leaves digital-PDF table extraction",
        "  unchanged.",
        "",
        "## Per-document drilldown",
        "",
        details(
            f"Per-page results — all {len(doc_rows)} cTDaR Track B1 pages",
            table(
                [
                    "Document",
                    "Ref/emitted tables",
                    "Table recall @ 0.50",
                    "Ref/emitted cells",
                    "Cell recall @ 0.50",
                    "Ref/emitted relations @ 0.8",
                    "Relation recall @ 0.8",
                ],
                doc_rows,
            ),
        ),
        "",
    ]
    return "\n".join(lines)


def render_submissions_page(root: Path) -> str:
    schema_path = root / "benchmarks" / "dashboard" / "submission.schema.json"
    example_path = root / "benchmarks" / "dashboard" / "submission.example.json"
    assert schema_path.is_file() and example_path.is_file()
    field_rows = [
        ["`schema_version`", "`string`", "Must be `\"1.0\"`."],
        [
            "`benchmark`",
            "`string`",
            "One of `eval_set_extraction_ab`, `funsd_ocr`, `cord_v2`, `ctdar_trackb1`.",
        ],
        [
            "`run_id`",
            "`string`",
            "Lowercase slug (`^[a-z0-9][a-z0-9._-]*$`) unique within the benchmark.",
        ],
        [
            "`submitter`",
            "`object`",
            "Required `name`, `contact`; optional `organization`.",
        ],
        ["`submitted_at`", "`string`", "Date in `YYYY-MM-DD` form."],
        [
            "`model`",
            "`object`",
            "Required `name`, `provider`; optional free-form `settings`.",
        ],
        [
            "`scope`",
            "`object`",
            "Required `dataset`, `split`, `documents` (>= 1); optional `variants` list.",
        ],
        [
            "`reproduction`",
            "`object`",
            "Required `command`, `code_revision`; optional free-form `environment`.",
        ],
        [
            "`artifact`",
            "`object`",
            "Required `path`, `format` (`fastdocparse-report-json`), and lowercase 64-hex `sha256` of report bytes with CRLF/CR line endings normalized to LF.",
        ],
        [
            "`verification`",
            "`object`",
            "Required `status`; optional `reviewer`, `reviewed_at`, `notes`. Submitters start at `pending`.",
        ],
        ["`notes`", "`string`", "Optional free-form context."],
    ]
    lines = [
        GENERATED,
        "# Benchmark submissions and verification",
        "",
        "[← Benchmark dashboard](README.md)",
        "",
        "Dashboard v1 ranks only **verified in-repo runs** rendered directly from",
        "committed report JSON. No external submission has been verified or added to a",
        "leaderboard yet. To make future external model or variant runs consistent, a",
        "JSON manifest format is defined now.",
        "",
        "- Schema: [`benchmarks/dashboard/submission.schema.json`](../../benchmarks/dashboard/submission.schema.json)",
        "- Example manifest: [`benchmarks/dashboard/submission.example.json`](../../benchmarks/dashboard/submission.example.json)",
        "- Validator: `python benchmarks/dashboard/build.py --validate-submission PATH`",
        "",
        "## Manifest fields",
        "",
        table(["Field", "Type", "Rules and meaning"], field_rows),
        "",
        "## Benchmark IDs and artifacts",
        "",
        table(
            ["`benchmark` value", "Harness / artifact"],
            [
                [
                    "`eval_set_extraction_ab`",
                    "`benchmarks/eval_set/benchmark_extraction.py` raw extraction report; state the variants in `scope.variants`.",
                ],
                [
                    "`funsd_ocr`",
                    "`benchmarks/funsd/benchmark_ocr.py` raw OCR line report.",
                ],
                [
                    "`cord_v2`",
                    "`benchmarks/cord/benchmark_receipts.py` raw receipt report; state `test` or `validation` in `scope.split`.",
                ],
                [
                    "`ctdar_trackb1`",
                    "`benchmarks/ctdar/benchmark_tables.py` raw table report.",
                ],
            ],
        ),
        "",
        "The artifact must be a raw JSON report from the matching harness, not a",
        "hand-written summary. State the exact dataset/split, document count, model or",
        "configuration, and reproduction command. Never include API keys or credentials.",
        "",
        "## Verification states",
        "",
        table(
            ["Status", "Meaning", "Appears on leaderboard?"],
            [
                [
                    "`pending`",
                    "Submitted manifest or artifact awaiting review.",
                    "No",
                ],
                [
                    "`verified_in_repo`",
                    "Artifact is committed in this repository and rendered by the generator.",
                    "Yes (v1)",
                ],
                [
                    "`verified_external`",
                    "Maintainers checked the artifact hash and reproduction details.",
                    "Future external leaderboard",
                ],
                [
                    "`rejected`",
                    "Manifest or artifact failed validation, reproducibility, or scope checks.",
                    "No",
                ],
            ],
        ),
        "",
        "External submissions set `verification.status` to `pending`. Maintainers review",
        "the artifact and reproduction, then update the status; being in the repository",
        "is what v1 displays. The example manifest documents the already verified",
        "in-repo eval-set run and is checked against the schema and artifact hash by the",
        "generator.",
        "",
        "### Submission checklist",
        "",
        "1. Run the matching benchmark harness and save the raw JSON report.",
        "2. Compute its portable hash with",
        "   `python benchmarks/dashboard/build.py --hash-artifact path/to/report.json`.",
        "   Line endings are normalized to LF so the hash matches on Linux, macOS,",
        "   and Windows.",
        "3. Copy the structure of the example manifest, set `verification.status` to",
        "   `pending`, and fill in `scope`, `reproduction`, and `artifact`.",
        "4. Validate locally:",
        "",
        "```bash",
        "python benchmarks/dashboard/build.py \\",
        "  --validate-submission path/to/manifest.json",
        "```",
        "",
        "5. Open a PR or issue with the manifest and artifact. Do not set",
        "   `verified_external` yourself.",
        "",
        "## Example pending manifest",
        "",
        "A complete, schema-valid pending manifest with placeholder values to replace:",
        "",
        "```json",
        "{",
        '  "schema_version": "1.0",',
        '  "benchmark": "eval_set_extraction_ab",',
        '  "run_id": "my-model-eval-set-ab",',
        '  "submitter": {',
        '    "name": "Your name",',
        '    "contact": "https://github.com/your-handle"',
        "  },",
        '  "submitted_at": "2026-12-23",',
        '  "model": {',
        '    "name": "provider/model-id",',
        '    "provider": "Model provider"',
        "  },",
        '  "scope": {',
        '    "dataset": "benchmarks/eval_set",',
        '    "split": "synthetic 12-document eval set",',
        '    "documents": 12,',
        '    "variants": ["legacy", "structured", "structured+evidence"]',
        "  },",
        '  "reproduction": {',
        '    "command": "python benchmarks/eval_set/benchmark_extraction.py ...",',
        '    "code_revision": "70f315c"',
        "  },",
        '  "artifact": {',
        '    "path": "reports/your-report.json",',
        '    "format": "fastdocparse-report-json",',
        '    "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"',
        "  },",
        '  "verification": {',
        '    "status": "pending"',
        "  }",
        "}",
        "```",
        "",
        "See the full verified in-repo example in",
        "[`submission.example.json`](../../benchmarks/dashboard/submission.example.json).",
        "",
    ]
    return "\n".join(lines)
