# Extraction A/B on the synthetic eval set — Qwen 3.5 397B (UPB AI Gateway)

Paired extraction run over the 12-document [synthetic eval set](../benchmarks/eval_set/README.md)
using `gwdg.qwen3.5-397b-a17b-no-think` through the University of Paderborn AI
Gateway at `https://ai-gateway.uni-paderborn.de/v1`. All three variants use the
same model, code path, and documents; only `ExtractionConfig` changes (which
selects the structured prompt/chunker and evidence collection). No document
errored.

This run includes two eval-driven fixes: the bundled invoice example no longer
sets `product_description` to `product_name`, and grounding recognizes printed
`DD.MM.YYYY` and `DD-Mon-YYYY` dates. Scores below were refreshed with the
shared field-level scorer ([`benchmarks/extraction/score.py`](../benchmarks/extraction/score.py)):
its case-insensitive text comparison now accepts the handwritten form's email
capitalization (`eWhitfield@example.net` vs `ewhitfield@example.net`), lifting
each variant by one field. The stored extraction values are unchanged.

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
| `legacy` | off | off | 98/112 (87.5%) | 73/74 (98.6%) | 25/38 (65.8%) | 146/150 (97.3%) | 0/73 (0%) |
| `structured` | on | off | 98/112 (87.5%) | 73/74 (98.6%) | 25/38 (65.8%) | 146/150 (97.3%) | 0/73 (0%) |
| `structured+evidence` | on | on | 100/112 (89.3%) | 73/74 (98.6%) | 27/38 (71.1%) | 146/150 (97.3%) | 73/73 (100%) |

Outcome counts over 112 schema fields:

| variant | match | correct null | missing | hallucination | mismatch |
|---|---|---|---|---|---|
| `legacy` | 96 | 2 | 0 | 0 | 14 |
| `structured` | 96 | 2 | 0 | 0 | 14 |
| `structured+evidence` | 98 | 2 | 0 | 0 | 12 |

Flag counts are identical across variants: 108 grounded, 2 ungrounded,
4 `invalid_format`, 0 `missing_required`, 0 `failed_check`. On digital PDFs,
`structured` and `structured+evidence` changed only one extraction value
relative to legacy — `importer_address` on `inv_07_multicolumn_tables`, which
is wrong in every variant — and all other PDF values are identical. This model
already normalized the form dates in legacy, so PDF accuracy is flat at 73/74
(98.6%), with 125/125 PDF line-item cells matched. The overall cell score is
146/150 (97.3%); all four missed cells are PNG product-name spacing errors.
`structured+evidence` records positioned evidence for all 73 non-null PDF
fields (100%), including the two newly recognized dates. Evidence coverage is
0/37 on PNGs because they do not have a structured parse.

On PNGs, `legacy` and `structured` scored 25/38 while `structured+evidence`
scored 27/38. The difference is only two spacing errors on
`form_02_clean_image` (`MarcusDelgado`, `19Hemenway St,Apt4`) in legacy and
structured. PNGs take the same OCR path in every variant and carry no
structured evidence; the two fields also alternate between correct and
corrupted across model calls, so this is call-to-call variance rather than an
effect of structured parsing or evidence collection.

Elapsed time summed across documents was 108.0s (`legacy`), 106.5s
(`structured`), and 69.9s (`structured+evidence`). Most documents finished in a
few seconds, but one document per variant spent about 61–63s waiting on the
gateway (a different document each time). This reflects gateway latency and
does not establish a speed difference.

## Error triage

- **Invoice schema example duplication is fixed.** The bundled
  [`invoice.json`](../src/fastdocparse/schemas/invoice.json) example had set
  `product_description` equal to `product_name` even though the example
  document has no description column, so the model copied names into
  `product_description` where ground truth expects `null`. Setting the example
  fields to `null` fixed all 19 previously missed PDF line-item cells
  (`inv_01`, `inv_04`, `inv_05`, `inv_08`); all three variants now match
  125/125 PDF line-item cells.
- **Printed `DD.MM.YYYY` and `DD-Mon-YYYY` dates now ground and carry
  evidence.** `inv_02` prints `12.06.2025` and `inv_04` prints `15-Jan-2025`;
  both normalize correctly to `2025-06-12` and `2025-01-15`, and both fields
  are now `grounded` with one evidence element in `structured+evidence`. PDF
  evidence coverage is 73/73 (100%). The two remaining ungrounded flags are PNG
  fields on `form_02_clean_image`, which do not have a structured parse.
- **Multi-column invoice still mixes buyer/ship-to address.** On
  `inv_07_multicolumn_tables` all variants return the right `importer_name`,
  but include the ship-to name (`Atlantic Renewables Warehouse 2`) in
  `importer_address`; legacy also appends the second ship-to address. The
  structured path returns only the buyer address lines after that wrong prefix,
  but still mismatches the expected address. This is the only remaining PDF
  field mismatch.
- **`inv_05_long_table` does not need table detection to extract rows.** The
  structured parse emits zero table elements for that PDF and renders its rows
  as text blocks; the model still returned all 12 items with correct values and
  all 60 line-item cells. No rows or merged cells were dropped.
- **Inferred tables help the form case.** `form_04_multicolumn` renders an
  inferred two-column table and scores 10/10 in every variant;
  `inv_07_multicolumn_tables` also has an inferred top table, but its line
  items remain flat text and the address error above persists.
- **PNG errors are OCR spacing and recognition, not the structured path.**
  All variants share 11 PNG mismatched fields (including `line_items`): missing
  spaces and corruption from OCR on `inv_03_clean_image` and
  `inv_06_degraded_scan`, and spacing/recognition errors on handwritten
  `form_03_handwritten` (`Eleanorwhitfield`, `Thomaswhitfield`,
  `6 OrchardHil/ Rd`, phone spacing). `legacy` and `structured` add two
  spacing mismatches on `form_02_clean_image` (`MarcusDelgado`,
  `19Hemenway St,Apt4`); those same fields alternate across calls. The
  handwritten email's capitalization difference now matches under the scorer's
  case-insensitive text comparison. Four PNG line-item cells are missed because
  of product-name spacing; `product_description` is now correctly `null` on
  those rows.
- **Enum casing is flagged, not treated as a wrong value.** All four forms
  return title-cased membership types (`Family`, `Student`, `Senior`,
  `Individual`) that are semantically correct under the harness's
  case-insensitive comparison, but fail the schema's lowercase enum check
  (`invalid_format`).
- **Scanned-table baseline is separately scoped.** The cTDaR sample is
  image-only scans evaluated by the offline ruled-line backend (23/35 tables
  and 1,812/8,975 cells searched at envelope IoU 0.50; unruled historical
  tables remain a documented gap in the
  [cTDaR README](../benchmarks/ctdar/README.md)), not a regression addressed by
  this A/B run.

## Conclusion

After the schema-example and date-grounding fixes, overall accuracy is
98/112 (87.5%) for `legacy` and `structured` and 100/112 (89.3%) for
`structured+evidence`; digital-PDF accuracy is 73/74 (98.6%), PDF line-item
recall is 125/125, and every non-null PDF field has positioned evidence
(73/73). `structured_pdf` still shows no extraction
gain over legacy on this set: it matches legacy on PDF accuracy and changes
only one wrong value's formatting. `include_evidence` adds full PDF evidence
coverage without changing PDF values or flags, but defaults stay opt-in because
the sample remains 12 documents with one model and PNG spacing errors vary
between calls. Follow-ups worth tracking separately: multi-column
buyer/ship-to disambiguation, PNG/OCR spacing and corruption, and completing
the vision-LLM/latency benchmark.
