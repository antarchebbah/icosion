//! Lossless source-occurrence ledger for importer preflight.
//!
//! Every extracted question row is retained in caller-supplied file order,
//! including repeated identities. This layer intentionally performs no
//! winner selection, content validation, quarantine, or persistence.

use std::collections::BTreeSet;

use serde_json::Value;
use sha2::{Digest, Sha256};

use super::{
    identity::{question_source_id, question_uuid},
    models::{ImportError, InputFileSummary},
    normalize::extract_question_rows,
};

pub const ALGIERS_SOURCE_IDENTITY_AUTHORITY: &str = "icosion-legacy-algiers";

#[derive(Debug, Clone, PartialEq)]
pub struct QuestionOccurrence {
    pub source_path: String,
    pub input_index: usize,
    pub row_index: usize,
    pub external_id: String,
    pub question_identity: String,
    pub payload: Value,
}

#[derive(Debug, Clone, PartialEq)]
pub struct QuestionOccurrenceLedger {
    pub occurrences: Vec<QuestionOccurrence>,
    pub inputs: Vec<InputFileSummary>,
    pub unique_question_identities: usize,
    pub repeated_occurrences: usize,
}

/// Extract all source rows without deduplicating or discarding their payloads.
pub fn build_occurrence_ledger(
    documents: &[(String, String)],
    source_authority: &str,
) -> Result<QuestionOccurrenceLedger, ImportError> {
    let mut occurrences = Vec::new();
    let mut inputs = Vec::with_capacity(documents.len());
    let mut identities = BTreeSet::new();

    for (input_index, (source_path, contents)) in documents.iter().enumerate() {
        let decoded: Value = serde_json::from_str(contents).map_err(|error| ImportError {
            source_path: source_path.clone(),
            row_index: None,
            message: format!("invalid JSON: {error}"),
        })?;
        let rows = extract_question_rows(&decoded);
        let digest = Sha256::digest(contents.as_bytes());
        let sha256 = digest.iter().map(|byte| format!("{byte:02x}")).collect();

        inputs.push(InputFileSummary {
            source_path: source_path.clone(),
            row_count: rows.len(),
            sha256,
        });

        for (row_index, payload) in rows.into_iter().enumerate() {
            let external_id = question_source_id(&payload).map_err(|error| ImportError {
                source_path: source_path.clone(),
                row_index: Some(row_index),
                message: error.to_string(),
            })?;
            let question_identity =
                question_uuid(source_authority, &external_id).map_err(|error| ImportError {
                    source_path: source_path.clone(),
                    row_index: Some(row_index),
                    message: error.to_string(),
                })?;
            identities.insert(question_identity.clone());
            occurrences.push(QuestionOccurrence {
                source_path: source_path.clone(),
                input_index,
                row_index,
                external_id,
                question_identity,
                payload,
            });
        }
    }

    let unique_question_identities = identities.len();
    let repeated_occurrences = occurrences.len().saturating_sub(unique_question_identities);

    Ok(QuestionOccurrenceLedger {
        occurrences,
        inputs,
        unique_question_identities,
        repeated_occurrences,
    })
}

#[cfg(test)]
mod tests {
    use super::{ALGIERS_SOURCE_IDENTITY_AUTHORITY, build_occurrence_ledger};

    #[test]
    fn retains_every_duplicate_occurrence_in_caller_input_order() {
        let documents = vec![
            (
                "first.json".to_owned(),
                r#"[{"id":"q1","text":"old"},{"id":"q2","text":"keep"}]"#.to_owned(),
            ),
            (
                "second.json".to_owned(),
                r#"[{"id":"q1","text":"new"}]"#.to_owned(),
            ),
        ];

        let ledger =
            build_occurrence_ledger(&documents, ALGIERS_SOURCE_IDENTITY_AUTHORITY).unwrap();

        assert_eq!(ledger.occurrences.len(), 3);
        assert_eq!(ledger.unique_question_identities, 2);
        assert_eq!(ledger.repeated_occurrences, 1);
        assert_eq!(ledger.occurrences[0].input_index, 0);
        assert_eq!(ledger.occurrences[0].row_index, 0);
        assert_eq!(ledger.occurrences[1].external_id, "q2");
        assert_eq!(ledger.occurrences[2].input_index, 1);
        assert_eq!(ledger.occurrences[2].row_index, 0);
        assert_eq!(
            ledger.occurrences[0].question_identity,
            ledger.occurrences[2].question_identity
        );
        assert_eq!(
            ledger.occurrences[0].question_identity,
            "6f0dffca-3b4c-55c9-a80b-040e48a3e249"
        );
        assert_eq!(ledger.occurrences[0].payload["text"], "old");
        assert_eq!(ledger.occurrences[2].payload["text"], "new");
    }

    #[test]
    fn rejects_missing_identity_with_original_file_and_row_location() {
        let documents = vec![(
            "broken.json".to_owned(),
            r#"[{"id":"q1"},{"text":"no id"}]"#.to_owned(),
        )];

        let error =
            build_occurrence_ledger(&documents, ALGIERS_SOURCE_IDENTITY_AUTHORITY).unwrap_err();

        assert_eq!(error.source_path, "broken.json");
        assert_eq!(error.row_index, Some(1));
    }
}
