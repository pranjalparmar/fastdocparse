#!/usr/bin/env python3
"""Overview, eval-set, and FUNSD Markdown pages."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .common import GENERATED, count_accuracy, details, pct, table

REPORT_EVAL = "eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json"
REPORT_FUNSD = "funsd-ocr-baseline.json"

STATUS_LABELS = {
    "done": "Done",
    "in_progress": "In progress",
    "next": "Next",
    "known_gap": "Known gap",
    "not_adopted": "Not adopted",
    "opt_in": "Opt-in / hold",
    "blocked": "Blocked",
}

README_PREVIEW_START = (
    "<!-- BEGIN GENERATED BENCHMARK PREVIEW "
    "(benchmarks/dashboard/build.py) -->"
)
README_PREVIEW_END = "<!-- END GENERATED BENCHMARK PREVIEW -->"
README_PREVIEW_LINK_PATH = "docs/benchmarks/README.md"
README_PREVIEW_IMAGE_PATH = "docs/benchmarks/assets/readme-preview.svg"
README_PREVIEW_LINK = (
    "https://github.com/pranjalparmar/fastdocparse/blob/main/"
    "docs/benchmarks/README.md"
)
README_PREVIEW_IMAGE = (
    "https://raw.githubusercontent.com/pranjalparmar/fastdocparse/main/"
    "docs/benchmarks/assets/readme-preview.svg"
)


def render_readme_preview() -> str:
    return "\n".join(
        [
            README_PREVIEW_START,
            "## Benchmarks at a glance",
            "",
            "[![Benchmark dashboard preview: eval-set extraction, FUNSD OCR, "
            f"CORD v2 receipts, and cTDaR table detection]({README_PREVIEW_IMAGE})]"
            f"({README_PREVIEW_LINK})",
            "",
            "Verified in-repo baseline numbers, with scope caveats and "
            "per-document drilldowns. "
            f"**[Open the full benchmark dashboard →]({README_PREVIEW_LINK})**",
            README_PREVIEW_END,
        ]
    )


def apply_readme_preview(readme_text: str) -> str:
    if (
        readme_text.count(README_PREVIEW_START) != 1
        or readme_text.count(README_PREVIEW_END) != 1
    ):
        raise ValueError(
            "README.md must contain exactly one generated benchmark preview block"
        )
    start = readme_text.index(README_PREVIEW_START)
    end = readme_text.index(README_PREVIEW_END) + len(README_PREVIEW_END)
    if end < start:
        raise ValueError("README.md benchmark preview markers are out of order")
    return readme_text[:start] + render_readme_preview() + readme_text[end:]


def render_overview_page(data: dict[str, Any], status: dict[str, Any]) -> str:
    eval_report = data["eval"]
    funsd = data["funsd"]
    cord_test = data["cord_test"]
    cord_validation = data["cord_validation"]
    ctdar = data["ctdar"]

    eval_variants = list(eval_report["variants"].values())
    eval_correct = [
        item["aggregate"]["top_level"]["correct"] for item in eval_variants
    ]
    eval_total = eval_variants[0]["aggregate"]["top_level"]["total"]
    eval_correct_text = (
        f"{eval_correct[0]}/{eval_total}"
        if min(eval_correct) == max(eval_correct)
        else f"{min(eval_correct)}–{max(eval_correct)}/{eval_total}"
    )
    eval_acc = [
        item["aggregate"]["top_level"]["accuracy"] for item in eval_variants
    ]
    eval_acc_text = (
        pct(eval_acc[0])
        if min(eval_acc) == max(eval_acc)
        else f"{pct(min(eval_acc))}–{pct(max(eval_acc))}"
    )
    eval_pdf = [
        item["aggregate"]["by_format"]["pdf"]["top_level"] for item in eval_variants
    ]
    eval_pdf_correct = [item["correct"] for item in eval_pdf]
    eval_pdf_total = eval_pdf[0]["total"]
    eval_pdf_text = (
        f"{eval_pdf_correct[0]}/{eval_pdf_total}"
        if min(eval_pdf_correct) == max(eval_pdf_correct)
        else f"{min(eval_pdf_correct)}–{max(eval_pdf_correct)}/{eval_pdf_total}"
    )
    eval_png = [
        item["aggregate"]["by_format"]["png"]["top_level"] for item in eval_variants
    ]
    eval_png_correct = [item["correct"] for item in eval_png]
    eval_png_total = eval_png[0]["total"]
    eval_png_text = (
        f"{eval_png_correct[0]}/{eval_png_total}"
        if min(eval_png_correct) == max(eval_png_correct)
        else f"{min(eval_png_correct)}–{max(eval_png_correct)}/{eval_png_total}"
    )
    evidence_variants = [
        (name, item["aggregate"]["by_format"]["pdf"]["evidence"])
        for name, item in eval_report["variants"].items()
    ]
    evidence_text = ", ".join(
        f"`{name}` {item['non_null_fields_with_evidence']}/{item['non_null_fields']}"
        for name, item in evidence_variants
    )

    funsd_agg = funsd["aggregate"]
    cord_test_agg = cord_test["aggregate"]
    cord_val_agg = cord_validation["aggregate"]
    ctdar_agg = ctdar["aggregate"]
    ctdar_tables = ctdar_agg["table_detection_iou_0.50"]
    ctdar_cells = ctdar_agg["cell_envelope_iou_0.50"]
    ctdar_relations = ctdar_agg["official_structure_adjacency_relations_by_cell_iou"]["0.8"]

    leaderboard_rows = [
        [
            "**Eval-set extraction A/B**",
            "Schema-field extraction accuracy across three `ExtractionConfig` variants",
            (
                f"{eval_correct_text} fields correct ({eval_acc_text}); "
                f"PDF {eval_pdf_text}; PNG {eval_png_text}; "
                f"PDF evidence {evidence_text}"
            ),
            "12 synthetic docs (8 PDF, 4 PNG); one model, three configs — not a multi-model ranking",
            "[Page](eval-set.md) · [JSON](../../reports/"
            f"{REPORT_EVAL})",
        ],
        [
            "**FUNSD OCR**",
            "OCR text and line localization against word-derived line labels",
            (
                f"Line F1 {funsd_agg['line_iou_0.50']['f1']:.3f} @ IoU >= 0.50; "
                f"F1 {funsd_agg['line_iou_0.75']['f1']:.3f} @ 0.75; "
                f"CER {pct(funsd_agg['cer_iou_0.50']['cer'])}"
            ),
            "50 official test pages; single OCR baseline — not end-to-end extraction",
            "[Page](funsd.md) · [JSON](../../reports/"
            f"{REPORT_FUNSD})",
        ],
        [
            "**CORD v2 receipts**",
            "OCR text and line localization on receipt `valid_line` annotations",
            (
                f"Test line F1 {cord_test_agg['line_iou_0.50']['f1']:.3f}, "
                f"CER {pct(cord_test_agg['cer_iou_0.50']['cer'])}; "
                f"validation F1 {cord_val_agg['line_iou_0.50']['f1']:.3f}, "
                f"CER {pct(cord_val_agg['cer_iou_0.50']['cer'])}"
            ),
            "100 test + 100 validation receipts; single baseline per split; validation grouping sweep not adopted",
            "[Page](cord-v2.md) · [Test JSON](../../reports/cord-v2-test-baseline.json)",
        ],
        [
            "**cTDaR Track B1 tables**",
            "Scanned table-region, cell, and adjacency-relation detection",
            (
                f"{ctdar_tables['matched']}/{ctdar_tables['reference_tables']} tables; "
                f"{ctdar_cells['matched']:,}/{ctdar_cells['reference_cells']:,} cells; "
                f"relation recall {ctdar_relations['recall']:.3f}"
            ),
            "30-page public training/development sample; single offline ruled-grid baseline",
            "[Page](ctdar.md) · [JSON](../../reports/"
            "ctdar-trackb1-baseline.json)",
        ],
    ]

    status_rows = []
    for item in status["items"]:
        links = " · ".join(
            f"[{link['label']}]({link['url']})" for link in item["links"]
        )
        status_rows.append(
            [
                item["area"],
                STATUS_LABELS[item["status"]],
                item["summary"],
                links,
            ]
        )

    lines = [
        GENERATED,
        "# Benchmark dashboard",
        "",
        "Verified, reproducible benchmark results for fastdocparse: what has actually",
        "been measured, where the gaps are, and what is next. Every number is rendered",
        "from committed JSON reports in this repository; changes to a report or the",
        "curated status file are checked by the generator.",
        "",
        "## At a glance",
        "",
        "![Headline benchmark metrics](assets/overview.svg)",
        "",
        "## Leaderboard snapshot",
        "",
        table(
            ["Benchmark", "Task & metric", "Verified result", "Scope", "Evidence"],
            leaderboard_rows,
        ),
        "",
        "Only verified in-repo runs appear here in v1. FUNSD and cTDaR are single",
        "baselines, CORD is a single baseline per split, and the eval-set run compares",
        "three configurations of one model. None of these is an external or",
        "cross-vendor leaderboard yet.",
        "",
        "## How to read this dashboard",
        "",
        "- **Separate tasks stay separate.** OCR/line localization (FUNSD, CORD),",
        "  schema-field extraction (eval set), and scanned table structure (cTDaR)",
        "  use different ground truth and metrics; do not compare their scores as one",
        "  ranking.",
        "- **Lower is better for CER.** CORD's CER can exceed 100% because unmatched",
        "  OCR text is counted as insertions.",
        "- **These are project diagnostics, not official dataset leaderboard scores.**",
        "  Each benchmark page documents its metric definitions, matching rules, and",
        "  data caveats.",
        "- **Known capability gaps are labeled.** cTDaR's offline ruled-line",
        "  backend recovers ruled tables, while unruled and rule-free historical",
        "  tables remain a documented gap.",
        "",
        "## Status and what's next",
        "",
        f"Curated in [`benchmarks/dashboard/status.json`](../../benchmarks/dashboard/status.json); "
        f"as of {status['as_of']}.",
        "",
        table(["Area", "Status", "What it means", "Links"], status_rows),
        "",
        "## Benchmark pages",
        "",
        "- [Eval-set extraction A/B](eval-set.md): three `ExtractionConfig` variants",
        "  on 12 synthetic invoices/forms, with PDF versus PNG breakdown, evidence",
        "  coverage, and per-document drilldown.",
        "- [FUNSD OCR baseline](funsd.md): line localization, CER, and per-page",
        "  results for 50 scanned-form test pages.",
        "- [CORD v2 receipt baseline](cord-v2.md): test and validation line metrics,",
        "  the rejected validation grouping sweep, failure diagnostics, and all",
        "  200 per-receipt results.",
        "- [cTDaR Track B1 table baseline](ctdar.md): the offline ruled-line",
        "  scanned-table baseline, metric definitions, and per-page counts.",
        "- [Submissions and verification](submissions.md): the JSON manifest format",
        "  for future verified model or variant runs.",
        "",
        "## Refresh",
        "",
        "```bash",
        "python benchmarks/dashboard/build.py          # regenerate Markdown + SVG",
        "python benchmarks/dashboard/build.py --check  # fail if checked-in output is stale",
        "```",
        "",
    ]
    return "\n".join(lines)


def _eval_mismatch_names(document: dict[str, Any]) -> list[str]:
    names = []
    for field, record in document["score"]["fields"].items():
        outcome = record["outcome"]
        if outcome in ("match", "correct_null"):
            continue
        if outcome == "mismatch":
            names.append(field)
        else:
            names.append(f"{field} ({outcome})")
    return names


def _eval_pdf_mismatches(
    variants: dict[str, Any], format_name: str = "pdf"
) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for variant_name, variant in variants.items():
        items = []
        for document_id, document in variant["per_document"].items():
            if document["format"] != format_name:
                continue
            for field, record in document["score"]["fields"].items():
                if record["outcome"] not in ("match", "correct_null"):
                    items.append(f"`{document_id}.{field}` ({record['outcome']})")
        found[variant_name] = items
    return found


def render_eval_page(data: dict[str, Any]) -> str:
    report = data["eval"]
    variants = report["variants"]
    variant_names = list(variants)
    first_aggregate = variants[variant_names[0]]["aggregate"]
    overall_total = first_aggregate["top_level"]["total"]

    leaderboard_rows = []
    outcome_rows = []
    flag_rows = []
    for name in variant_names:
        variant = variants[name]
        aggregate = variant["aggregate"]
        top = aggregate["top_level"]
        pdf = aggregate["by_format"]["pdf"]
        png = aggregate["by_format"]["png"]
        cells = aggregate["list_cells"]
        pdf_evidence = pdf["evidence"]
        config = variant["config"]
        leaderboard_rows.append(
            [
                f"`{name}`",
                "on" if config["structured_pdf"] else "off",
                "on" if config["include_evidence"] else "off",
                count_accuracy(top["correct"], top["total"]),
                count_accuracy(pdf["top_level"]["correct"], pdf["top_level"]["total"]),
                count_accuracy(png["top_level"]["correct"], png["top_level"]["total"]),
                count_accuracy(cells["matched_cells"], cells["reference_cells"]),
                count_accuracy(
                    pdf_evidence["non_null_fields_with_evidence"],
                    pdf_evidence["non_null_fields"],
                ),
            ]
        )
        outcome_rows.append(
            [
                f"`{name}`",
                top["match"],
                top["correct_null"],
                top["missing"],
                top["hallucination"],
                top["mismatch"],
            ]
        )
        grounding = aggregate["grounding"]
        flag_rows.append(
            [
                f"`{name}`",
                grounding["grounded"],
                grounding["ungrounded"],
                grounding["missing_required"],
                grounding["invalid_format"],
                grounding["failed_check"],
            ]
        )
    field_rows = []
    for field in first_aggregate["by_field"]:
        row = [f"`{field}`"]
        for name in variant_names:
            record = variants[name]["aggregate"]["by_field"][field]
            correct = record["match"] + record["correct_null"]
            row.append(count_accuracy(correct, record["total"]))
        field_rows.append(row)

    per_document_sections = []
    for name in variant_names:
        rows = []
        for document_id, document in variants[name]["per_document"].items():
            counts = document["score"]["counts"]
            cells = document["score"]["list_cells"]
            correct = counts["match"] + counts["correct_null"]
            mismatch_names = _eval_mismatch_names(document)
            rows.append(
                [
                    f"`{document_id}`",
                    document["format"].upper(),
                    document["category"].replace("_", " "),
                    Path(document["schema"]).name,
                    count_accuracy(correct, counts["total"]),
                    f"{cells['matched_cells']}/{cells['reference_cells']}",
                    f"{counts['non_null_fields_with_evidence']}/{counts['non_null_fields']}",
                    ", ".join(mismatch_names) if mismatch_names else "—",
                    document["error"] or "—",
                ]
            )
        per_document_sections.append(
            details(
                f"Per-document drilldown — {name} ({len(rows)} documents)",
                table(
                    [
                        "Document",
                        "Format",
                        "Category",
                        "Schema",
                        "Correct",
                        "List cells",
                        "Evidence",
                        "Mismatched fields",
                        "Error",
                    ],
                    rows,
                ),
            )
        )

    pdf_mismatches = _eval_pdf_mismatches(variants, "pdf")
    pdf_mismatch_rows = [
        [f"`{name}`", ", ".join(items) if items else "—"]
        for name, items in pdf_mismatches.items()
    ]
    png_signatures: dict[str, list[tuple[str, ...]]] = {}
    for variant in variants.values():
        for document_id, document in variant["per_document"].items():
            if document["format"] != "png":
                continue
            bad = tuple(
                sorted(
                    f"{field}:{record['outcome']}"
                    for field, record in document["score"]["fields"].items()
                    if record["outcome"] not in ("match", "correct_null")
                )
            )
            png_signatures.setdefault(document_id, []).append(bad)
    shared_png_docs = sorted(
        document_id
        for document_id, signatures in png_signatures.items()
        if all(signatures) and len(set(signatures)) == 1
    )
    flag_signature = [
        (
            variants[name]["aggregate"]["grounding"]["grounded"],
            variants[name]["aggregate"]["grounding"]["ungrounded"],
            variants[name]["aggregate"]["grounding"]["missing_required"],
            variants[name]["aggregate"]["grounding"]["invalid_format"],
            variants[name]["aggregate"]["grounding"]["failed_check"],
        )
        for name in variant_names
    ]
    flags_identical = len(set(flag_signature)) == 1
    elapsed_totals = {
        name: sum(
            document["elapsed_seconds"]
            for document in variants[name]["per_document"].values()
        )
        for name in variant_names
    }
    elapsed_text = ", ".join(
        f"`{name}` {elapsed_totals[name]:.1f}s" for name in variant_names
    )

    legacy = variants.get("legacy")
    structured = variants.get("structured")
    evidence_variant = variants.get("structured+evidence")
    structured_gain_text = "not applicable"
    if legacy and structured:
        legacy_acc = legacy["aggregate"]["top_level"]["accuracy"]
        structured_acc = structured["aggregate"]["top_level"]["accuracy"]
        legacy_pdf = legacy["aggregate"]["by_format"]["pdf"]["top_level"]["accuracy"]
        structured_pdf = structured["aggregate"]["by_format"]["pdf"]["top_level"][
            "accuracy"
        ]
        structured_gain_text = (
            f"overall accuracy {pct(legacy_acc)} -> {pct(structured_acc)}; "
            f"digital-PDF accuracy {pct(legacy_pdf)} -> {pct(structured_pdf)}"
        )

    form_variance_text = ""
    form_id = "form_02_clean_image"
    if all(form_id in variants[name]["per_document"] for name in variant_names):
        form_scores = []
        for name in variant_names:
            counts = variants[name]["per_document"][form_id]["score"]["counts"]
            form_scores.append(
                f"`{name}` {counts['match'] + counts['correct_null']}/{counts['total']}"
            )
        form_variance_text = (
            f"On `{form_id}`, the score by variant is {', '.join(form_scores)}. "
            "PNGs take the same OCR path in every variant and carry no structured "
            "evidence, so that difference is model-call variance, not a treatment effect."
        )

    evidence_pdf = (
        evidence_variant["aggregate"]["by_format"]["pdf"]["evidence"]
        if evidence_variant
        else None
    )
    evidence_statement = ""
    if evidence_pdf:
        png_evidence = evidence_variant["aggregate"]["by_format"]["png"]["evidence"]
        evidence_statement = (
            f"`structured+evidence` records positioned evidence for "
            f"{evidence_pdf['non_null_fields_with_evidence']}/"
            f"{evidence_pdf['non_null_fields']} non-null PDF fields "
            f"({pct(evidence_pdf['non_null_evidence_rate'])}). PNGs have "
            f"{png_evidence['non_null_fields_with_evidence']}/"
            f"{png_evidence['non_null_fields']} "
            "fields with evidence because they do not carry a structured parse."
        )

    all_errors = [
        document["error"]
        for variant in variants.values()
        for document in variant["per_document"].values()
        if document["error"]
    ]
    error_sentence = (
        "No document errored."
        if not all_errors
        else "Some documents errored; see the per-document drilldown and raw report."
    )

    lines = [
        GENERATED,
        "# Eval-set extraction A/B",
        "",
        "[← Benchmark dashboard](README.md)",
        "",
        f"Paired extraction run over the {report['documents']}-document synthetic eval",
        f"set using `{report['model']}` through `{report['base_url']}`. All variants use",
        f"the same documents and model; only `ExtractionConfig` changes. {error_sentence}",
        "",
        f"- Raw report: [`{REPORT_EVAL}`](../../reports/{REPORT_EVAL})",
        f"- Narrative and failure notes: [eval-set-extraction-ab report](../../reports/{Path(REPORT_EVAL).stem}.md)",
        "- Harness: [`benchmarks/eval_set/benchmark_extraction.py`](../../benchmarks/eval_set/benchmark_extraction.py)",
        "- Dataset and scoring conventions: [`benchmarks/eval_set/README.md`](../../benchmarks/eval_set/README.md)",
        "",
        "This is one model and one 12-document synthetic set, not a multi-model",
        "leaderboard. `structured_pdf` and `include_evidence` remain opt-in defaults.",
        "",
        "## Leaderboard",
        "",
        table(
            [
                "Variant",
                "`structured_pdf`",
                "`include_evidence`",
                "All fields",
                "Digital PDFs",
                "PNGs (OCR)",
                "Line-item cells",
                "PDF evidence coverage",
            ],
            leaderboard_rows,
        ),
        "",
        f"All-field denominator: {overall_total} schema fields. Accuracy counts `match`",
        "plus `correct_null`; list-cell recall counts matched sub-fields across",
        "`line_items`; evidence coverage counts non-null digital-PDF fields with",
        "positioned evidence.",
        "",
        "### Field outcomes",
        "",
        table(
            ["Variant", "match", "correct null", "missing", "hallucination", "mismatch"],
            outcome_rows,
        ),
        "",
        "### Grounding flags",
        "",
        table(
            [
                "Variant",
                "grounded",
                "ungrounded",
                "missing_required",
                "invalid_format",
                "failed_check",
            ],
            flag_rows,
        ),
        "",
        (
            "Flag counts are identical across variants."
            if flags_identical
            else "Flag counts differ across variants; see table."
        ),
        "",
        "## Charts",
        "",
        "![Eval-set accuracy by format](assets/eval-set-accuracy.svg)",
        "",
        "![Eval-set field outcomes](assets/eval-set-outcomes.svg)",
        "",
        "## Metric definitions",
        "",
        "- `match`: expected value equals extracted value under the shared",
        "  field-level scorer's rules: case-insensitive whitespace-normalized text,",
        "  numeric/currency tolerance, parsed calendar dates, case-insensitive enums,",
        "  and order-insensitive list matching.",
        "- `correct_null`: both expected and extracted are absent, matching ground truth.",
        "- `missing`, `hallucination`, `mismatch`: value absent when present,",
        "  present when absent, or present but different.",
        "- **Line-item cells**: matched sub-fields across `line_items`, divided by",
        "  reference sub-fields.",
        "- **PDF evidence coverage**: non-null digital-PDF fields with positioned",
        "  evidence divided by non-null digital-PDF fields.",
        "- **Flags** (`grounded`, `ungrounded`, `missing_required`, `invalid_format`,",
        "  `failed_check`) come from fastdocparse's ordinary grounding and schema",
        "  validation; they are not additional accuracy scores.",
        "",
        "## Findings and caveats",
        "",
        (
            f"- **`structured_pdf` does not add accuracy on this run.** Compared with "
            f"`legacy`, {structured_gain_text} on this model. The remaining PDF field "
            "mismatch is shown below."
        ),
        (
            f"- **Evidence coverage.** {evidence_statement} Evidence collection does "
            "not change PDF values or flags."
        ),
        (
            "- **PNG field errors are shared OCR issues.** On "
            f"{', '.join(f'`{item}`' for item in shared_png_docs)}, the mismatched "
            "fields are identical across all three variants, reflecting OCR spacing "
            "and recognition failures. All four missed line-item cells are PNG "
            "product-name spacing errors."
        ),
        f"- **Call-to-call variance.** {form_variance_text}",
        (
            "- **Enum casing is flagged, not accepted as a mismatch.** Title-cased "
            "membership types are semantically correct under the harness's "
            "case-insensitive comparison but fail the schema's lowercase enum check "
            "with `invalid_format`."
        ),
        (
            f"- **Timing is not a speed result.** Summed elapsed time across documents "
            f"was {elapsed_text}; gateway stalls in this run mean these totals must not "
            "be read as a performance comparison."
        ),
        "",
        "### Remaining PDF field mismatches",
        "",
        table(["Variant", "PDF fields not matching"], pdf_mismatch_rows),
        "",
        "The multi-column invoice `inv_07_multicolumn_tables` mixes the ship-to name",
        "into `importer_address`; that is the only remaining digital-PDF field",
        "mismatch. In the bundled invoice schema example, `product_description` and",
        "`hs_code` are `null` when the document has no such column, matching ground",
        "truth.",
        "",
        "## Per-field summary",
        "",
        table(
            ["Field", *[f"`{name}`" for name in variant_names]],
            field_rows,
        ),
        "",
        "## Per-document drilldown",
        "",
        "Each table lists field outcomes, list-cell matches, evidence counts, and",
        "mismatched field names for every document. Values are also present in the raw",
        "report JSON.",
        "",
        *per_document_sections,
        "",
    ]
    return "\n".join(lines)


def render_funsd_page(data: dict[str, Any]) -> str:
    report = data["funsd"]
    aggregate = report["aggregate"]
    low = aggregate["line_iou_0.50"]
    high = aggregate["line_iou_0.75"]
    cer = aggregate["cer_iou_0.50"]
    counts = aggregate["line_counts"]

    leaderboard_row = [
        "**Verified OCR baseline** (single)",
        "`parse_pdf_document` + positioned RapidOCR; no external layout model",
        report["documents"],
        f"{low['precision']:.3f}",
        f"{low['recall']:.3f}",
        f"{low['f1']:.3f}",
        f"{high['precision']:.3f}",
        f"{high['recall']:.3f}",
        f"{high['f1']:.3f}",
        pct(cer["cer"]),
    ]
    doc_rows = []
    for document_id, item in report["per_document"].items():
        doc_rows.append(
            [
                f"`{document_id}`",
                f"{item['line_counts']['reference']}/{item['line_counts']['prediction']}",
                f"{item['line_iou_0.50']['precision']:.3f}",
                f"{item['line_iou_0.50']['recall']:.3f}",
                f"{item['line_iou_0.50']['f1']:.3f}",
                f"{item['line_iou_0.75']['f1']:.3f}",
                pct(item["cer_iou_0.50"]["cer"]),
            ]
        )
    not_measured = report["definitions"].get("not_measured", [])
    not_measured_text = "; ".join(not_measured) if not_measured else "—"

    lines = [
        GENERATED,
        "# FUNSD OCR baseline",
        "",
        "[← Benchmark dashboard](README.md)",
        "",
        "OCR text and line localization baseline on the official FUNSD test split.",
        "This measures the scanned-document OCR path, **not** end-to-end field",
        "extraction, generic layout reconstruction, or semantic form understanding.",
        "",
        f"- Raw report: [`{REPORT_FUNSD}`](../../reports/{REPORT_FUNSD})",
        "- Harness: [`benchmarks/funsd/benchmark_ocr.py`](../../benchmarks/funsd/benchmark_ocr.py)",
        "- Dataset and scoring notes: [`benchmarks/funsd/README.md`](../../benchmarks/funsd/README.md)",
        "",
        "## Leaderboard",
        "",
        table(
            [
                "Run",
                "System",
                "Docs",
                "P @ 0.50",
                "R @ 0.50",
                "F1 @ 0.50",
                "P @ 0.75",
                "R @ 0.75",
                "F1 @ 0.75",
                "CER @ 0.50",
            ],
            [leaderboard_row],
        ),
        "",
        "FUNSD is a **single-baseline benchmark** in this dashboard; no external model",
        "has been verified on these metrics. Counts: "
        f"{low['true_positive']} true positives, {low['false_positive']} false positives, "
        f"{low['false_negative']} false negatives at IoU >= 0.50; "
        f"{counts['reference']} reference lines vs {counts['prediction']} predicted lines. "
        f"Document-macro F1 is {aggregate['document_macro_f1_iou_0.50']:.3f} and "
        f"document-macro CER is {pct(aggregate['document_macro_cer_iou_0.50'])}; the "
        f"table reports corpus-micro metrics ({cer['character_errors']:,} character "
        f"errors over {cer['reference_characters']:,} reference characters for CER).",
        "",
        "## Charts",
        "",
        "![FUNSD line localization metrics](assets/funsd-metrics.svg)",
        "",
        "![FUNSD per-document line F1 distribution](assets/funsd-doc-f1.svg)",
        "",
        "## Metric definitions",
        "",
        "- **Ground-truth lines**: FUNSD word boxes clustered by vertical overlap into",
        "  approximate line labels. This is a benchmark convention, not an official",
        "  FUNSD line annotation.",
        "- **Line matching**: maximum-cardinality, one-to-one bounding-box IoU matching",
        "  at thresholds 0.50 and 0.75.",
        "- **CER**: whitespace-normalized character error rate over spatially matched",
        "  lines; unmatched reference and predicted line text is counted as deletion",
        "  and insertion.",
        "- **Not measured**: " + not_measured_text + ".",
        "",
        "## Caveats",
        "",
        "- Single OCR baseline on 50 test pages; no head-to-head model comparison.",
        "- FUNSD's license is for non-commercial research and educational use; review",
        "  its current terms before reuse. Dataset images are not committed to this",
        "  repository.",
        "- Read the score as a baseline and error diagnostic, not as an official FUNSD",
        "  leaderboard result.",
        "",
        "## Per-document drilldown",
        "",
        details(
            f"Per-page results — all {len(doc_rows)} FUNSD test pages",
            table(
                [
                    "Page ID",
                    "Ref/pred lines",
                    "Precision @ 0.50",
                    "Recall @ 0.50",
                    "F1 @ 0.50",
                    "F1 @ 0.75",
                    "CER @ 0.50",
                ],
                doc_rows,
            ),
        ),
        "",
    ]
    return "\n".join(lines)
