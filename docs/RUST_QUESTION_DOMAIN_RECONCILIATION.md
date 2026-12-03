# Rust question-domain reconciliation

Status: architecture inspection complete; implementation has not yet been transplanted.

## Verified branch relationship

Both feature branches descend from the same current `main` commit (`1715d4a1c7548849ebcd900051fb1962f89a311d`) and are not behind it.

- `feature/rust-question-compiler`: 51 commits ahead of main.
- `feat/rust-question-domain-model`: 78 commits ahead of main.

The domain-model branch has advanced since the earlier comparison, so use these current counts rather than the earlier 76-commit figure.

## What each branch contributes

### Compiler branch — retain as the ingestion/compiler implementation

- `question/identity.rs`: Python-compatible identity epoch 2 namespace constants, canonicalization, source IDs and UUID derivation.
- `question/importer.rs` + `models.rs`: ordered source import, file hashes, duplicate policy and source provenance.
- `question/normalize.rs`: source-envelope expansion, response-type aliases, options/correctness normalization and HTML cleanup.
- `question/validation.rs`: normalized option and response validation.
- `question/schema.rs` + `sqlite_schema.rs`: learner SQLite v10 DDL, indexes, initialization and schema verification.
- `taxonomy.rs`: curriculum taxonomy parsing and stable taxonomy IDs.

The compiler migration document explicitly says that clinical-case grouping, taxonomy resolution in the full compiler, exam occurrence parsing, complete row mapping, manifest writing, quality reporting and full-corpus parity are not complete. The schema installer is not a complete snapshot writer.

### Domain-model branch — retain as the canonical content model

- `question.rs`: source snapshot parsing, source collection/question types, response type, case position, canonical question/option/case data and question identity helpers.
- `answers.rs`: answer contracts, option normalization and quarantine reasons.
- `clinical_case.rs`: case identity registry, alias resolution and grouping/aggregation.
- `question_revision.rs` + `revision.rs`: canonical revision payloads and deterministic revision hashes.
- `normalization.rs`: safe preflight candidate/audit records.
- `text.rs`: shared text and markup cleanup.
- `taxonomy.rs`: bundled Algiers taxonomy types and validation.

## Required unified module tree

Use one `src/domain/question/` directory and remove the competing file-module shape (`src/domain/question.rs`) only as part of the same atomic module migration.

Proposed structure:

```text
src/domain/
  mod.rs
  taxonomy.rs
  question/
    mod.rs
    identity.rs
    source.rs
    model.rs
    answers.rs
    clinical_case.rs
    revision.rs
    question_revision.rs
    normalization.rs
    text.rs
    importer.rs
    import_models.rs
    normalize.rs
    validation.rs
    schema.rs
    sqlite_schema.rs
```

### Ownership and merge rules

1. **Identity:** consolidate to one implementation. The compiler branch's named namespace constants and identity-epoch documentation are the migration anchor. Compare every generated UUID against the domain-model implementation and Python before deleting either implementation. Never silently change identity epoch 2.
2. **Source parsing:** move `SourceSnapshot`, `SourceCollection`, `CollectionData`, `SourceQuestion`, `ResponseType` and `CasePosition` from the domain branch's `question.rs` into `source.rs` (or `model.rs` if the types are not purely source DTOs).
3. **Canonical content:** preserve the domain branch's canonical question, option, combination, short-answer, translation, membership, explanation and clinical-case structures in `model.rs`.
4. **Answers and cases:** preserve `answers.rs` and `clinical_case.rs` behavior; adapt imports to the unified module. Do not replace these with the compiler's smaller validation enum.
5. **Revisions and text:** preserve the domain branch's revision hashing and text helpers; make compiler normalization call the shared functions where semantics match, not maintain duplicate cleaners.
6. **Import:** retain the compiler branch's ordered import, source-file hashes, duplicate handling and explicit `later-input-wins` overlay policy. Keep import DTOs distinct from canonical learner-domain entities.
7. **SQLite:** retain the compiler branch's v10 schema and transactional verifier. Add row mapping/writer, FTS, manifest and quality reporting only after parity fixtures cover each source field.
8. **Taxonomy:** keep one taxonomy implementation. Compare the two versions and use the version whose bundled taxonomy and stable IDs match the Python content pipeline.

## Dependency reconciliation

Current manifests differ:

- Compiler branch: `sha2 = 0.11`, `sqlx = 0.9`, `regex`, `unicode-normalization`; it imports `uuid::Uuid` in `identity.rs` but its displayed `Cargo.toml` does not declare `uuid` directly. Verify and fix this before treating the branch as buildable.
- Domain-model branch: `sha2 = 0.10`, `html-escape`, `unicode-normalization`, direct `uuid`; it does not yet declare the compiler's SQLx dependency.

Integration decision: use one direct `uuid` dependency, one `sha2` version (prefer 0.11 if compatible with the existing toolchain and all code), and retain `sqlx 0.9` for the compiler's SQLite implementation. Retain `regex`, `html-escape` and `unicode-normalization` only where actual unified source uses them. Resolve all versions in one lockfile update and run the full workspace checks.

## Atomic migration sequence

1. Copy the reconciliation module skeleton into the integration branch.
2. Move the domain-model `question.rs` into `question/source.rs` and `question/model.rs`, updating all imports in one commit.
3. Move answers, clinical cases, revisions, normalization and text modules under `question/`; preserve public API through re-exports in `question/mod.rs`.
4. Port compiler identity/import/normalization/validation/schema modules and resolve duplicate functions by explicit ownership above.
5. Reconcile Cargo dependencies and compile.
6. Add source fixtures and parity assertions before expanding row mapping.
7. Implement remaining compiler phases: taxonomy/case resolution, exam parsing, complete SQL row writer, manifest, quality report.
8. Run full Algiers corpus parity against the unchanged Python reference.

## Stop conditions

- Do not merge either feature branch into main.
- Do not delete either feature branch.
- Do not claim compiler parity from unit tests or schema initialization alone.
- Do not publish Rust-generated packs until complete corpus parity, deterministic output, schema integrity and manifest checks pass.
