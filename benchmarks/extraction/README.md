# Field-level extraction scoring

`score.py` compares a predicted extraction JSON object with a ground-truth JSON
object, offline and without an LLM. It reports outcomes per field and in
aggregate, plus grounding flag shares when the prediction is fastdocparse output.
The eval-set harness in [`../eval_set/benchmark_extraction.py`](../eval_set/benchmark_extraction.py)
uses the same scorer.

## CLI

```bash
python benchmarks/extraction/score.py prediction.json ground_truth.json \
  --schema benchmarks/eval_set/schemas/membership_form.json
```

By default this prints a readable per-field summary table. Use `--json` to
print the machine-readable result instead, `--output score.json` to also write
it to a file, and `--order-sensitive-lists` to require list rows in order.
`--schema` is optional (JSON or YAML); without it, field types and list row
keys are inferred from the values.

The prediction can be a normal fastdocparse result (per-field
`{"value": ..., "flags": [...], ...}` envelopes) or a plain mapping of field
names to values. `_meta` is ignored.

## Python API

```python
from benchmarks.extraction import score_extraction, format_summary_table
from fastdocparse.schema import Schema

schema = Schema.from_file("src/fastdocparse/schemas/invoice.json")
result = score_extraction(prediction, ground_truth, schema)
print(format_summary_table(result))
```

Pass `list_order_sensitive=True` to require list order. The result contains:

- `fields`: one entry per scored field with `expected`, `actual`, `reported`
  (whether the prediction included the key), `outcome`, `flags`,
  `evidence_count`, and — for list fields — row/cell `list` details.
- `counts`: outcome counts (`match`, `correct_null`, `missing`,
  `hallucination`, `mismatch`, `extra`), flag counts, evidence counts, and
  `non_null_fields`.
- `aggregate`: `total`, `correct` (`match + correct_null`), `accuracy`
  (`correct / total`, with extra predicted fields in the denominator), and
  `present_value_accuracy` (`match / (match + missing + mismatch)`).
- `extra_fields`: predicted keys not in the schema or ground truth.
- `list_cells`: aggregate `reference_cells`, `matched_cells`, and `extra_rows`.
- `grounding`: `available`, `non_null_fields`, flag totals, `grounded_share`,
  and `failed_check_share`.
- `options`: the list-order setting used.

## Comparison rules

Comparisons reuse the normalization helpers in
[`src/fastdocparse/grounding.py`](../../src/fastdocparse/grounding.py) rather than
duplicating them:

- **Text**: trimmed, whitespace-collapsed, and case-insensitive
  (`"Acme   Corp"` matches `" acme corp "`). Punctuation and missing internal
  spaces still differ.
- **Numbers and currency** (`number` / `currency` fields, or inferred numeric
  literals/formatted numbers): parsed values must be within `0.01`, tolerating
  thousands separators and currency prefixes (`"$1,234.50"` matches `1234.5`).
  Plain digit strings in text fields stay text, so `"0100"` does not match
  `"100"`.
- **Dates** (`date` fields or recognizable date strings): parsed calendar dates
  must match, so `"2025-03-14"` matches `"14 Mar 2025"`.
- **Enums**: case-insensitive text comparison.
- **Booleans**: must have the same type and value.
- **Null and blank**: `null` and empty/whitespace-only strings are both treated
  as absent. Both absent is `correct_null`; expected present but absent is
  `missing`; expected absent but present is `hallucination`.
- **Extra fields**: keys in the prediction that are not schema fields or
  ground-truth keys get outcome `extra` and count against aggregate accuracy.

### List fields

List fields (for example `line_items`) are matched **order-insensitively by
default**: each expected row must match a distinct predicted row on all
sub-fields (using the sub-field comparison rules above). Duplicate rows consume
separate predictions. The field outcome is `match` only when row counts are
equal and every expected row matches; otherwise it is `mismatch`. `list_cells`
uses maximum-weight row assignment to count matching sub-field cells, and
`extra_rows` counts predicted rows beyond the expected count. Scalar list
items (with no sub-fields) compare directly with the same rules. With
`list_order_sensitive=True` / `--order-sensitive-lists`, rows are compared
positionally instead.

## Grounding shares

When the prediction uses fastdocparse envelopes (`value` plus a `flags` list),
`grounding.available` is `true`. `grounded_share` and `failed_check_share` are
the fractions of **non-null predicted fields** whose flags include `grounded`
or `failed_check`, respectively (absent/blank values are excluded). For plain
mappings, or predictions with no fastdocparse envelopes, the shares are `null`
and the table prints grounding as unavailable.

## Tests

[`tests/test_extraction_scoring.py`](../../tests/test_extraction_scoring.py)
contains offline regression tests with hand-written pairs covering missing and
extra fields, null versus empty string, numeric/date/case normalization,
order-insensitive and ordered lists, grounding shares, schema-optional
inference, the CLI, and a real eval-set ground truth.
