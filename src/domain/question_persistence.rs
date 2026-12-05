//! Persist validated imported questions and their learner-facing answers.
//!
//! Taxonomy is persisted first so question foreign keys always reference stable
//! category and subcategory identities. Combination questions are reported as
//! unsupported until their server-side storage contract is added.

use laravel::db;
use sha2::{Digest, Sha256};
use serde_json::Value;

use super::{
    answers::normalize_answer_contract,
    question::models::QuestionImportBatch,
    taxonomy::stable_taxonomy_id,
    taxonomy_persistence::persist_taxonomy_resolution,
    taxonomy_resolution::TaxonomyResolutionBatch,
};

const QUESTION_AUTHORITY: &str = "icosion-question-source";

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct QuestionPersistenceReport {
    pub imported_questions: usize,
    pub quarantined_questions: usize,
    pub imported_options: usize,
    pub imported_saq_answers: usize,
    pub issues: Vec<QuestionPersistenceIssue>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct QuestionPersistenceIssue {
    pub source_path: String,
    pub row_index: usize,
    pub source_id: String,
    pub code: String,
    pub message: String,
}

/// Persist resolved taxonomy and valid questions. Source rows that cannot be
/// represented by the current server schema are quarantined in the report.
/// The caller should persist the report with the content-import audit record.
pub async fn persist_question_import(
    batch: &QuestionImportBatch,
    taxonomy: &TaxonomyResolutionBatch,
    language_code: &str,
) -> laravel::Result<QuestionPersistenceReport> {
    let language_code = language_code.trim().to_owned();
    persist_taxonomy_resolution(taxonomy, &language_code).await?;

    let mut report = QuestionPersistenceReport::default();
    for (index, question) in batch.questions.iter().enumerate() {
        let Some(placement) = taxonomy.placements.get(index).and_then(Option::as_ref) else {
            report.quarantined_questions += 1;
            continue;
        };

        let contract = normalize_answer_contract(&question.payload);
        if let Some(reason) = contract.quarantine_reason.as_deref() {
            report.issues.push(issue(question, "invalid_answer_contract", reason));
            report.quarantined_questions += 1;
            continue;
        }
        let Some(response_type) = contract.response_type else {
            report.issues.push(issue(
                question,
                "unsupported_response_type",
                "missing or unsupported response type",
            ));
            report.quarantined_questions += 1;
            continue;
        };
        if response_type.as_code() == "combination" {
            report.issues.push(issue(
                question,
                "combination_storage_not_available",
                "server schema does not yet provide a combination-choice table",
            ));
            report.quarantined_questions += 1;
            continue;
        }

        let Some(prompt) = first_text(&question.payload, &["text", "question", "prompt"]) else {
            report.issues.push(issue(
                question,
                "missing_question_text",
                "question prompt is missing",
            ));
            report.quarantined_questions += 1;
            continue;
        };
        if language_code.is_empty() {
            report.issues.push(issue(
                question,
                "missing_language_code",
                "a non-empty language code is required for imported translations",
            ));
            report.quarantined_questions += 1;
            continue;
        }

        let question_id = stable_taxonomy_id(QUESTION_AUTHORITY, &question.source_id);
        let source_key = format!("{QUESTION_AUTHORITY}:{}", question.source_id);
        let revision_hash = sha256(&question.payload);
        let subcategory_id = placement.subcategory_id.clone();
        let response_type = response_type.as_code().to_owned();
        let difficulty = first_integer(&question.payload, &["difficulty", "level"]);
        let hint = first_text(&question.payload, &["hint", "Hint"]);

        db::query!(
            "INSERT INTO questions (id, source_key, subcategory_id, response_type, difficulty, status, revision)
             VALUES ({question_id}, {source_key}, {subcategory_id}, {response_type}, {difficulty}, 'draft', 1)
             ON CONFLICT(source_key) DO UPDATE SET
                 subcategory_id = excluded.subcategory_id,
                 response_type = excluded.response_type,
                 difficulty = excluded.difficulty,
                 revision = questions.revision + 1,
                 updated_at = CURRENT_TIMESTAMP"
        )
        .insert()
        .await?;

        db::query!(
            "INSERT INTO question_translations (question_id, language_code, prompt, hint)
             VALUES ({question_id}, {language_code}, {prompt}, {hint})
             ON CONFLICT(question_id, language_code) DO UPDATE SET
                 prompt = excluded.prompt,
                 hint = excluded.hint"
        )
        .insert()
        .await?;

        for (option_index, option) in contract.options.iter().enumerate() {
            let option_id = stable_taxonomy_id(
                QUESTION_AUTHORITY,
                &format!("{}:option:{}", question.source_id, option.label),
            );
            let option_order = option_index as i64;
            let is_correct = if option.is_correct { 1_i64 } else { 0_i64 };
            let label = option.label.clone();
            let body = option.text.clone();
            db::query!(
                "INSERT INTO answer_options (id, question_id, sort_order, is_correct)
                 VALUES ({option_id}, {question_id}, {option_order}, {is_correct})
                 ON CONFLICT(id) DO UPDATE SET
                     question_id = excluded.question_id,
                     sort_order = excluded.sort_order,
                     is_correct = excluded.is_correct"
            )
            .insert()
            .await?;
            db::query!(
                "INSERT INTO answer_option_translations (option_id, language_code, label, body)
                 VALUES ({option_id}, {language_code}, {label}, {body})
                 ON CONFLICT(option_id, language_code) DO UPDATE SET
                     label = excluded.label,
                     body = excluded.body"
            )
            .insert()
            .await?;
            report.imported_options += 1;
        }

        if response_type == "saq" {
            let grading_mode = "self";
            let rubric_json = contract.saq_grading_criteria.as_ref().map(|value| {
                serde_json::to_string(value).unwrap_or_else(|_| "null".to_owned())
            });
            db::query!(
                "INSERT INTO saq_grading_contracts (question_id, grading_mode, rubric_json)
                 VALUES ({question_id}, {grading_mode}, {rubric_json})
                 ON CONFLICT(question_id) DO UPDATE SET
                     grading_mode = excluded.grading_mode,
                     rubric_json = excluded.rubric_json"
            )
            .insert()
            .await?;

            for (answer_index, answer) in contract.saq_answers.iter().enumerate() {
                let answer_id = stable_taxonomy_id(
                    QUESTION_AUTHORITY,
                    &format!("{}:saq:{}", question.source_id, answer_index),
                );
                let sort_order = answer_index as i64;
                let answer_text = answer.clone();
                db::query!(
                    "INSERT INTO saq_accepted_answers (id, question_id, language_code, answer_text, sort_order)
                     VALUES ({answer_id}, {question_id}, {language_code}, {answer_text}, {sort_order})
                     ON CONFLICT(id) DO UPDATE SET
                         question_id = excluded.question_id,
                         language_code = excluded.language_code,
                         answer_text = excluded.answer_text,
                         sort_order = excluded.sort_order"
                )
                .insert()
                .await?;
                report.imported_saq_answers += 1;
            }
        }

        report.imported_questions += 1;
    }

    Ok(report)
}

fn first_text(payload: &Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        let value = payload.get(*key)?;
        let text = match value {
            Value::String(value) => value.clone(),
            Value::Number(value) => value.to_string(),
            _ => return None,
        };
        let text = text.trim().to_owned();
        (!text.is_empty()).then_some(text)
    })
}

fn first_integer(payload: &Value, keys: &[&str]) -> Option<i64> {
    keys.iter().find_map(|key| {
        let value = payload.get(*key)?;
        value.as_i64().or_else(|| value.as_str()?.trim().parse().ok())
    })
}

fn sha256(payload: &Value) -> String {
    let bytes = serde_json::to_vec(payload).unwrap_or_default();
    Sha256::digest(bytes)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

fn issue(
    question: &super::question::models::ImportedQuestion,
    code: &str,
    message: &str,
) -> QuestionPersistenceIssue {
    QuestionPersistenceIssue {
        source_path: question.source_path.clone(),
        row_index: question.row_index,
        source_id: question.source_id.clone(),
        code: code.to_owned(),
        message: message.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::{first_integer, first_text, sha256};
    use serde_json::json;

    #[test]
    fn reads_prompt_and_numeric_fields_without_coercing_objects() {
        let payload = json!({"question":"  Prompt  ","difficulty":"3","bad":{"text":"no"}});
        assert_eq!(first_text(&payload, &["text", "question"]), Some("Prompt".into()));
        assert_eq!(first_integer(&payload, &["difficulty"]), Some(3));
        assert_eq!(first_text(&payload, &["bad"]), None);
    }

    #[test]
    fn payload_hash_is_stable_for_the_same_json_value() {
        let payload = json!({"id":"q1","text":"Prompt"});
        assert_eq!(sha256(&payload), sha256(&payload));
        assert_eq!(sha256(&payload).len(), 64);
    }
}
