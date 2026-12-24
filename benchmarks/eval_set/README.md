# Synthetic evaluation set

A small, reproducible set of 12 documents with ground-truth JSON, for the accuracy benchmark in [#19](https://github.com/pranjalparmar/fastdocparse/issues/19) (this folder is part 1, [#99](https://github.com/pranjalparmar/fastdocparse/issues/99)). It ships with a paired extraction harness and a reproducible A/B report; see [Scoring and A/B comparison](#scoring-and-ab-comparison).

## Contents

```
eval_set/
  generate.py                 # renders every document and writes its ground truth
  benchmark_extraction.py     # paired extraction A/B harness and scoring
  manifest.json               # one entry per document: files, schema, category, what it stresses
  schemas/membership_form.json
  documents/                  # 8 PDF (digital text layer) + 4 PNG (OCR path)
  ground_truth/               # one JSON per document, keyed by the schema's field names
```

| id | format | schema | category | stresses |
|---|---|---|---|---|
| `inv_01_clean` | PDF | invoice | sweet spot | Baseline clean invoice, US date format |
| `inv_02_hs_codes` | PDF | invoice | sweet spot | HS codes, per-item descriptions, `DD.MM.YYYY` date |
| `inv_03_clean_image` | PNG | invoice | sweet spot | Same difficulty as `inv_01`, but through OCR |
| `inv_04_label_variants` | PDF | invoice | sweet spot | Non-default labels (Bill No, Consignee, Amount Payable), `DD-Mon-YYYY` |
| `inv_05_long_table` | PDF | invoice | sweet spot | 12 line items: dropped or merged rows |
| `inv_06_degraded_scan` | PNG | invoice | weak spot | Skew, speckle noise and blur; JPY with no decimals |
| `inv_07_multicolumn_tables` | PDF | invoice | weak spot | Two-column header, separate ship-to, three tables; total surrounded by subtotal, freight, VAT and instalments |
| `inv_08_missing_field` | PDF | invoice | sweet spot | Buyer address absent: correct answer is `null` |
| `form_01_clean` | PDF | membership form | sweet spot | Label: value rows and a checkbox group |
| `form_02_clean_image` | PNG | membership form | sweet spot | Clean form through OCR; a blank field (`null`) |
| `form_03_handwritten` | PNG | membership form | weak spot | Simulated handwriting; membership type only shown by a hand-drawn X |
| `form_04_multicolumn` | PDF | membership form | weak spot | Two-column reading order; sidebar with a second phone, email and address as distractors |

Invoices use the bundled [`src/fastdocparse/schemas/invoice.json`](../../src/fastdocparse/schemas/invoice.json). Forms use [`schemas/membership_form.json`](schemas/membership_form.json), added here because no bundled schema covers forms.

## Scoring and A/B comparison

`benchmark_extraction.py` runs the same documents and model under three extraction configs:

| variant | `structured_pdf` | `include_evidence` |
|---|---|---|
| `legacy` | off | off |
| `structured` | on | off |
| `structured+evidence` | on | on |

All variants use the same `DocumentParser` and `LLMClient`; only the config changes. PNG documents take the same OCR path in every variant, so the aggregate report also includes a `by_format` breakdown to isolate the PDF comparison.

```bash
export LLM_API_KEY=...
python benchmarks/eval_set/benchmark_extraction.py \
  --model gwdg.qwen3.5-397b-a17b-no-think \
  --base-url https://ai-gateway.uni-paderborn.de/v1 \
  --api-key "$LLM_API_KEY" \
  --request-timeout 120 \
  --output reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json
```

Local Ollama accepts the client's built-in placeholder key, so `--api-key` can
be omitted there; remote endpoints need `--api-key` (the example above passes a
key from `LLM_API_KEY`). Use `--variants legacy,structured` to skip evidence
collection or `--ids inv_01_clean,form_01_clean` for a smoke run.
`--request-timeout` defaults to 60 seconds (the library default) and can be
raised for slow local models or gateway latency; the committed UPB report uses
120 seconds. Any OpenAI-compatible endpoint works by changing `--base-url` and
`--model` (and the key if needed).

Per-document outcomes per schema field:

- `match`: expected value equals extracted value under the shared field-level scorer's rules ([`benchmarks/extraction/score.py`](../extraction/score.py)): case-insensitive whitespace-normalized text, numerically tolerant numbers/currency, parsed calendar dates, case-insensitive enums, and order-insensitive list rows.
- `correct_null`: both expected and extracted are absent, where ground truth says the field is absent from the document.
- `missing`: ground truth has a value but extraction returned null/blank.
- `hallucination`: ground truth is null but extraction returned a value.
- `mismatch`: both present but different.

The aggregate report also records list-cell recall (expected `line_items` sub-fields matched), grounded/ungrounded flags, evidence coverage, and elapsed wall-clock time per document. Evidence coverage is expected to be zero for the legacy variant and for PNG documents, which do not carry a structured parse. The eval-set report projects the shared scorer onto the schema-field count shape; the scorer itself also reports unexpected prediction fields as `extra` and exposes grounding shares over non-null fields.

### Committed result

The paired run through the University of Paderborn AI Gateway with
`gwdg.qwen3.5-397b-a17b-no-think` (120s request timeout) is in
[reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json](../../reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json),
with findings in [reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.md](../../reports/eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.md).
No document errored.

| variant | all 12 docs | 8 digital PDFs | 4 PNGs | line-item cells | PDF evidence coverage |
|---|---|---|---|---|---|
| `legacy` | 98/112 (87.5%) | 73/74 (98.6%) | 25/38 (65.8%) | 146/150 (97.3%) | 0/73 |
| `structured` | 98/112 (87.5%) | 73/74 (98.6%) | 25/38 (65.8%) | 146/150 (97.3%) | 0/73 |
| `structured+evidence` | 100/112 (89.3%) | 73/74 (98.6%) | 27/38 (71.1%) | 146/150 (97.3%) | 73/73 (100%) |

This run includes the invoice schema-example and date-grounding fixes; its
scores were refreshed with the shared field-level scorer, whose
case-insensitive text normalization accepts one handwritten-form email
capitalization difference. The structured variants still match legacy on
digital PDFs and line-item cells;
evidence now covers all 73 non-null digital-PDF fields without changing PDF
values or flags. PNG `form_02_clean_image` spacing errors vary between calls,
so the two-field PNG difference between variants is model-call variance, not
an effect of structured parsing or evidence. Both options stay opt-in: the
stronger model already handled the form date formatting that produced the
earlier structured gain, the shared PNG/OCR errors remain, and the remaining
field errors are documented in the report.

## Ground-truth conventions

- Every schema field is present in every file. A field that does not appear on the document is `null`, so any returned value for it counts as a hallucination.
- Dates are `YYYY-MM-DD` regardless of how the document prints them.
- `total_price`, `unit_price` and `quantity` are JSON numbers, not formatted strings.
- `product_description` and `hs_code` are `null` when the document has no such column.
- `membership_type` uses the schema's lowercase enum values (the document shows them title-cased).
- Text values are exactly as printed. `tests/test_eval_set.py` checks this for every PDF.

## How it was produced

Everything is generated by `generate.py` from Python records. Each record is both rendered into the document and written out as its ground truth, so the two cannot disagree. Nothing was hand-edited.

```bash
python benchmarks/eval_set/generate.py            # regenerate in place
python benchmarks/eval_set/generate.py --out DIR  # or somewhere else
```

It needs only the library's own dependencies (PyMuPDF, Pillow >= 10.1). PDFs are drawn with PyMuPDF's built-in Helvetica. PNGs are drawn at 180 DPI with Pillow's bundled default font. The "handwriting" is that same font with per-character size, baseline and rotation jitter in blue ink. The scan effect is a 1.3° rotation, speckle noise and a slight blur. All randomness uses fixed seeds.

Regeneration is deterministic: PNGs are byte-identical, and so are PDFs within one PyMuPDF version (different versions may serialize the same content differently). `tests/test_eval_set.py` regenerates the set and fails if the committed ground truth, manifest or PDF text is stale. After changing `generate.py`, rerun it and commit the outputs.

## Limitations

- The handwriting is simulated from a typeface, so it is easier than real handwriting. Read results on `form_03` as a lower bound on difficulty, not real-world performance.
- Every document is a single page and in English.
- Twelve documents is enough to show large differences between pipelines, not small ones.

## Licence and data

All names, companies, addresses, phone numbers (in the reserved `555-01xx` range) and emails (on `example.com`/`.org`/`.net`) are fictional. The documents contain no real personal data. The set is released under the repository's [MIT licence](../../LICENSE).
