//! Persist validated imported questions and their learner-facing answers.
//!
//! Taxonomy is persisted first so question foreign keys always reference stable
//! category and subcategory identities. Each response type uses its dedicated
//! server-side answer representation.

use laravel::db;
use serde::Serialize;
use serde_json::Value;

use super::{
    answers::normalize_answer_contract, question::models::QuestionImportBatch,
    taxonomy::stable_taxonomy_id, taxonomy_persistence::persist_taxonomy_resolution,
    taxonomy_resolution::TaxonomyResolutionBatch,
};

const QUESTION_AUTHORITY: &str = "icosion-question-source";

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize)]
pub struct QuestionPersistenceReport {
    pub imported_questions: usize,
    pub quarantined_questions: usize,
    pub imported_options: usize,
    pub imported_saq_answers: usize,
    pub imported_combination_choices: usize,
    pub imported_explanations: usize,
    pub issues: Vec<QuestionPersistenceIssue>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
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
    for diagnostic in &taxonomy.diagnostics {
        if let Some(question) = batch.questions.iter().find(|question| {
            question.source_path == diagnostic.source_path
                && question.row_index == diagnostic.row_index
        }) {
            report
                .issues
                .push(issue(question, diagnostic.code, &diagnostic.message));
        }
    }
    for (index, question) in batch.questions.iter().enumerate() {
        let Some(placement) = taxonomy.placements.get(index).and_then(Option::as_ref) else {
            report.quarantined_questions += 1;
            continue;
        };

        let contract = normalize_answer_contract(&question.payload);
        if let Some(reason) = contract.quarantine_reason.as_deref() {
            report
                .issues
                .push(issue(question, "invalid_answer_contract", reason));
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
                 revision = questions.revision,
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

        // Keep the explanation as a separately localized content record.
        // A missing source explanation removes a stale prior explanation.
        let explanation = first_text(&question.payload, &["explanation", "Exp", "EXP"]);
        if let Some(body) = explanation {
            let explanation_id = stable_taxonomy_id(
                QUESTION_AUTHORITY,
                &format!("{}:explanation:{}", question.source_id, language_code),
            );
            let format = "markdown";
            db::query!(
                "INSERT INTO question_explanations (id, question_id, language_code, body, format)
                 VALUES ({explanation_id}, {question_id}, {language_code}, {body}, {format})
                 ON CONFLICT(question_id, language_code) DO UPDATE SET
                     body = excluded.body,
                     format = excluded.format,
                     updated_at = CURRENT_TIMESTAMP"
            )
            .insert()
            .await?;
            report.imported_explanations += 1;
        } else {
            db::query!(
                "DELETE FROM question_explanations
                 WHERE question_id = {question_id} AND language_code = {language_code}"
            )
            .statement()
            .await?;
        }

        db::query!("DELETE FROM answer_options WHERE question_id = {question_id}")
            .statement()
            .await?;
        db::query!("DELETE FROM combination_choices WHERE question_id = {question_id}")
            .statement()
            .await?;
        db::query!("DELETE FROM saq_grading_contracts WHERE question_id = {question_id}")
            .statement()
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
            let explanation = option.explanation.clone();
            db::query!(
                "INSERT INTO answer_option_translations
                    (option_id, language_code, label, body, explanation)
                 VALUES ({option_id}, {language_code}, {label}, {body}, {explanation})
                 ON CONFLICT(option_id, language_code) DO UPDATE SET
                     label = excluded.label,
                     body = excluded.body,
                     explanation = excluded.explanation"
            )
            .insert()
            .await?;
            report.imported_options += 1;
        }

        if response_type == "combination" {
            let correct_choice: String = contract.correct_option_labels.iter().cloned().collect();
            for (choice_index, choice) in contract.combination_choices.iter().enumerate() {
                let choice_id = stable_taxonomy_id(
                    QUESTION_AUTHORITY,
                    &format!("{}:combination:{}", question.source_id, choice),
                );
                let sort_order = choice_index as i64;
                let choice_code = choice.clone();
                let is_correct = if choice == &correct_choice {
                    1_i64
                } else {
                    0_i64
                };
                db::query!(
                    "INSERT INTO combination_choices (id, question_id, choice_code, sort_order, is_correct)
                     VALUES ({choice_id}, {question_id}, {choice_code}, {sort_order}, {is_correct})
                     ON CONFLICT(question_id, choice_code) DO UPDATE SET
                         sort_order = excluded.sort_order,
                         is_correct = excluded.is_correct"
                )
                .insert()
                .await?;
                report.imported_combination_choices += 1;
            }
        }

        if response_type == "saq" {
            let grading_mode = "self";
            let rubric_json = contract
                .saq_grading_criteria
                .as_ref()
                .map(|value| serde_json::to_string(value).unwrap_or_else(|_| "null".to_owned()));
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

/// Write the completed import report and source-file provenance to the audit
/// tables. The caller must only call this after content persistence succeeds.
pub async fn persist_import_audit(
    batch: &QuestionImportBatch,
    report: &QuestionPersistenceReport,
    pack_id: &str,
    input_hash: &str,
    policy: &str,
) -> laravel::Result<String> {
    let import_id =
        stable_taxonomy_id("icosion-content-import", &format!("{pack_id}:{input_hash}"));
    let import_version = 1_i64;
    let total_rows = batch
        .inputs
        .iter()
        .map(|input| input.row_count as i64)
        .sum::<i64>();
    let imported_rows = report.imported_questions as i64;
    let quarantined_rows = report.quarantined_questions as i64;
    let report_json = serde_json::to_string(report)
        .unwrap_or_else(|_| r#"{"serialization_error":true}"#.to_owned());
    let pack_id = pack_id.to_owned();
    let input_hash = input_hash.to_owned();
    let policy = policy.to_owned();
    db::query!(
        "INSERT INTO content_imports
            (id, pack_id, import_version, input_hash, policy, status,
             total_rows, imported_rows, quarantined_rows, report_json, completed_at)
         VALUES
            ({import_id}, {pack_id}, {import_version}, {input_hash}, {policy}, 'committed',
             {total_rows}, {imported_rows}, {quarantined_rows}, {report_json}, CURRENT_TIMESTAMP)
         ON CONFLICT(pack_id, input_hash) DO UPDATE SET
             policy = excluded.policy,
             status = excluded.status,
             total_rows = excluded.total_rows,
             imported_rows = excluded.imported_rows,
             quarantined_rows = excluded.quarantined_rows,
             report_json = excluded.report_json,
             completed_at = CURRENT_TIMESTAMP"
    )
    .insert()
    .await?;

    for (input_order, input) in batch.inputs.iter().enumerate() {
        let source_id = stable_taxonomy_id(
            "icosion-content-import-source",
            &format!("{import_id}:{}", input.source_path),
        );
        let source_path = input.source_path.clone();
        let sha256 = input.sha256.clone();
        let row_count = input.row_count as i64;
        let input_order = input_order as i64;
        let load_status = if row_count == 0 { "empty" } else { "loaded" };
        db::query!(
            "INSERT INTO content_import_sources
                (id, import_id, source_path, sha256, row_count, load_status, input_order)
             VALUES
                ({source_id}, {import_id}, {source_path}, {sha256}, {row_count}, {load_status}, {input_order})
             ON CONFLICT(import_id, source_path) DO UPDATE SET
                sha256 = excluded.sha256,
                row_count = excluded.row_count,
                load_status = excluded.load_status,
                input_order = excluded.input_order"
        )
        .insert()
        .await?;
    }

    for issue in &report.issues {
        let issue_id = stable_taxonomy_id(
            "icosion-content-import-issue",
            &format!(
                "{import_id}:{}:{}:{}:{}",
                issue.source_path, issue.row_index, issue.source_id, issue.code
            ),
        );
        let source_path = issue.source_path.clone();
        let source_row = issue.row_index as i64;
        let source_question_key = issue.source_id.clone();
        let severity = "error";
        let issue_code = issue.code.clone();
        let details = issue.message.clone();
        db::query!(
            "INSERT INTO content_import_issues
                (id, import_id, source_path, source_row, source_question_key, severity, issue_code, details)
             VALUES
                ({issue_id}, {import_id}, {source_path}, {source_row}, {source_question_key}, {severity}, {issue_code}, {details})
             ON CONFLICT(id) DO UPDATE SET
                severity = excluded.severity,
                issue_code = excluded.issue_code,
                details = excluded.details"
        )
        .insert()
        .await?;
    }

    Ok(import_id)
}

/// Execute the currently supported import stages in order: taxonomy, question
/// content, then audit. This is an orchestration boundary, not an atomic
/// database transaction; callers must treat an error as a potentially partial
/// import until transaction support is added to the repository DB adapter.
pub async fn persist_question_import_with_audit(
    batch: &QuestionImportBatch,
    taxonomy: &TaxonomyResolutionBatch,
    language_code: &str,
    pack_id: &str,
    input_hash: &str,
    policy: &str,
) -> laravel::Result<(QuestionPersistenceReport, String)> {
    let report = persist_question_import(batch, taxonomy, language_code).await?;
    let import_id = persist_import_audit(batch, &report, pack_id, input_hash, policy).await?;
    Ok((report, import_id))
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
        value
            .as_i64()
            .or_else(|| value.as_str()?.trim().parse().ok())
    })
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
    use super::{first_integer, first_text};
    use serde_json::json;

    #[test]
    fn reads_prompt_and_numeric_fields_without_coercing_objects() {
        let payload = json!({"question":"  Prompt  ","difficulty":"3","bad":{"text":"no"}});
        assert_eq!(
            first_text(&payload, &["text", "question"]),
            Some("Prompt".into())
        );
        assert_eq!(first_integer(&payload, &["difficulty"]), Some(3));
        assert_eq!(first_text(&payload, &["bad"]), None);
    }
}
