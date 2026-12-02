# Rust question architecture consolidation

Status: integration workspace established; no feature branch has been merged.

## Source branches

- `feat/rust-question-domain-model`: source for durable question identities, answer contracts, revisions, and clinical-case behavior.
- `feature/rust-question-compiler`: source for import, normalization, SQLite persistence, and validation.
- `main`: stable baseline and production reference.
- `integration/rust-question-unified`: temporary reconciliation target.

## Non-negotiable constraints

1. Keep both source branches intact until consolidation and parity are verified.
2. Use one `src/domain/question/` module tree. Do not retain competing `question.rs` and `question/` module definitions.
3. Preserve the compiler's import/normalization/schema/validation behavior.
4. Preserve stable identities, answer contracts, revision handling, and clinical-case logic from the domain model.
5. Keep the existing Python compiler as the behavioral reference until the complete Algiers corpus passes parity.
6. Do not change production ingestion or delete source branches before parity and CI pass.

## Immediate work

- Repair the domain-model branch's invalid character literals in `src/domain/clinical_case.rs`.
- Apply rustfmt-compatible formatting to `src/bin/question_parity.rs`.
- Re-run Rust Quality; formatting must pass before tests and Clippy can execute.
- Inventory both branch trees and dependency versions before porting files into this branch.
- Reconcile SQLx and hashing dependency versions deliberately; do not accept lockfile churn as architectural resolution.

## Acceptance gates

- `cargo fmt --all -- --check`
- `cargo test --workspace`
- `cargo clippy --workspace --all-targets -- -D warnings`
- Full source-corpus comparison against Python, including counts, stable IDs, answer contracts, clinical-case grouping, taxonomy, exam parsing, manifests, and quality reports.

The integration branch is not ready to merge into `main` until every gate passes.
