# Rust question compiler migration

Status: Phase 1 foundation (in progress)

This work is being implemented in the existing Laravel Rust application. It does
not introduce a second backend or replace the existing Python compiler yet.

## Compatibility constraints

The Python implementation remains the reference until the Rust compiler passes
corpus-level parity checks. The following rules are frozen:

- Identity epoch 2 and the UUID namespaces in `content_identity.py`.
- A durable question ID must come from `id`, `sourceId`, or `source_id`.
  Text and row position must never be used as identity fallbacks.
- Algiers inputs are processed in this order:
  1. `algiers_quizzes1.json`
  2. `algiers_quizzes2.json`
- Algiers uses the explicit `later-input-wins` correction-overlay policy.
  Conflicting revisions within one source file remain errors.
- The learner snapshot contract remains content schema 10, exam parser 3,
  manifest 3. No schema migration is part of Phase 1.

## Phase 1 implementation

The initial Rust modules are:

- `domain/question/identity.rs`: Python-compatible UUID namespace constants,
  NFC normalization, source ID extraction and stable question UUID generation.
- `domain/question/models.rs`: imported-question and source-file metadata types.
- `domain/question/importer.rs`: ordered JSON import, duplicate detection,
  explicit later-file override policy and per-input SHA-256.
- `domain/question/validation.rs`: initial response-type and option-contract
  validation primitives.

The importer currently accepts either a top-level JSON array or an object with
a `questions` array. It intentionally preserves the original JSON payload so
that fields not yet modeled are not discarded.

## Local verification

Run from the repository root:

```powershell
cargo fmt --all -- --check
cargo test
cargo clippy --all-targets --all-features -- -D warnings
```

## Next phases

1. Add checked-in, anonymized source fixtures covering each actual Algiers
   question shape and compare Rust normalization with Python normalization.
2. Port category/subcategory identity, temporary clinical-case aliases,
   clinical-case grouping and exam occurrence parsing.
3. Port quarantine, quality diagnostics, revision audit and the complete
   duplicate/revision policy from the Python contract.
4. Port the SQLite schema, indexes, FTS tables, deterministic seed writer,
   manifest and integrity checks.
5. Build the Rust-vs-Python parity harness for the two ordered Algiers inputs.
6. Add admin preview/review/publish endpoints only after the compiler can
   produce and validate an immutable snapshot.

Do not remove or bypass the Python production build until the parity harness
passes on the complete Algiers corpus.

## Phase 2 progress: SQLite schema installation

The Rust branch now contains:

- `domain/question/schema.rs`: the 29-table SQLite content schema and
  33 indexes from the Python v10 snapshot builder, plus schema/parser/manifest
  version constants.
- `domain/question/sqlite_schema.rs`: transactional schema installation,
  SQLite `user_version` stamping, required-table checks, integrity checking,
  and foreign-key validation.
- In-memory SQLite tests for successful initialization and rejection of a
  second non-idempotent initialization.

The schema installer is infrastructure only. It does not yet normalize or
insert questions, create the manifest, or produce a publishable snapshot.
Those steps remain blocked on porting the Python normalization and row mapping
contract so the Rust writer cannot silently drop source fields.

## Phase 3 progress: source normalization

Added `domain/question/normalize.rs` as a first Rust port of the Python
`question_helpers.py` source-normalization primitives:

- canonical response-type aliases, without guessing unsupported/missing types;
- source quiz envelope expansion and source-bundle metadata propagation;
- option extraction from `suggestionsLocal`, `suggestions`, or A-J fields;
- correct-option extraction and combination-letter normalization;
- HTML entity decoding and conservative HTML-to-Markdown/plain-text cleanup.

The module includes focused unit tests. This is not yet a full parity claim:
the Python HTML parser handles more markup edge cases, and the compiler still
needs the complete normalization pipeline, taxonomy resolution, clinical-case
grouping, exam occurrence parsing, SQL row mapping, manifest, and quality report.
The Algiers two-file import must remain ordered and use the explicit
`later-input-wins` policy.

## Phase 3 follow-up: importer now uses source-envelope normalization

The Rust importer now delegates row expansion to
`domain/question/normalize::extract_question_rows` rather than maintaining a
second, narrower JSON-envelope parser. It accepts the supported top-level
question arrays, bundle arrays, `questions` objects, and nested
`data.questions` bundle shape, while preserving bundle metadata and source
ordinals before identity/deduplication.

Added an importer regression test for nested bundle metadata, plus normalizer
regressions for empty `suggestionsLocal` fallback and invalid option-label
fallback. The invalid-label fixture now expects positional labels (A, B, C…),
matching the Python helper's option-label behavior.

Validation status: repository writes are committed, but this environment has
not run a Windows Cargo build. Run `cargo fmt --all -- --check`,
`cargo test`, and `cargo clippy --all-targets --all-features -- -D warnings`
locally before treating this phase as verified.

## Phase 4: canonical validation consumes normalized source options

Question validation now calls the shared normalizer instead of independently
reading only `options/answers/choices`. This ensures validation sees the same
source option representation that the compiler will later persist:

- `suggestionsLocal`, falling back when it is empty;
- `suggestions`;
- canonical `options`, `answers`, and `choices` arrays;
- text aliases `text`, `label`, `value`, and `content`;
- correctness aliases `isCorrect`, `is_correct`, and `correct`.

Added regression coverage for source suggestion fallback and canonical option
arrays. This closes a validation/normalization mismatch discovered during
review: a question could previously normalize from `suggestions` but be
rejected by validation because that validator only inspected a different set
of fields.

The Rust SQLite schema currently defines the v10 learner contract (29 tables)
and schema verification, but there is not yet a complete Rust row writer,
taxonomy/case/exam compiler, manifest writer, or Python parity gate. Do not
treat the Rust generator as a replacement for the Python production builder
until those phases are implemented and the full Algiers pack passes parity.
