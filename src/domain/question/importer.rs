use std::collections::HashMap;

use serde_json::Value;
use sha2::{Digest, Sha256};

use super::{
    identity::question_source_id,
    models::{
        DuplicatePolicy, ImportError, ImportedQuestion, InputFileSummary, QuestionImportBatch,
    },
};

/// Import JSON documents in caller-supplied order.
/// Accepted shapes: a top-level array or an object containing a questions array.
pub fn import_documents(
    documents: &[(String, String)],
    policy: DuplicatePolicy,
) -> Result<QuestionImportBatch, ImportError> {
    let mut questions: Vec<ImportedQuestion> = Vec::new();
    let mut positions: HashMap<String, usize> = HashMap::new();
    let mut inputs = Vec::with_capacity(documents.len());
    let mut duplicate_count = 0;
    let mut overridden_count = 0;

    for (source_path, contents) in documents {
        let decoded: Value = serde_json::from_str(contents).map_err(|error| ImportError {
            source_path: source_path.clone(),
            row_index: None,
            message: format!("invalid JSON: {error}"),
        })?;
        let rows = extract_rows(&decoded).map_err(|message| ImportError {
            source_path: source_path.clone(),
            row_index: None,
            message,
        })?;

        let row_count = rows.len();
        let digest = Sha256::digest(contents.as_bytes());
        let sha256 = digest
            .iter()
            .map(|byte| format!("{byte:02x}"))
            .collect::<String>();
        inputs.push(InputFileSummary {
            source_path: source_path.clone(),
            row_count,
            sha256,
        });

        for (row_index, payload) in rows.into_iter().enumerate() {
            let source_id = question_source_id(&payload).map_err(|error| ImportError {
                source_path: source_path.clone(),
                row_index: Some(row_index),
                message: error.to_string(),
            })?;

            if let Some(existing_index) = positions.get(&source_id).copied() {
                let existing = &questions[existing_index];
                if existing.payload == payload {
                    duplicate_count += 1;
                    continue;
                }

                if policy != DuplicatePolicy::LaterInputWins {
                    return Err(ImportError {
                        source_path: source_path.clone(),
                        row_index: Some(row_index),
                        message: format!("conflicting revisions for question ID {source_id:?}"),
                    });
                }

                // Later-file corrections are allowed; conflicting rows within one file are not.
                if existing.source_path == *source_path {
                    return Err(ImportError {
                        source_path: source_path.clone(),
                        row_index: Some(row_index),
                        message: format!(
                            "same-file conflicting revisions for question ID {source_id:?}"
                        ),
                    });
                }

                questions[existing_index] = ImportedQuestion {
                    source_id,
                    source_path: source_path.clone(),
                    row_index,
                    payload,
                };
                overridden_count += 1;
            } else {
                positions.insert(source_id.clone(), questions.len());
                questions.push(ImportedQuestion {
                    source_id,
                    source_path: source_path.clone(),
                    row_index,
                    payload,
                });
            }
        }
    }

    Ok(QuestionImportBatch {
        questions,
        inputs,
        duplicate_count,
        overridden_count,
    })
}

fn extract_rows(document: &Value) -> Result<Vec<Value>, String> {
    match document {
        Value::Array(_) => Ok(super::normalize::extract_question_rows(document)),
        Value::Object(object) => {
            let has_questions = object.get("questions").is_some_and(Value::is_array)
                || object
                    .get("data")
                    .and_then(Value::as_object)
                    .and_then(|data| data.get("questions"))
                    .is_some_and(Value::is_array);
            if !has_questions {
                return Err("document must be an array or contain a questions array".into());
            }
            Ok(super::normalize::extract_question_rows(document))
        }
        _ => Err("document must be an array or contain a questions array".into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn imports_nested_source_quiz_envelopes_and_preserves_bundle_metadata() {
        let files = vec![(
            "nested.json".into(),
            r#"{"id":"bundle-7","name":"Algiers quiz","data":{"name":"Internal name","questions":[{"id":"q1","text":"Question"}]}}"#.into(),
        )];
        let batch = import_documents(&files, DuplicatePolicy::default()).unwrap();
        assert_eq!(batch.questions.len(), 1);
        let row = &batch.questions[0].payload;
        assert_eq!(row["quizName"], "Internal name");
        assert_eq!(row["sourceBundleId"], "bundle-7");
        assert_eq!(row["sourceBundleName"], "Algiers quiz");
        assert_eq!(row["sourceBundleOrdinal"], 0);
    }

    #[test]
    fn imports_multiple_files_in_supplied_order_and_later_file_wins() {
        let files = vec![
            (
                "first.json".into(),
                r#"[{"id":"q1","text":"old"},{"id":"q2","text":"keep"}]"#.into(),
            ),
            (
                "second.json".into(),
                r#"[{"id":"q1","text":"corrected"}]"#.into(),
            ),
        ];
        let batch = import_documents(&files, DuplicatePolicy::LaterInputWins).unwrap();
        assert_eq!(batch.questions.len(), 2);
        assert_eq!(batch.questions[0].payload["text"], "corrected");
        assert_eq!(batch.questions[0].source_path, "second.json");
        assert_eq!(batch.overridden_count, 1);
    }

    #[test]
    fn conflicting_revisions_fail_under_default_policy() {
        let files = vec![
            ("first.json".into(), r#"[{"id":"q1","text":"old"}]"#.into()),
            ("second.json".into(), r#"[{"id":"q1","text":"new"}]"#.into()),
        ];
        assert!(import_documents(&files, DuplicatePolicy::RejectConflictingRevisions).is_err());
    }

    #[test]
    fn same_file_conflicts_fail_even_with_later_input_policy() {
        let files = vec![(
            "one.json".into(),
            r#"[{"id":"q1","text":"old"},{"id":"q1","text":"new"}]"#.into(),
        )];
        assert!(import_documents(&files, DuplicatePolicy::LaterInputWins).is_err());
    }

    #[test]
    fn accepts_wrapped_questions_document() {
        let files = vec![(
            "wrapped.json".into(),
            r#"{"questions":[{"source_id":"q1"}]}"#.into(),
        )];
        let batch = import_documents(&files, DuplicatePolicy::default()).unwrap();
        assert_eq!(batch.questions.len(), 1);
    }
}
