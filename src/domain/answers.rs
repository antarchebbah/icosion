use std::collections::BTreeSet;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::domain::question::ResponseType;

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct NormalizedOption {
    pub label: String,
    pub text: String,
    pub explanation: Option<String>,
    pub is_correct: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct AnswerContract {
    pub response_type: Option<ResponseType>,
    pub options: Vec<NormalizedOption>,
    pub correct_option_labels: Vec<String>,
    pub combination_choices: Vec<String>,
    pub saq_answers: Vec<String>,
    pub saq_grading_criteria: Option<String>,
    pub reclassified_scq: bool,
    pub quarantine_reason: Option<String>,
}

pub fn normalize_answer_contract(row: &Value) -> AnswerContract {
    // Match the legacy importer fallback: an empty or unsupported primary
    // field must not mask a usable legacy `Type` value.
    let mut response_type = row
        .get("type")
        .and_then(value_text)
        .filter(|value| !value.is_empty())
        .or_else(|| row.get("Type").and_then(value_text))
        .and_then(|value| ResponseType::from_source(&value));

    let options = extract_options(row);
    let mut correct = BTreeSet::new();
    let correct_text = row
        .get("Correct")
        .or_else(|| row.get("correct"))
        .and_then(value_text)
        .or_else(|| {
            let labels: String = options
                .iter()
                .filter(|option| option.is_correct)
                .map(|option| option.label.clone())
                .collect();
            (!labels.is_empty()).then_some(labels)
        });
    correct.extend(correct_letter_set(correct_text.as_deref()));
    correct.extend(
        options
            .iter()
            .filter(|option| option.is_correct)
            .map(|option| option.label.clone()),
    );

    let reclassified_scq = response_type == Some(ResponseType::SingleCorrect) && correct.len() > 1;
    if reclassified_scq {
        response_type = Some(ResponseType::MultipleCorrect);
    }

    let combination_choices = string_list(row.get("Hint").or_else(|| row.get("hint")))
        .into_iter()
        .flat_map(|item| {
            item.split(|character: char| {
                character.is_whitespace() || character == ',' || character == ';'
            })
            .map(str::to_owned)
            .collect::<Vec<_>>()
        })
        .map(|value| normalize_combination(&value))
        .filter(|value| !value.is_empty())
        .collect::<Vec<_>>();
    let combination_choices = unique(combination_choices);

    let mut saq_answers = BTreeSet::new();
    for key in [
        "expectedAnswers",
        "saqAnswers",
        "qrocKeyPoints",
        "qrocModelAnswer",
    ] {
        saq_answers.extend(
            string_list(row.get(key))
                .into_iter()
                .map(|answer| clean_saq_text(&answer))
                .filter(|answer| !answer.is_empty()),
        );
    }
    if let Some(correct) = row
        .get("Correct")
        .or_else(|| row.get("correct"))
        .and_then(value_text)
    {
        let correct = clean_saq_text(&correct);
        if correct != "-" && !correct.is_empty() {
            saq_answers.insert(correct);
        }
    }

    let grading_criteria = row
        .get("qrocGradingCriteria")
        .and_then(value_text)
        .filter(|value| !value.trim().is_empty());
    let quarantine_reason = quarantine_reason(
        response_type,
        row.get("text")
            .or_else(|| row.get("question"))
            .and_then(value_text)
            .as_deref()
            .unwrap_or(""),
        &options,
        &correct,
        &combination_choices,
    );

    AnswerContract {
        response_type,
        options,
        correct_option_labels: correct.into_iter().collect(),
        combination_choices,
        saq_answers: saq_answers.into_iter().collect(),
        saq_grading_criteria: grading_criteria,
        reclassified_scq,
        quarantine_reason,
    }
}

fn extract_options(row: &Value) -> Vec<NormalizedOption> {
    let suggestions = row
        .get("suggestionsLocal")
        .filter(|value| !value.is_null() && value.as_array().is_none_or(|items| !items.is_empty()))
        .or_else(|| row.get("suggestions"));
    if let Some(items) = suggestions.and_then(Value::as_array) {
        return items
            .iter()
            .take(10)
            .enumerate()
            .filter_map(|(index, item)| {
                let object = item.as_object()?;
                let text = object.get("text").and_then(value_text)?;
                if text.trim().is_empty() {
                    return None;
                }
                let label = option_label(object.get("id"), index);
                Some(NormalizedOption {
                    label,
                    text,
                    explanation: object
                        .get("explanation")
                        .and_then(value_text)
                        .filter(|value| !value.trim().is_empty()),
                    is_correct: object.get("isCorrect").is_some_and(truthy),
                })
            })
            .collect();
    }
    (0..10)
        .filter_map(|index| {
            let label = ((b'A' + index as u8) as char).to_string();
            let lower = label.to_ascii_lowercase();
            let text = row
                .get(&label)
                .or_else(|| row.get(&lower))
                .and_then(value_text)?;
            if text.trim().is_empty() {
                return None;
            }
            Some(NormalizedOption {
                label,
                text,
                explanation: None,
                is_correct: false,
            })
        })
        .collect()
}

fn option_label(value: Option<&Value>, index: usize) -> String {
    let candidate = value
        .and_then(value_text)
        .unwrap_or_default()
        .trim()
        .to_ascii_uppercase();
    if candidate.len() == 1 && ('A'..='J').contains(&candidate.chars().next().unwrap_or(' ')) {
        candidate
    } else {
        ((b'A' + index as u8) as char).to_string()
    }
}

fn truthy(value: &Value) -> bool {
    matches!(value, Value::Bool(true))
        || matches!(value, Value::Number(number) if number.as_i64() == Some(1) || number.as_u64() == Some(1))
        || matches!(value, Value::String(text) if text == "true" || text == "True")
}

fn clean_saq_text(value: &str) -> String {
    value.replace('\0', "").trim().to_owned()
}

fn value_text(value: &Value) -> Option<String> {
    match value {
        Value::String(text) => Some(text.trim().to_owned()),
        Value::Number(number) => Some(number.to_string()),
        _ => None,
    }
}

fn string_list(value: Option<&Value>) -> Vec<String> {
    let Some(value) = value else {
        return Vec::new();
    };
    match value {
        Value::Array(items) => items
            .iter()
            .filter_map(value_text)
            .filter(|text| !text.is_empty())
            .collect(),
        Value::String(text) if text.trim().starts_with('[') => serde_json::from_str::<Value>(text)
            .ok()
            .map(|parsed| string_list(Some(&parsed)))
            .unwrap_or_else(|| {
                text.split(',')
                    .map(str::trim)
                    .filter(|part| !part.is_empty())
                    .map(str::to_owned)
                    .collect()
            }),
        _ => value_text(value)
            .map(|text| {
                text.split(',')
                    .map(str::trim)
                    .filter(|part| !part.is_empty())
                    .map(str::to_owned)
                    .collect()
            })
            .unwrap_or_default(),
    }
}

fn correct_letter_set(value: Option<&str>) -> BTreeSet<String> {
    let mut result = BTreeSet::new();
    if let Some(value) = value {
        for character in value.chars() {
            let upper = character.to_ascii_uppercase();
            if ('A'..='J').contains(&upper) {
                result.insert(upper.to_string());
            }
        }
    }
    result
}

fn normalize_combination(value: &str) -> String {
    let mut letters = value
        .chars()
        .map(|character| character.to_ascii_uppercase())
        .filter(|character| ('A'..='J').contains(character))
        .collect::<Vec<_>>();
    letters.sort_unstable();
    letters.into_iter().collect()
}

fn unique(values: Vec<String>) -> Vec<String> {
    let mut seen = BTreeSet::new();
    values
        .into_iter()
        .filter(|value| seen.insert(value.clone()))
        .collect()
}

fn quarantine_reason(
    response_type: Option<ResponseType>,
    question_text: &str,
    options: &[NormalizedOption],
    correct: &BTreeSet<String>,
    combination_choices: &[String],
) -> Option<String> {
    if question_text.trim().is_empty() {
        return Some("empty question text".into());
    }
    match response_type {
        None => Some("missing or unsupported response type".into()),
        Some(ResponseType::SingleCorrect | ResponseType::MultipleCorrect) => {
            let labels: Vec<_> = options.iter().map(|option| option.label.as_str()).collect();
            let unique_labels: BTreeSet<_> = labels.iter().copied().collect();
            if labels.len() != unique_labels.len() {
                return Some("duplicate option labels".into());
            }
            if options.len() < 2 {
                return Some("choice question with fewer than two options".into());
            }
            if response_type == Some(ResponseType::MultipleCorrect) && correct.is_empty() {
                return Some("MCQ without any correct option".into());
            }
            if response_type == Some(ResponseType::SingleCorrect) && correct.len() != 1 {
                return Some("SCQ without exactly one correct option".into());
            }
            None
        }
        Some(ResponseType::Combination) => {
            if combination_choices.len() < 2 {
                return Some("combination question with fewer than two choices".into());
            }
            let correct_combination: String = correct.iter().cloned().collect();
            if combination_choices
                .iter()
                .filter(|choice| choice.as_str() == correct_combination)
                .count()
                != 1
            {
                return Some("combination question without exactly one correct choice".into());
            }
            None
        }
        Some(ResponseType::ShortAnswer) => None,
    }
}

#[cfg(test)]
mod tests {
    use super::normalize_answer_contract;
    use serde_json::json;

    #[test]
    fn falls_back_to_legacy_type_when_primary_type_is_empty() {
        let contract = normalize_answer_contract(&json!({
            "type": "",
            "Type": "QCM",
            "text": "Question",
            "suggestions": [
                {"id":"A","text":"Option A","isCorrect":true},
                {"id":"B","text":"Option B","isCorrect":false}
            ]
        }));
        assert_eq!(contract.response_type.unwrap().as_code(), "mcq");
        assert_eq!(contract.quarantine_reason, None);
    }

    #[test]
    fn extracts_qcs_options_and_correctness_from_source_suggestions() {
        let contract = normalize_answer_contract(&json!({
            "type": "QCS",
            "text": "Question",
            "suggestions": [
                {"id":"A","text":"Option A","isCorrect":true,"explanation":"Why A is correct"},
                {"id":"B","text":"Option B","isCorrect":false}
            ]
        }));
        assert_eq!(contract.response_type.unwrap().as_code(), "scq");
        assert_eq!(contract.options.len(), 2);
        assert_eq!(contract.correct_option_labels, vec!["A"]);
        assert_eq!(
            contract.options[0].explanation.as_deref(),
            Some("Why A is correct")
        );
        assert_eq!(contract.quarantine_reason, None);
    }

    #[test]
    fn reclassifies_single_choice_with_multiple_correct_options() {
        let contract = normalize_answer_contract(&json!({
            "type": "QCS",
            "text": "Question",
            "suggestions": [
                {"id":"A","text":"One","isCorrect":true},
                {"id":"B","text":"Two","isCorrect":true}
            ]
        }));
        assert_eq!(contract.response_type.unwrap().as_code(), "mcq");
        assert!(contract.reclassified_scq);
        assert_eq!(contract.correct_option_labels, vec!["A", "B"]);
    }

    #[test]
    fn preserves_repeated_letters_in_combination_choices() {
        let combination = normalize_answer_contract(&json!({
            "type": "combination",
            "Hint": ["BBE", "ACC", "CCE", "BCC"]
        }));
        assert_eq!(
            combination.combination_choices,
            vec!["BBE", "ACC", "CCE", "BCC"]
        );
    }

    #[test]
    fn normalizes_combination_choices_and_qroc_answers() {
        let combination = normalize_answer_contract(&json!({
            "type":"Combinaison","text":"Question","Correct":"BDA","Hint":"ABD, ACE; BCD"
        }));
        assert_eq!(combination.combination_choices, vec!["ABD", "ACE", "BCD"]);
        let qroc = normalize_answer_contract(&json!({
            "type":"QROC","text":"Question","qrocModelAnswer":["Answer"],
            "qrocKeyPoints":["Point 1","Point 2"],"qrocGradingCriteria":"Award marks"
        }));
        assert_eq!(qroc.saq_answers, vec!["Answer", "Point 1", "Point 2"]);
        assert_eq!(qroc.saq_grading_criteria.as_deref(), Some("Award marks"));
        assert_eq!(qroc.options.len(), 0);
    }

    #[test]
    fn preserves_embedded_null_bytes_in_source_explanations() {
        let contract = normalize_answer_contract(&json!({
            "type": "QCS",
            "text": "Question",
            "suggestions": [
                {
                    "id": "A",
                    "text": "Option A",
                    "isCorrect": true,
                    "explanation": "Avant\0après"
                },
                {
                    "id": "B",
                    "text": "Option B",
                    "isCorrect": false
                }
            ],
            "qrocGradingCriteria": "Critère\0source",
            "expectedAnswers": ["Réponse\0source"]
        }));

        assert_eq!(contract.saq_answers, vec!["Réponsesource"]);
        assert_eq!(
            contract.options[0].explanation.as_deref(),
            Some("Avant\0après")
        );
        assert_eq!(
            contract.saq_grading_criteria.as_deref(),
            Some("Critère\0source")
        );
    }
}
