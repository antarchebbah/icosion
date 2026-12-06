use std::{
    collections::{BTreeMap, BTreeSet, HashSet},
    env, fs,
    process::ExitCode,
};

use icosion::domain::{
    question::{
        models::{DuplicatePolicy, QuestionImportBatch},
        occurrence::{
            ALGIERS_SOURCE_IDENTITY_AUTHORITY, QuestionOccurrence, build_occurrence_ledger,
        },
    },
    question_import_pipeline::prepare_algiers_question_import,
};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(error) => {
            eprintln!("question_import_prepare: {error}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn std::error::Error>> {
    let args = env::args().skip(1);
    let mut policy = DuplicatePolicy::RejectConflictingRevisions;
    let mut paths = Vec::new();

    for arg in args {
        if arg == "--later-input-wins" {
            policy = DuplicatePolicy::LaterInputWins;
        } else if arg == "--help" || arg == "-h" {
            print_usage();
            return Ok(());
        } else if arg.starts_with('-') {
            return Err(format!("unknown option: {arg}").into());
        } else {
            paths.push(arg);
        }
    }

    if paths.is_empty() {
        print_usage();
        return Err("at least one source JSON file is required".into());
    }

    let documents = paths
        .iter()
        .map(|path| Ok((path.clone(), fs::read_to_string(path)?)))
        .collect::<Result<Vec<_>, std::io::Error>>()?;

    let ledger = build_occurrence_ledger(&documents, ALGIERS_SOURCE_IDENTITY_AUTHORITY)?;
    let prepared = prepare_algiers_question_import(&documents, policy)?;
    let resolved = prepared
        .resolution
        .placements
        .iter()
        .filter(|placement| placement.is_some())
        .count();
    let quarantined = prepared.resolution.placements.len() - resolved;
    let revision_audit = build_revision_audit(&ledger.occurrences, &prepared.batch);

    let output = json!({
        "status": if quarantined == 0 {
            "taxonomy_ready_not_import_approved"
        } else {
            "review_required"
        },
        "approvalScope": "taxonomy-only; this report does not establish Python content-quality, provenance, exam-occurrence, clinical-case cascade, or revision parity",
        "taxonomyAuthority": "algiers-medical-curriculum",
        "sourceIdentityAuthority": "icosion-legacy-algiers",
        "identityEpoch": 2,
        "questionRevisionAlgorithm": "question-revision-v3",
        "inputHash": prepared.input_hash,
        "duplicatePolicy": match policy {
            DuplicatePolicy::RejectConflictingRevisions => "reject-conflicting-revisions",
            DuplicatePolicy::LaterInputWins => "later-input-wins",
        },
        "sourceFiles": prepared.batch.inputs.iter().map(|input| json!({
            "sourcePath": input.source_path,
            "rowCount": input.row_count,
            "sha256": input.sha256
        })).collect::<Vec<_>>(),
        "totalSourceRows": ledger.occurrences.len(),
        "occurrenceLedger": {
            "preservedOccurrences": ledger.occurrences.len(),
            "uniqueQuestionIdentities": ledger.unique_question_identities,
            "repeatedOccurrences": ledger.repeated_occurrences,
            "sourceIdentityAuthority": ALGIERS_SOURCE_IDENTITY_AUTHORITY
        },
        "uniqueQuestions": prepared.batch.questions.len(),
        "duplicatesIgnored": prepared.batch.duplicate_count,
        "revisionsOverridden": prepared.batch.overridden_count,
        "taxonomyResolved": resolved,
        "taxonomyQuarantined": quarantined,
        "revisionAudit": revision_audit,
        "diagnostics": prepared.resolution.diagnostics.iter().map(|item| json!({
            "sourcePath": item.source_path,
            "rowIndex": item.row_index,
            "code": item.code,
            "message": item.message,
            "categorySourceId": item.category_source_id,
            "categoryLabel": item.category_label,
            "subcategorySourceId": item.subcategory_source_id,
            "subcategoryLabel": item.subcategory_label
        })).collect::<Vec<_>>()
    });

    println!("{}", serde_json::to_string_pretty(&output)?);
    Ok(())
}

/// Produce a payload-free revision history for every identity with repeated
/// occurrences. Payload hashes and changed top-level fields make the report
/// auditable without copying question text, answers, or explanations into it.
fn build_revision_audit(
    occurrences: &[QuestionOccurrence],
    batch: &QuestionImportBatch,
) -> Value {
    let winners: HashSet<(&str, &str, usize)> = batch
        .questions
        .iter()
        .map(|question| {
            (
                question.source_id.as_str(),
                question.source_path.as_str(),
                question.row_index,
            )
        })
        .collect();

    let mut grouped: BTreeMap<&str, Vec<&QuestionOccurrence>> = BTreeMap::new();
    for occurrence in occurrences {
        grouped
            .entry(occurrence.external_id.as_str())
            .or_default()
            .push(occurrence);
    }

    let mut groups = Vec::new();
    let mut identical_repeats = 0usize;
    let mut content_revisions = 0usize;

    for (external_id, history) in grouped {
        if history.len() < 2 {
            continue;
        }

        let mut entries = Vec::with_capacity(history.len());
        for (index, occurrence) in history.iter().enumerate() {
            let changed_fields = if index == 0 {
                Vec::new()
            } else {
                changed_top_level_fields(
                    &history[index - 1].payload,
                    &occurrence.payload,
                )
            };

            let transition = if index == 0 {
                "first_occurrence"
            } else if changed_fields.is_empty() {
                identical_repeats += 1;
                "identical_repeat"
            } else {
                content_revisions += 1;
                "content_revision"
            };

            let serialized = serde_json::to_vec(&occurrence.payload)
                .expect("serializing a serde_json::Value cannot fail");
            let payload_sha256 = Sha256::digest(serialized)
                .iter()
                .map(|byte| format!("{byte:02x}"))
                .collect::<String>();

            entries.push(json!({
                "inputIndex": occurrence.input_index,
                "sourcePath": occurrence.source_path,
                "rowIndex": occurrence.row_index,
                "payloadSha256": payload_sha256,
                "transition": transition,
                "changedFieldsFromPrevious": changed_fields,
                "winner": winners.contains(&(
                    external_id,
                    occurrence.source_path.as_str(),
                    occurrence.row_index
                ))
            }));
        }

        groups.push(json!({
            "externalId": external_id,
            "questionIdentity": history[0].question_identity,
            "occurrenceCount": history.len(),
            "history": entries
        }));
    }

    json!({
        "scope": "repeated_question_identities_only",
        "payloadsIncluded": false,
        "repeatedQuestionIds": groups.len(),
        "identicalRepeatTransitions": identical_repeats,
        "contentRevisionTransitions": content_revisions,
        "groups": groups
    })
}

/// Match importer equality semantics: compare the complete JSON value while
/// ignoring only selectedSuggestionId, which is learner-local transient state.
fn changed_top_level_fields(previous: &Value, current: &Value) -> Vec<String> {
    let (Some(previous), Some(current)) = (previous.as_object(), current.as_object()) else {
        return if previous == current {
            Vec::new()
        } else {
            vec!["$".to_owned()]
        };
    };

    let fields: BTreeSet<&str> = previous
        .keys()
        .chain(current.keys())
        .map(String::as_str)
        .filter(|field| *field != "selectedSuggestionId")
        .collect();

    fields
        .into_iter()
        .filter(|field| previous.get(*field) != current.get(*field))
        .map(str::to_owned)
        .collect()
}

fn print_usage() {
    eprintln!(
        "Usage: cargo run --bin question_import_prepare -- [--later-input-wins] <source.json> [<source.json> ...]\nPrepares an Algiers import and reports taxonomy rows requiring review.\nIncludes a payload-free revision history for repeated question IDs.\nThis command is read-only; it does not write to the application database."
    );
}

#[cfg(test)]
mod tests {
    use super::changed_top_level_fields;
    use serde_json::json;

    #[test]
    fn revision_diff_ignores_only_learner_selection_state() {
        let previous = json!({
            "id": "q1",
            "text": "Question",
            "selectedSuggestionId": null
        });
        let current = json!({
            "id": "q1",
            "text": "Question",
            "selectedSuggestionId": ["local-choice"]
        });

        assert!(changed_top_level_fields(&previous, &current).is_empty());
    }

    #[test]
    fn revision_diff_reports_added_removed_and_changed_top_level_fields() {
        let previous = json!({
            "id": "q1",
            "text": "Old",
            "obsolete": true
        });
        let current = json!({
            "id": "q1",
            "text": "Corrected",
            "explanation": "Added"
        });

        assert_eq!(
            changed_top_level_fields(&previous, &current),
            vec!["explanation", "obsolete", "text"]
        );
    }
}
