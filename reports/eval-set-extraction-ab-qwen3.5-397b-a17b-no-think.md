# Extraction A/B on the synthetic eval set — Qwen 3.5 397B (UPB AI Gateway)

Paired extraction run over the 12-document [synthetic eval set](../benchmarks/eval_set/README.md)
using `gwdg.qwen3.5-397b-a17b-no-think` through the University of Paderborn AI
Gateway at `https://ai-gateway.uni-paderborn.de/v1`. All three variants use the
same model, code path, and documents; only `ExtractionConfig` changes (which
selects the structured prompt/chunker and evidence collection). No document
errored.

- Raw report: [eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json](eval-set-extraction-ab-qwen3.5-397b-a17b-no-think.json)
- Harness: [`benchmarks/eval_set/benchmark_extraction.py`](../benchmarks/eval_set/benchmark_extraction.py)
- Model variant: `-no-think`; the default thinking variant returned truncated
  JSON on a smoke-test invoice
- Request timeout: 120s (the library default is 60s), leaving headroom for
  gateway latency; no document timed out
- Runtime: Python 3.12.7, fastdocparse 0.3.0, PyMuPDF 1.28.2, RapidOCR 1.4.4

The run evaluates `structured_pdf` and `include_evidence`; extraction defaults
stay unchanged (`False`) until a broader evaluation justifies promoting them.

## Results

| variant | `structured_pdf` | `include_evidence` | all docs (correct/total) | digital PDFs | PNGs (OCR) | line-item cells | PDF evidence coverage |
|---|---|---|---|---|---|---|---|
| `legacy` | off | off | 95/112 (84.8%) | 69/74 (93.2%) | 26/38 (68.4%) | 122/150 (81.3%) | 0/73 (0%) |
| `structured` | on | off | 95/112 (84.8%) | 69/74 (93.2%) | 26/38 (68.4%) | 122/150 (81.3%) | 0/73 (0%) |
| `structured+evidence` | on | on | 93/112 (83.0%) | 69/74 (93.2%) | 24/38 (63.2%) | 122/150 (81.3%) | 71/73 (97.3%) |

Outcome counts over 112 schema fields:

| variant | match | correct null | missing | hallucination | mismatch |
|---|---|---|---|---|---|
| `legacy` | 93 | 2 | 0 | 0 | 17 |
| `structured` | 93 | 2 | 0 | 0 | 17 |
| `structured+evidence` | 91 | 2 | 0 | 0 | 19 |

Flag counts are identical across variants: 106 grounded, 4 ungrounded,
4 `invalid_format`, 0 `missing_required`, 0 `failed_check`. On digital PDFs,
`structured` and `structured+evidence` changed only one extraction value
relative to legacy — `importer_address` on `inv_07_multicolumn_tables`, which
remains wrong — and all other PDF values are identical. This model already
normalizes the form date formats correctly in legacy, so PDF accuracy is flat
at 69/74 (93.2%). `structured+evidence` adds positioned evidence for 71 of 73
non-null PDF fields (97.3%); the two gaps are the unrecognized date formats
below. Evidence coverage is 0/37 on PNGs because they do not have a structured
parse.

The only value difference between `structured` and `structured+evidence` is on
PNG `form_02_clean_image`, where two values lost their spaces (`MarcusDelgado`,
`19Hemenway St,Apt4`) and dropped from 10/10 to 8/10. PNGs take the same OCR
path in every variant and carry no structured evidence, so this is model-call
variance rather than an effect of evidence collection.

Elapsed time summed across documents was 100.5s (`legacy`), 94.8s
(`structured`), and 122.2s (`structured+evidence`) — about 8–10s per document
on average, with gateway latency varying widely (one PDF took 71.6s). This run
does not establish a speed difference.

## Error triage

- **Invoice schema example causes line-item description duplication.** The
  bundled [`invoice.json`](../src/fastdocparse/schemas/invoice.json) example
  sets `product_description` equal to `product_name` even though the example
  document has no description column. The model copied names into
  `product_description` on invoices with no description, while ground truth
  expects `null`. On PDFs this accounts for all 19 missed line-item cells
  (`inv_01` 3, `inv_04` 2, `inv_05` 12, `inv_08` 2); all other PDF line-item
  cells match. It also contributes to PNG line-item misses, which are
  compounded by OCR spacing. Scoring stays strict against ground truth;
  changing the example schema is a separate follow-up.
- **Two correct dates are not recognized as grounded/evidence.** `inv_02`
  prints `12.06.2025` and `inv_04` prints `15-Jan-2025`; both variants
  normalize them correctly to `2025-06-12` and `2025-01-15`, but the grounding
  date matcher does not recognize those printed formats, so both fields get
  `ungrounded` and no evidence. Supporting these formats would raise PDF
  evidence coverage from 71/73 to 73/73.
- **Multi-column invoice still mixes buyer/ship-to address.** On
  `inv_07_multicolumn_tables` all variants return the right `importer_name`,
  but include the ship-to name (`Atlantic Renewables Warehouse 2`) in
  `importer_address`; legacy also appends the second ship-to address. The
  structured path returns only the buyer address lines after that wrong prefix,
  but still mismatches the expected address.
- **`inv_05_long_table` does not need table detection to extract rows.** The
  structured parse emits zero table elements for that PDF and renders its rows
  as text blocks; the model still returned all 12 items with correct values
  apart from the schema-example duplication. No rows or merged cells were
  dropped.
- **Inferred tables help the form case.** `form_04_multicolumn` renders an
  inferred two-column table and scores 10/10 in every variant;
  `inv_07_multicolumn_tables` also has an inferred top table, but its line
  items remain flat text and the address error above persists.
- **PNG errors are OCR spacing and recognition, not the structured path.**
  `legacy` and `structured` share all 12 PNG field mismatches and 9 missed PNG
  line-item cells. Most are missing spaces from OCR (`HarboursideGifts`,
  `OakPictureFrame`, `(802)555-0117`, `GreenleafTeaHouse`), plus corrupted
  characters on the degraded scan (`2210FilmoreSt,anFrancisco,CA94115,A`).
- **Enum casing is flagged, not treated as a wrong value.** All four forms
  return title-cased membership types (`Family`, `Student`, `Senior`,
  `Individual`) that are semantically correct under the harness's
  case-insensitive enum comparison, but fail the schema's lowercase enum check
  (`invalid_format`).
- **Scanned-table baseline is separately scoped.** The cTDaR sample is
  image-only scans with no table recognition model, so its 0/35 table and
  0/8,975 cell score is a documented capability gap in the
  [cTDaR README](../benchmarks/ctdar/README.md), not a regression addressed by
  this A/B run.

## Conclusion

With a stronger model, `structured_pdf` shows no extraction-accuracy gain on
this set: digital-PDF accuracy is flat at 69/74 (93.2%) and line-item recall is
unchanged. Legacy already handles the form dates that produced the earlier
structured gain, and the remaining errors are schema-example duplication, OCR
spacing/corruption, one multi-column address disambiguation, and two grounding
date formats. `include_evidence` still adds positioned evidence for 71 of 73
non-null PDF fields (97.3%) without changing PDF results or flags; the lower
overall score comes from PNG model-call variance. Both options stay opt-in:
the case for evidence is coverage rather than accuracy, and the sample remains
12 documents with one model. Follow-ups worth tracking separately:
date-format grounding/evidence support, the invoice schema example's
`product_description`, multi-column buyer/ship-to disambiguation, and PNG/OCR
spacing.
