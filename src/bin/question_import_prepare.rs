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
    let mut quarantine_incomplete_cases = false;
    let mut paths = Vec::new();

    for arg in args {
        if arg == "--later-input-wins" {
            policy = DuplicatePolicy::LaterInputWins;
        } else if arg == "--incomplete-cases" {
            quarantine_incomplete_cases = true;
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
    let clinical_case_audit =
        build_clinical_case_audit(&ledger.occurrences, &prepared.batch);
    let clinical_case_blocked = clinical_case_audit["blockingIssueCount"]
        .as_u64()
        .unwrap_or_default()
        > 0;
    let quarantine_plan = quarantine_incomplete_cases.then(|| {
        build_clinical_case_quarantine_plan(
            &clinical_case_audit,
            &prepared.batch,
            &prepared.resolution,
        )
    });

    let output = json!({
        "status": if clinical_case_blocked && quarantine_incomplete_cases {
            "partial_import_plan_ready_not_import_approved"
        } else if clinical_case_blocked {
            "blocked_clinical_case_membership"
        } else if quarantined == 0 {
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
        "clinicalCaseAudit": clinical_case_audit,
        "clinicalCaseQuarantinePlan": quarantine_plan,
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
fn build_revision_audit(occurrences: &[QuestionOccurrence], batch: &QuestionImportBatch) -> Value {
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
                changed_top_level_fields(&history[index - 1].payload, &occurrence.payload)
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

/// Audit clinical-case membership using the selected question winners. This is
/// deliberately a blocking read-only preflight check: source occurrences remain
/// in the ledger, but only the selected winner contributes canonical membership.
fn build_clinical_case_audit(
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

    let mut grouped: BTreeMap<String, Vec<Value>> = BTreeMap::new();
    for occurrence in occurrences {
        if !winners.contains(&(
            occurrence.external_id.as_str(),
            occurrence.source_path.as_str(),
            occurrence.row_index,
        )) {
            continue;
        }
        let case_key = if has_malformed_case_key(&occurrence.payload) {
            let identity = format!(
                "{}:{}:{}",
                occurrence.source_path, occurrence.row_index, occurrence.external_id
            );
            let digest = Sha256::digest(identity.as_bytes());
            let suffix = digest.iter().map(|byte| format!("{byte:02x}")).collect::<String>();
            format!("invalid-source-case-key:{suffix}")
        } else if let Some(case_key) = raw_case_key(&occurrence.payload) {
            case_key
        } else {
            continue;
        };
        let (position, declared_total) = parse_case_position(
            occurrence.payload.get("casClinik").and_then(Value::as_str),
        );
        grouped.entry(case_key).or_default().push(json!({
            "questionId": occurrence.external_id,
            "sourcePath": occurrence.source_path,
            "rowIndex": occurrence.row_index,
            "casePosition": occurrence.payload.get("casClinik"),
            "parsedPosition": position,
            "declaredTotal": declared_total
        }));
    }

    let mut cases = Vec::new();
    let mut issues = Vec::new();
    for (case_key, members) in grouped {
        let declared: BTreeSet<u32> = members
            .iter()
            .filter_map(|member| member["declaredTotal"].as_u64().map(|value| value as u32))
            .collect();
        let declared_counts: Vec<u32> = declared.iter().copied().collect();
        let actual_count = members.len();
        let mut case_issues = Vec::new();
        if case_key.starts_with("invalid-source-case-key:") {
            case_issues.push("invalid_case_key_format");
        }
        if declared.len() > 1 {
            case_issues.push("conflicting_declared_question_counts");
        }
        if declared.iter().any(|count| *count as usize != actual_count) {
            case_issues.push("declared_question_count_mismatch");
        }
        if !case_issues.is_empty() {
            issues.push(json!({
                "caseKey": case_key,
                "actualMemberCount": actual_count,
                "declaredQuestionCounts": declared_counts,
                "issueCodes": case_issues
            }));
        }
        cases.push(json!({
            "caseKey": case_key,
            "actualMemberCount": actual_count,
            "declaredQuestionCounts": declared_counts,
            "members": members
        }));
    }

    json!({
        "scope": "selected_question_winners",
        "casesChecked": cases.len(),
        "blockingIssueCount": issues.len(),
        "blockingIssues": issues,
        "cases": cases
    })
}

/// Match the source's explicit clinical-case key precedence. Blank values are
/// absent, so a later flattened standalone row does not inherit an earlier key.
fn raw_case_key(row: &Value) -> Option<String> {
    explicit_case_key_value(row).and_then(|text| {
        if text.contains('<') || text.contains('>') || text.len() > 256 {
            None
        } else {
            Some(text)
        }
    })
}

/// A case key must be a compact identifier, not an embedded vignette or HTML.
fn has_malformed_case_key(row: &Value) -> bool {
    explicit_case_key_value(row)
        .is_some_and(|text| text.contains('<') || text.contains('>') || text.len() > 256)
}

fn explicit_case_key_value(row: &Value) -> Option<String> {
    ["masterId", "masterID", "clinicalCaseSourceKey", "clinical_case_source_key", "Cas", "cas"]
        .iter()
        .find_map(|key| {
            let value = row.get(*key)?;
            let text = match value {
                Value::String(value) => value.replace('\0', "").trim().to_owned(),
                Value::Number(value) => value.to_string(),
                _ => return None,
            };
            (!text.is_empty()).then_some(text)
        })
}

/// Build a non-persistent partial-import plan. Every selected winner belonging
/// to a blocking case is quarantined as a unit; taxonomy failures remain separate.
fn build_clinical_case_quarantine_plan(
    audit: &Value,
    batch: &QuestionImportBatch,
    resolution: &icosion::domain::taxonomy_resolution::TaxonomyResolutionBatch,
) -> Value {
    let blocked_keys: BTreeSet<String> = audit["blockingIssues"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|issue| issue["caseKey"].as_str().map(str::to_owned))
        .collect();

    let mut quarantined: BTreeMap<String, Value> = BTreeMap::new();
    for case in audit["cases"].as_array().into_iter().flatten() {
        let Some(case_key) = case["caseKey"].as_str() else {
            continue;
        };
        if !blocked_keys.contains(case_key) {
            continue;
        }
        let issue_codes = audit["blockingIssues"]
            .as_array()
            .into_iter()
            .flatten()
            .find(|issue| issue["caseKey"].as_str() == Some(case_key))
            .and_then(|issue| issue["issueCodes"].as_array())
            .cloned()
            .unwrap_or_default();
        for member in case["members"].as_array().into_iter().flatten() {
            let Some(question_id) = member["questionId"].as_str() else {
                continue;
            };
            quarantined.entry(question_id.to_owned()).or_insert_with(|| json!({
                "questionId": question_id,
                "sourcePath": member["sourcePath"],
                "rowIndex": member["rowIndex"],
                "caseKey": case_key,
                "issueCodes": issue_codes
            }));
        }
    }

    let quarantined_ids: BTreeSet<&str> =
        quarantined.keys().map(String::as_str).collect();
    let remaining_after_case_quarantine =
        batch.questions.len().saturating_sub(quarantined.len());
    let taxonomy_ready_remaining = batch
        .questions
        .iter()
        .enumerate()
        .filter(|(index, question)| {
            !quarantined_ids.contains(question.source_id.as_str())
                && resolution
                    .placements
                    .get(*index)
                    .is_some_and(Option::is_some)
        })
        .count();
    let source_occurrences_preserved = batch
        .inputs
        .iter()
        .map(|input| input.row_count)
        .sum::<usize>();

    json!({
        "mode": "quarantine_entire_incomplete_case",
        "persistentWritesPerformed": false,
        "sourceOccurrencesPreserved": source_occurrences_preserved,
        "selectedQuestionWinners": batch.questions.len(),
        "quarantinedClinicalCases": blocked_keys.len(),
        "quarantinedQuestions": quarantined.len(),
        "remainingAfterClinicalCaseQuarantine": remaining_after_case_quarantine,
        "taxonomyReadyRemainingQuestions": taxonomy_ready_remaining,
        "quarantinedQuestionDetails": quarantined.into_values().collect::<Vec<_>>()
    })
}

/// Parse the one-based source position and declared group size from labels
/// such as "1/4", "Question 2 / 4", or "Q 3 / 5".
fn parse_case_position(label: Option<&str>) -> (Option<u32>, Option<u32>) {
    let Some(label) = label else {
        return (None, None);
    };
    let bytes = label.as_bytes();
    for slash in 0..bytes.len() {
        if bytes[slash] != b'/' {
            continue;
        }
        let mut position_start = slash;
        while position_start > 0 && bytes[position_start - 1].is_ascii_whitespace() {
            position_start -= 1;
        }
        let position_end = position_start;
        while position_start > 0 && bytes[position_start - 1].is_ascii_digit() {
            position_start -= 1;
        }
        let position = (position_start < position_end)
            .then(|| label[position_start..position_end].parse::<u32>().ok())
            .flatten();
        let mut total_start = slash + 1;
        while total_start < bytes.len() && bytes[total_start].is_ascii_whitespace() {
            total_start += 1;
        }
        let mut total_end = total_start;
        while total_end < bytes.len() && bytes[total_end].is_ascii_digit() {
            total_end += 1;
        }
        let total = (total_start < total_end)
            .then(|| label[total_start..total_end].parse::<u32>().ok())
            .flatten()
            .filter(|value| *value > 0);
        return (position, total);
    }
    (None, None)
}

#[cfg(test)]
mod clinical_case_audit_tests {
    use super::{
        build_clinical_case_audit, build_clinical_case_quarantine_plan, has_malformed_case_key,
        raw_case_key,
    };
    use icosion::domain::question::{
        models::{ImportedQuestion, InputFileSummary, QuestionImportBatch},
        occurrence::QuestionOccurrence,
    };
    use icosion::domain::taxonomy_resolution::TaxonomyResolutionBatch;
    use serde_json::json;

    fn occurrence(path: &str, row: usize, id: &str, payload: serde_json::Value) -> QuestionOccurrence {
        QuestionOccurrence {
            source_path: path.to_owned(),
            input_index: if path == "first.json" { 0 } else { 1 },
            row_index: row,
            external_id: id.to_owned(),
            question_identity: format!("identity-{id}"),
            payload,
        }
    }

    fn batch_with_winners(winners: &[(&str, &str, usize)]) -> QuestionImportBatch {
        QuestionImportBatch {
            questions: winners.iter().map(|(id, path, row)| ImportedQuestion {
                source_id: (*id).to_owned(),
                source_path: (*path).to_owned(),
                row_index: *row,
                payload: json!({"id": id}),
            }).collect(),
            inputs: vec![
                InputFileSummary { source_path: "first.json".into(), row_count: 4, sha256: String::new() },
                InputFileSummary { source_path: "second.json".into(), row_count: 1, sha256: String::new() },
            ],
            duplicate_count: 0,
            overridden_count: 1,
        }
    }

    #[test]
    fn flattened_later_winner_blocks_incomplete_four_question_case() {
        let occurrences = vec![
            occurrence("first.json", 0, "216258", json!({"id":"216258","masterId":"216258","Cas":"216258","casClinik":"1/4","casContent":"vignette"})),
            occurrence("first.json", 1, "216259", json!({"id":"216259","masterId":"216258","Cas":"216258","casClinik":"2/4","casContent":"vignette"})),
            occurrence("first.json", 2, "216260", json!({"id":"216260","masterId":"216258","Cas":"216258","casClinik":"3/4","casContent":"vignette"})),
            occurrence("first.json", 3, "216261", json!({"id":"216261","masterId":"216258","Cas":"216258","casClinik":"4/4","casContent":"vignette"})),
            occurrence("second.json", 0, "216258", json!({"id":"216258","text":"vignette RJ","Cas":"","masterId":"","casClinik":""})),
        ];
        let batch = batch_with_winners(&[
            ("216258", "second.json", 0),
            ("216259", "first.json", 1),
            ("216260", "first.json", 2),
            ("216261", "first.json", 3),
        ]);

        let audit = build_clinical_case_audit(&occurrences, &batch);
        assert_eq!(audit["blockingIssueCount"], 1);
        assert_eq!(audit["blockingIssues"][0]["actualMemberCount"], 3);
        assert_eq!(audit["blockingIssues"][0]["declaredQuestionCounts"][0], 4);
        assert_eq!(audit["cases"][0]["members"].as_array().unwrap().len(), 3);

        let resolution = TaxonomyResolutionBatch {
            placements: vec![None; batch.questions.len()],
            diagnostics: vec![],
        };
        let plan = build_clinical_case_quarantine_plan(&audit, &batch, &resolution);
        assert_eq!(plan["persistentWritesPerformed"], false);
        assert_eq!(plan["quarantinedClinicalCases"], 1);
        assert_eq!(plan["quarantinedQuestions"], 3);
        assert_eq!(plan["remainingAfterClinicalCaseQuarantine"], 1);
    }

    #[test]
    fn malformed_html_case_key_is_not_used_as_an_identifier() {
        let row = json!({
            "masterId": "",
            "Cas": "<p><strong>Clinical vignette</strong></p>"
        });
        assert!(has_malformed_case_key(&row));
        assert_eq!(raw_case_key(&row), None);
    }

    #[test]
    fn complete_case_with_four_winning_members_is_not_blocked() {
        let occurrences = vec![
            occurrence("first.json", 0, "q1", json!({"id":"q1","masterId":"case-1","casClinik":"1/2"})),
            occurrence("first.json", 1, "q2", json!({"id":"q2","masterId":"case-1","casClinik":"2/2"})),
        ];
        let batch = batch_with_winners(&[("q1","first.json",0),("q2","first.json",1)]);
        let audit = build_clinical_case_audit(&occurrences, &batch);
        assert_eq!(audit["blockingIssueCount"], 0);
    }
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
        "Usage: cargo run --bin question_import_prepare -- [--later-input-wins] [--incomplete-cases] <source.json> [<source.json> ...]\nPrepares an Algiers import and reports taxonomy and clinical-case review findings.\n--incomplete-cases creates a non-persistent plan that quarantines every member of blocked cases.\nIncludes a payload-free revision history for repeated question IDs.\nThis command is read-only; it does not write to the application database."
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
