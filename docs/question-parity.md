# Rust/Python question parity gate

This gate compares the deterministic source projection produced by the Rust domain parser with a Python reference projection. It does not write SQLite or modify source data.

## Run

```bash
python tools/question_snapshot/compare_rust_question_parity.py --input question_snapshot/data/algiers/algiers_quizzes1.json --report target/parity/algiers_quizzes1.json
```

Repeat with `algiers_quizzes2.json` after the first source passes.

## Compared fields

- Canonical question UUID (identity epoch 2)
- Original external question ID
- Owning collection ID and name
- Zero-based question ordinal within its collection
- Canonical response type (`scq`, `mcq`, `combination`, `saq`)
- Language
- Explicit clinical-case source key using the agreed precedence
- Parsed case position and optional declared total

The report lists field-level differences, capped at the first 500 entries while retaining the total discrepancy count.

## Safety boundary

This is stage-one parity only. It does not certify answer-option extraction, QROC grading fields, clinical-case alias registry resolution, taxonomy, translations, media, or revision hashes. Do not migrate SQLite or publish packs based on this report alone. The Python reference uses the existing `content_identity.py` and `question_helpers.py`; the Rust side reads the source directly and emits a JSON projection.
