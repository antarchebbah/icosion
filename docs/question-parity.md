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
- Normalized answer contract: response type, option labels/text/explanations/correctness, correct labels, combination choices, QROC answers, and grading criteria

The report lists field-level differences, capped at the first 500 entries while retaining the total discrepancy count.

## Safety boundary

This gate now includes a first answer-contract projection for options, correct labels, combination choices, QROC answers, and grading criteria. It still does not certify full QROC grading parity, clinical-case alias registry resolution, taxonomy, translations, media, explanation normalization, or revision hashes. Do not migrate SQLite or publish packs based on this report alone. The Python reference uses the existing `content_identity.py` and `question_helpers.py`; the Rust side reads the source directly and emits a JSON projection.
