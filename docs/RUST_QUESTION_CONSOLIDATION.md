# Rust question architecture consolidation

Status: **the selected question-domain and compiler foundations are now consolidated on `main`**. The two historical source branches remain available as audit references; their commit histories have not been merged wholesale.

## Current main-branch implementation

The unified implementation lives under one `src/domain/question/` module tree:

- `identity.rs`: stable Python-compatible question identity.
- `source.rs`: source snapshot parsing, source collections/questions, response types, and source provenance.
- `models.rs`: import/source metadata models.
- `importer.rs`: ordered multi-file import, duplicate handling, and explicit later-input precedence.
- `normalize.rs`: source envelope expansion, response aliases, option extraction, and text normalization.
- `validation.rs`: normalized response and option validation.
- `schema.rs` and `sqlite_schema.rs`: SQLite content schema and schema initialization/verification.

The canonical domain behavior remains in `src/domain/`: answer contracts, clinical-case identity/grouping, revision payloads and hashes, normalization audit types, taxonomy, and text helpers.

## Verified parity boundary

GitHub Actions run [#151](https://github.com/antarchebbah/icosion/actions/runs/47188391033) passed formatting, tests, Clippy, and the Python–Rust Algiers projection comparison.

The comparison matched **47,845 question occurrences** across the ordered inputs:

1. `algiers_quizzes1.json` — 4,170 occurrences.
2. `algiers_quizzes2.json` — 43,675 occurrences.

The compared projection includes ordered occurrence counts, source-file index/path, stable question identity, external ID, collection and ordinal provenance, response type, language, clinical-case key/position, and normalized answer contract. It preserves repeated occurrences and repeated combination letters.

This is a complete-corpus parity result for that projection. It is **not** proof that the Rust compiler already produces a byte-for-byte equivalent SQLite pack or parity for taxonomy resolution, exam occurrences, every persisted content table, manifest, FTS, or quality report.

## Remaining compiler work

1. Complete taxonomy resolution and source-evidence diagnostics.
2. Complete clinical-case compilation and whole-case quarantine behavior.
3. Port exam occurrence parsing and source ownership rules.
4. Implement complete normalized row mapping and transactional SQLite writing.
5. Generate deterministic manifest and quality report.
6. Verify FTS parity, all derived counts, foreign keys, quick check, and schema fingerprint.
7. Extend Python–Rust parity to every persisted table and report before replacing the Python production builder.

## Branch policy

- Keep `feat/rust-question-domain-model` and `feature/rust-question-compiler` intact as historical references until the remaining compiler work is complete.
- Do not merge their full branch histories blindly: they diverged from the current main line and contain overlapping implementations.
- Port any still-needed behavior into the single main-branch module tree, with tests and explicit ownership.
- Do not publish Rust-generated packs or retire the Python production builder until the full publication contract passes.
