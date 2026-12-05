# Recovery and migration plan

## Source repository

The preserved source is antarchebbah/icosion_platform, branch master. It contains the previous Flutter learner application, React admin application, Cloudflare API, SQLite/D1 schema, question snapshot tooling, and content synchronization contracts.

The source repository is not a Laravel Rust codebase. The deleted Rust/Dioxus work is not present in its current master or feat/rust-dioxus-foundation branch trees. Do not claim that the old Rust workspace has been recovered.

## Recovered into this repository

- data/reference/algiers/algiers_content_identity_registry.json: exact legacy Algiers identity authority and reviewed temporary clinical-case aliases.
- data/reference/algiers/algiers_curriculum_taxonomy.json: exact Algiers curriculum module taxonomy.
- docs/content-data-contract.md: the reviewed content compiler contract, including durable identity, bilingual/source provenance rules, clinical-case quarantine, deterministic publication, and Algiers input ordering.
- database/migrations/2026_12_01_000001_create_icosion_content_tables.rs: the new Laravel Rust native migration for the first normalized bilingual content model.

## Important source references

| Legacy source | Purpose |
|---|---|
| tools/question_snapshot/build_university_packs.py | Deterministic pack compilation and validation |
| tools/question_snapshot/import_questions_db_to_flutter.py | Existing SQLite content-pack importer |
| tools/question_snapshot/import_questions_db_to_hono.py | Existing server-side content import |
| tools/question_snapshot/content_identity.py | Stable content identity rules |
| tools/question_snapshot/question_helpers.py | Question normalization helpers |
| tools/question_snapshot/DATA_CONTRACT.md | Authoritative source data contract |
| edge/migrations/0001_content_schema.sql | Legacy question/content schema |
| edge/migrations-admin/ | Legacy authoring and administration schema |
| edge/migrations-learner/ | Legacy identity and learner synchronization schema |
| docs/sync_contract.md and docs/content-delta-sync.md | Synchronization semantics |

## Migration rules

1. Keep question identity independent of language. English and French translations must reference one durable question ID.
2. Preserve source authority, taxonomy authority, and collection authority from the Algiers identity registry.
3. Preserve source-key uniqueness and the reviewed later-input-wins rule only for the ordered Algiers input pair.
4. Keep category/subcategory provenance and exam occurrences; do not infer provenance from labels or filenames.
5. Quarantine malformed questions and incomplete clinical cases; never invent medical answers.
6. Keep learner content-pack synchronization separate from learner progress synchronization.
7. Do not import legacy secrets, .env files, signing keys, Firebase service credentials, Cloudflare .dev.vars, or Android keystore material.
8. Do not run the legacy importer against production or overwrite published content during migration.

## Current schema coverage

The first Laravel migration establishes categories, category translations, subcategories, subcategory translations, questions, question translations, answer options, option translations, question explanations, and learner question reports. The second migration adds clinical-case grouping and translations, ordered case membership, exam occurrences, tags, media attachments, SAQ grading contracts and accepted answers, import/source/issue audit records, and content publication manifests. Lookup codes are retained as explicit text fields for now; canonical lookup tables and foreign-key enforcement for those codes are a follow-up before production import.

Before importing the complete Algiers corpus, additional migrations are still required for clinical cases and case ordering, exam sources/families/session kinds/institutions and occurrences, tags, media and attachments, SAQ grading contracts, imported statistics, source-quiz collections, FTS/search indexes, content revisions, and publication manifests.

The old SQL migrations are reference material, not a single migration batch to replay unchanged. They were split across distinct Cloudflare databases and contain deployment-specific concerns. Translate and test each domain against Laravel Rust's SQLite migration runner.

## Next implementation sequence

1. Complete the normalized content schema and database constraints, including canonical lookup tables and FTS/search parity.
2. Port the source identity and normalization rules into a Rust import tool.
3. Build a deterministic Algiers JSON import with dry-run, validation report, transaction batches, and repeatable input order.
4. Verify counts, foreign keys, FTS/search parity, source-key uniqueness, bilingual linkage, and pack checksums.
5. Add authenticated administration, question review/publication, and user report triage.
6. Implement versioned content delta sync and separate learner-progress sync APIs.