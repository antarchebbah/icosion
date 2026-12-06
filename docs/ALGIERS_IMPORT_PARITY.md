# Algiers importer parity: implementation gate

**Status:** design/audit only; no database writes are permitted from this preflight.
**Reference implementation:** `question_snapshot/import_questions_db_to_flutter.py`
**Implementation target:** `main`

## Verified source contract

- Source identity authority in Python `ContentIdentityRegistry`: `icosion-legacy-algiers`.
- Identity epoch: 2. Question identity is UUIDv5 under the content-identity-v2 question namespace, over the compact JSON array `[authority, external_id]`.
- Python question revision algorithm: `question-revision-v3`.
- Python clinical-case revision algorithm: `clinical-case-revision-v1`.
- Duplicate winner selection under `later-input-wins` is by caller-supplied input order and row order. `updatedAt` is evidence only; it never selects the winner.
- Python's revision payload compaction recursively removes null object members and null array entries, NFC-normalizes strings, sorts object keys, and preserves array order.
- If the selected winner is quarantined, Python records the quarantined winner and any independently valid earlier candidates as evidence. It does **not** silently promote an earlier candidate to the canonical row.

## Current Rust gaps confirmed on main

1. `question::importer::import_documents` collapses occurrences before validation. It compares raw JSON after removing only top-level `selectedSuggestionId`; Python performs identity selection and candidate/quarantine analysis over the complete occurrence set.
2. Rust importer keys duplicates by the canonical external ID string, while persistence currently creates question IDs with `stable_taxonomy_id("icosion-question-source", ...)`. That is not Python's identity-epoch-2 question UUID scheme.
3. `question_import_pipeline` resolves reviewed taxonomy only after deduplication. It does not retain the full occurrence set for per-candidate taxonomy/revision evidence.
4. `answers::normalize_answer_contract` exists, but it is not yet a proven byte/behavior-compatible port of Python's answer contract and quarantine rules. In particular, the Rust normalizer's `type` then `Type` lookup must be checked for empty-primary fallback, and its SCQ reclassification, combination, SAQ, and option extraction behavior needs fixture parity.
5. `clinical_case::resolve_clinical_case_identities` has useful durable-key/vignette matching, but the complete Python registry behavior (including approved temporary IDs/aliases), clinical-case cascade quarantine, declared-count consistency, and title/vignette checks are not yet wired into the import preflight.
6. `question_revision::question_revision_hash` and `revision::revision_hash` provide reusable primitives, but the import pipeline does not currently assemble and compare Python's canonical question revision candidates.
7. `question_import_prepare` previously reported taxonomy readiness only. A taxonomy-only report is not a content-quality or Python-parity approval.

## Observed clinical-case regression fixture: question 216258

The verified Algiers source rows expose a concrete winner-selection/case-membership conflict:

- In `algiers_quizzes1.json`, rows 3430–3433 contain questions `216258`–`216261`. All four declare `masterId = Cas = 216258`, `isCaseGroupQuestion = true`, and `casClinik = 1/4` through `4/4`; all carry the shared `casContent` vignette.
- In `algiers_quizzes2.json`, row 50820 repeats question `216258` as a flattened standalone question. It has no `masterId`, `Cas`, `casClinik`, `isCaseGroupQuestion`, or `casContent`; its `text` contains the vignette and it has a different option representation.
- Under the documented `later-input-wins` policy, the later standalone row is the canonical question candidate for `216258`. The other three canonical questions still reference case key `216258` and retain declared positions `2/4`, `3/4`, and `4/4`.

The resulting case has a declared child count of four but only three canonical child questions. The legacy Python database integrity checks explicitly reject clinical cases whose `declared_questions_count` differs from their actual child count. Rust must detect this as a clinical-case membership/cascade blocker during read-only preflight, before persistence; it must not silently promote the earlier `216258` occurrence, infer that the flattened standalone row belongs to the case merely because its text resembles the vignette, or discard the three remaining source memberships.

**Required fixture expectation:** with these two source documents in this order and `later-input-wins`, both implementations must retain all five source occurrences for audit, select the second-file standalone occurrence as the question winner for `216258`, preserve the three other question identities, report the four-member case as incomplete (declared 4 / actual 3), and mark the import blocked. The fixture must also prove that changing input order changes the winner only according to the explicit order policy, not timestamps.

## Required implementation sequence

1. **Occurrence ledger:** parse every source occurrence and retain source path, input index, row index, external ID, canonical question UUID, and untouched payload. Do not deduplicate at parse time.
2. **Registry identity:** load/validate the same identity registry semantics as Python. Keep source authority, identity epoch, namespace, aliases, and algorithm values explicit in the report.
3. **Candidate normalization:** run answer normalization, question-text checks, provenance checks, taxonomy placement, source-quiz/exam-occurrence checks, clinical-case identity and case-level validation for every occurrence.
4. **Winner analysis:** group by Python-compatible question UUID; choose the final occurrence by `(input_index, row_index)` for `later-input-wins`. Preserve Python's quarantine behavior and record prior candidates without promoting them.
5. **Revision analysis:** assemble the exact Python `question-revision-v3` projection for each candidate that can be hashed; compare revision hashes and metadata projections; report conflicts and duplicate revision ownership.
6. **Report:** separate identity errors, duplicate policy conflicts, content quarantine, taxonomy quarantine, clinical-case cascade quarantine, revision errors, and previously-valid-but-superseded candidates. The top-level status must be blocked if any blocking class is non-empty.
7. **Parity fixtures:** run Python and Rust against the same compact fixtures and compare canonical IDs, candidate winners, quarantine reasons, revision hashes, taxonomy placement, clinical-case IDs, and audit counts.
8. **Full corpus gate:** only after fixture parity, run the 68,933 Algiers source occurrences read-only. Review the complete report before invoking any persistence function.

## Safety rules

- Never use timestamps to override publisher input order.
- Never merge clinical cases solely because their vignette text matches when distinct durable IDs exist.
- Never drop a source occurrence before candidate validation and audit evidence are captured.
- Never treat taxonomy resolution success as full import readiness.
- Never persist while identity, duplicate-policy, answer, provenance, exam-occurrence, clinical-case, or revision checks are unresolved.
- Do not merge importer parity implementation (occurrence ledger, winner analysis, or persistence wiring) into production workflow until fixture tests and full-corpus parity pass. Documentation and report-clarity safeguards may be committed independently.
