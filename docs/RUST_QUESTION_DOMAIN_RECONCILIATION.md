# Rust question-domain reconciliation

Status: **the core domain/compiler foundations described here have been ported into the unified implementation on `main`**. This document is now a reconciliation record, not a pending migration plan.

## Branch history and current state

The historical branches remain available:

- `feat/rust-question-domain-model`
- `feature/rust-question-compiler`
- `integration/rust-question-unified`

They diverged from the current main line. Their histories should not be merged wholesale because both feature branches contain overlapping implementations and main has since evolved. The current implementation is in `main`, under a single `src/domain/question/` module tree, with shared domain behavior in `src/domain/`.

## Consolidated ownership on main

### Source and identity

- `src/domain/question/identity.rs`: stable identity derivation and source ID handling.
- `src/domain/question/source.rs`: source snapshot parsing, source collection/question DTOs, response types, and case position.
- `src/domain/question/models.rs`: import/source metadata types.
- `src/domain/question/importer.rs`: ordered source import, file metadata, duplicate handling, and explicit later-file precedence.

### Normalization and validation

- `src/domain/question/normalize.rs`: source envelope expansion, response aliases, option/correctness extraction, and text cleanup.
- `src/domain/question/validation.rs`: normalized response and option validation.
- `src/domain/answers.rs`: canonical answer contracts, answer normalization, and quarantine reasons.
- `src/domain/text.rs`: shared text cleanup.
- `src/domain/normalization.rs`: preflight candidate/audit behavior.

### Canonical domain behavior

- `src/domain/clinical_case.rs`: clinical-case identity, alias resolution, grouping, and aggregation.
- `src/domain/question_revision.rs` and `src/domain/revision.rs`: canonical revision payloads and deterministic hashes.
- `src/domain/taxonomy.rs`: bundled Algiers taxonomy parsing, validation, and stable IDs.

### SQLite infrastructure

- `src/domain/question/schema.rs`: SQLite content schema and version contract.
- `src/domain/question/sqlite_schema.rs`: schema installation and verification.

## Verified checks

GitHub Actions run [#151](https://github.com/antarchebbah/icosion/actions/runs/47188391033) passed:

- Rust formatting.
- Rust tests.
- Clippy with warnings denied.
- Python–Rust projection parity for 47,845 Algiers source occurrences across the two ordered source files.

The parity projection verifies stable IDs, occurrence ordering/provenance, response type, language, clinical-case key/position, and normalized answer contracts. It does not yet verify every SQLite output table or the full publication pipeline.

## Remaining gaps before Rust publication

The following are still required before treating the Rust compiler as a production replacement for the Python builder:

1. Full taxonomy/category/subcategory resolution and diagnostics.
2. Full clinical-case grouping, ordering, and whole-case quarantine.
3. Exam occurrence parsing, source ownership, and provenance validation.
4. Complete row mapping and transactional snapshot writer.
5. Deterministic manifest and quality report generation.
6. FTS population and parity.
7. Publication gates: schema fingerprint, exact derived counts, contiguous case positions, foreign-key check, and SQLite quick check.
8. Full persisted-table parity against the unchanged Python reference.

## Rules for future ports

1. Keep one identity implementation and preserve identity epoch 2.
2. Keep source DTOs distinct from canonical learner-domain entities.
3. Preserve ordered imports and the reviewed `later-input-wins` policy for Algiers inputs.
4. Preserve every source occurrence and its provenance even when multiple occurrences share one durable question ID.
5. Do not infer union semantics for exam occurrences, tags, or metadata during a later-file override.
6. Keep the Python compiler as the production reference until every publication gate above passes.
7. Do not delete the historical feature branches as part of routine cleanup.
