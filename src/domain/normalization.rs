use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::domain::question::{
    ResponseType, SourceSnapshot, clinical_case_identity, question_identity,
};

/// Safe preflight record produced before content fields are normalized.
/// It deliberately has no revision hash and cannot be persisted as content.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SourceQuestionCandidate {
    pub question_source_key: String,
    pub external_question_id: String,
    pub collection_source_id: String,
    pub collection_name: String,
    pub source_ordinal: u32,
    pub response_type: Option<ResponseType>,
    pub language: Option<String>,
    pub clinical_case_source_key: Option<String>,
    pub case_position: Option<u32>,
    pub raw_question: Value,
    pub status: CandidateStatus,
    pub issues: Vec<String>,
}

#[derive(Debug, Clone, Copy, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum CandidateStatus {
    ReadyForFieldNormalization,
    Quarantined,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct CandidateAudit {
    pub total_occurrences: usize,
    pub unique_question_identities: usize,
    pub repeated_question_identities: usize,
    pub clinical_case_occurrences: usize,
    pub ready_for_field_normalization: usize,
    pub quarantined: usize,
    pub by_response_type: BTreeMap<String, usize>,
    pub by_issue: BTreeMap<String, usize>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CandidateBatch {
    pub candidates: Vec<SourceQuestionCandidate>,
    pub audit: CandidateAudit,
}

/// Build an identity/provenance-preserving preflight batch. This is intentionally
/// not the Python compiler replacement: it does not calculate revisions, resolve
/// taxonomy, parse answers, or apply registry aliases.
pub fn prepare_candidates(
    snapshot: &SourceSnapshot,
    source_authority: &str,
) -> Result<CandidateBatch, String> {
    let mut candidates = Vec::with_capacity(snapshot.question_count());
    let mut identity_occurrences = BTreeMap::<String, usize>::new();
    let mut by_response_type = BTreeMap::<String, usize>::new();
    let mut by_issue = BTreeMap::<String, usize>::new();
    let mut clinical_case_occurrences = 0usize;
    let mut ready = 0usize;
    let mut quarantined = 0usize;

    for (collection, ordinal, question) in snapshot.question_occurrences() {
        let identity = question_identity(source_authority, &question.id)?;
        let identity_string = identity.to_string();
        *identity_occurrences
            .entry(identity_string.clone())
            .or_default() += 1;

        let external_question_id = match &question.id {
            Value::String(value) => value.clone(),
            other => other.to_string(),
        };
        let response_type = question
            .source_type
            .as_deref()
            .and_then(ResponseType::from_source);
        let mut issues = Vec::new();

        if question
            .text
            .as_ref()
            .is_none_or(|value| value.as_str().is_none_or(|text| text.trim().is_empty()))
        {
            issues.push("missing_or_non_string_question_text".to_owned());
        }
        if response_type.is_none() {
            issues.push("missing_or_unsupported_response_type".to_owned());
        }

        let case_identity = question
            .clinical_case_source_id()
            .map(|external_id| clinical_case_identity(source_authority, external_id))
            .transpose()?;
        if question.is_clinical_case_member() {
            clinical_case_occurrences += 1;
            if case_identity.is_none() {
                issues.push("clinical_case_member_without_explicit_case_id".to_owned());
            }
        }

        if let Some(kind) = response_type {
            *by_response_type
                .entry(kind.as_code().to_owned())
                .or_default() += 1;
        }
        for issue in &issues {
            *by_issue.entry(issue.clone()).or_default() += 1;
        }

        let status = if issues.is_empty() {
            ready += 1;
            CandidateStatus::ReadyForFieldNormalization
        } else {
            quarantined += 1;
            CandidateStatus::Quarantined
        };

        let raw_question = serde_json::to_value(question)
            .map_err(|error| format!("could not preserve source question: {error}"))?;

        candidates.push(SourceQuestionCandidate {
            question_source_key: identity_string,
            external_question_id,
            collection_source_id: collection.id.to_string().trim_matches('"').to_owned(),
            collection_name: collection.name.clone(),
            source_ordinal: u32::try_from(ordinal)
                .map_err(|_| "source question ordinal exceeds u32".to_owned())?,
            response_type,
            language: question.language.clone(),
            clinical_case_source_key: case_identity.map(|id| id.to_string()),
            case_position: question
                .parsed_case_position()
                .map(|position| position.position),
            raw_question,
            status,
            issues,
        });
    }

    let repeated_question_identities = identity_occurrences
        .values()
        .filter(|count| **count > 1)
        .count();

    Ok(CandidateBatch {
        audit: CandidateAudit {
            total_occurrences: candidates.len(),
            unique_question_identities: identity_occurrences.len(),
            repeated_question_identities,
            clinical_case_occurrences,
            ready_for_field_normalization: ready,
            quarantined,
            by_response_type,
            by_issue,
        },
        candidates,
    })
}

#[cfg(test)]
mod tests {
    use super::{CandidateStatus, prepare_candidates};
    use crate::domain::question::SourceSnapshot;
    use serde_json::json;

    #[test]
    fn preserves_duplicate_occurrences_and_quarantines_unknown_types() {
        let source = json!([
            {
                "id": "collection-a",
                "name": "A",
                "data": {"questions": [
                    {"id": "same-id", "type": "QCS", "text": "Question", "language": "fr"},
                    {"id": "unknown-type", "type": "builder-only", "text": "Question"}
                ]}
            },
            {
                "id": "collection-b",
                "name": "B",
                "data": {"questions": [
                    {"id": "same-id", "type": "QCS", "text": "Question", "language": "fr"}
                ]}
            }
        ]);
        let snapshot = SourceSnapshot::parse(&source.to_string()).unwrap();
        let batch = prepare_candidates(&snapshot, "icosion-legacy-algiers").unwrap();

        assert_eq!(batch.audit.total_occurrences, 3);
        assert_eq!(batch.audit.unique_question_identities, 2);
        assert_eq!(batch.audit.repeated_question_identities, 1);
        assert_eq!(batch.audit.ready_for_field_normalization, 2);
        assert_eq!(batch.audit.quarantined, 1);
        assert_eq!(batch.candidates[1].status, CandidateStatus::Quarantined);
        assert_eq!(batch.candidates[0].collection_name, "A");
        assert_eq!(batch.candidates[2].collection_name, "B");
        assert_eq!(
            batch.candidates[0].question_source_key,
            batch.candidates[2].question_source_key
        );
    }
}
