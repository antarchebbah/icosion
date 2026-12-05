use serde_json::{Value, json};

use crate::domain::answers::{AnswerContract, NormalizedOption};
use crate::domain::revision::revision_hash;
use crate::domain::text::{clean_to_markdown, clean_to_pure_text};

#[derive(Debug, Clone, Default)]
pub struct RevisionContext<'a> {
    pub case_source_key: Option<&'a str>,
    pub case_revision_hash: Option<&'a str>,
    /// Zero-based resolved case position, matching the compiler's effective position.
    pub case_position: Option<i64>,
    pub include_option_explanations: bool,
    pub include_question_explanations: bool,
}

pub fn question_revision_payload(
    row: &Value,
    answer: &AnswerContract,
    context: &RevisionContext<'_>,
) -> Result<Value, String> {
    let response_type = answer
        .response_type
        .ok_or_else(|| "question revision requires a canonical response type".to_owned())?;
    let question_text = first_string(row, &["text", "Text", "question"])
        .and_then(|value| clean_to_pure_text(Some(&value)))
        .unwrap_or_default();
    let (parsed_position, _, case_order_label) = parse_case_order(row.get("casClinik"));
    let effective_position = context.case_position.or_else(|| {
        parsed_position.map(|position| if position > 0 { position - 1 } else { position })
    });
    let correct: std::collections::BTreeSet<_> =
        answer.correct_option_labels.iter().cloned().collect();

    let options: Vec<Value> = answer
        .options
        .iter()
        .enumerate()
        .map(|(index, option)| {
            option_payload(option, index, &correct, context.include_option_explanations)
        })
        .collect();

    let mut choices = Vec::new();
    if response_type.as_code() == "combination" {
        let correct_combination = correct.iter().cloned().collect::<String>();
        for (index, choice) in answer.combination_choices.iter().enumerate() {
            let normalized = normalize_combination(choice);
            if normalized.is_empty() {
                continue;
            }
            choices.push(json!({
                "combination": normalized,
                "isCorrect": normalized == correct_combination,
                "optionLabels": normalized.chars().map(|value| value.to_string()).collect::<Vec<_>>(),
                "orderIndex": index
            }));
        }
    }

    let main_explanation = first_string(row, &["explanation", "Exp", "EXP"]);
    let question_explanations = if context.include_question_explanations {
        main_explanation
            .and_then(|value| clean_to_markdown(Some(&value)))
            .filter(|value| !value.is_empty())
            .map(|text| {
                vec![json!({
                    "text": text,
                    "position": 0,
                    "citations": citation_payloads(row.get("explanationCitations"))
                })]
            })
            .unwrap_or_default()
    } else {
        Vec::new()
    };

    let case = context.case_source_key.map(|source_key| {
        json!({
            "sourceKey": source_key,
            "revisionHash": context.case_revision_hash,
            "position": effective_position,
            "sourceOrderLabel": case_order_label
        })
    });

    let hints = if answer.combination_choices.is_empty() {
        Value::Null
    } else {
        json!(answer.combination_choices.join(" "))
    };

    Ok(json!({
        "text": question_text,
        "responseType": response_type.as_code(),
        "language": first_string(row, &["language"]),
        "originalLanguage": first_string(row, &["originalLanguage"]),
        "contentLanguage": first_string(row, &["contentLanguage"]),
        "hint": hints,
        "case": case,
        "options": options,
        "combinationChoices": choices,
        "questionExplanations": question_explanations,
        "media": media_payloads(row, context.include_question_explanations)
    }))
}

pub fn question_revision_hash(
    row: &Value,
    answer: &AnswerContract,
    context: &RevisionContext<'_>,
) -> Result<String, String> {
    revision_hash(
        "question-revision-v3",
        &question_revision_payload(row, answer, context)?,
    )
}

fn option_payload(
    option: &NormalizedOption,
    index: usize,
    correct: &std::collections::BTreeSet<String>,
    include_explanation: bool,
) -> Value {
    let explanation = if include_explanation {
        option
            .explanation
            .as_deref()
            .and_then(|text| clean_to_markdown(Some(text)))
            .filter(|text| !text.is_empty())
            .map(|text| vec![json!({"text": text, "position": 0})])
            .unwrap_or_default()
    } else {
        Vec::new()
    };
    json!({
        "label": option.label,
        "text": clean_to_pure_text(Some(&option.text)).unwrap_or_default(),
        "isCorrect": correct.contains(&option.label) || option.is_correct,
        "orderIndex": index,
        "explanations": explanation
    })
}

fn citation_payloads(value: Option<&Value>) -> Vec<Value> {
    let parsed;
    let value = match value {
        Some(Value::String(text)) => {
            parsed = serde_json::from_str::<Value>(text).ok();
            parsed.as_ref()
        }
        other => other,
    };
    let Some(items) = value.and_then(Value::as_array) else {
        return Vec::new();
    };
    items.iter().filter_map(|item| {
        if !item.is_object() { return None; }
        Some(json!({
            "position": 0,
            "sourceTitle": first_string(item, &["title", "sourceTitle"]),
            "sourceFilename": first_string(item, &["filename", "sourceFilename"]),
            "sourceUrl": first_string(item, &["pdfUrl", "sourceUrl", "url"]),
            "sourceSubcategoryKey": first_string(item, &["subcategoryId", "sourceSubcategoryKey"]),
            "citationText": first_string(item, &["snippet", "citationText", "text"]),
            "relevanceScore": item.get("score").or_else(|| item.get("relevanceScore")).and_then(Value::as_f64)
        }))
    }).enumerate().map(|(position, mut item)| {
        item["position"] = json!(position);
        item
    }).collect()
}

fn media_payloads(row: &Value, include_explanation: bool) -> Vec<Value> {
    let mut media = Vec::new();
    for key in ["Image", "imageFilenames"] {
        for value in clean_list(row.get(key)) {
            media.push(("question", value));
        }
    }
    if include_explanation {
        for key in ["explanationImage", "explanationImageFilenames"] {
            for value in clean_list(row.get(key)) {
                media.push(("explanation", value));
            }
        }
    }
    media
        .into_iter()
        .enumerate()
        .map(|(index, (role, value))| json!({"role": role, "value": value, "orderIndex": index}))
        .collect()
}

fn clean_list(value: Option<&Value>) -> Vec<String> {
    let Some(value) = value else {
        return Vec::new();
    };
    let parsed;
    let value = match value {
        Value::String(text) if text.trim_start().starts_with('[') => {
            parsed = serde_json::from_str::<Value>(text).ok();
            parsed.as_ref().unwrap_or(value)
        }
        other => other,
    };
    match value {
        Value::Array(items) => items
            .iter()
            .filter_map(scalar_text)
            .filter(|s| !s.is_empty())
            .collect(),
        Value::String(text) => text
            .split(',')
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(str::to_owned)
            .collect(),
        _ => scalar_text(value).into_iter().collect(),
    }
}

fn scalar_text(value: &Value) -> Option<String> {
    match value {
        Value::String(text) => Some(text.replace('\0', "").trim().to_owned()),
        Value::Number(number) => Some(number.to_string()),
        _ => None,
    }
}

fn first_string(row: &Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        row.get(*key)
            .and_then(scalar_text)
            .filter(|s| !s.is_empty())
    })
}

fn parse_case_order(value: Option<&Value>) -> (Option<i64>, Option<i64>, Option<String>) {
    let label = value
        .and_then(scalar_text)
        .map(|text| text.trim().to_owned())
        .filter(|text| !text.is_empty());
    let Some(label) = label else {
        return (None, None, None);
    };
    if let Some((position, total)) = label.split_once('/') {
        let position = position.trim().parse::<i64>().ok();
        let total = total.trim().parse::<i64>().ok();
        (position, total, Some(label))
    } else {
        (label.parse::<i64>().ok(), None, Some(label))
    }
}

fn normalize_combination(value: &str) -> String {
    let mut labels: Vec<char> = value
        .chars()
        .filter_map(|ch| {
            let upper = ch.to_ascii_uppercase();
            ('A'..='J').contains(&upper).then_some(upper)
        })
        .collect();
    labels.sort_unstable();
    labels.into_iter().collect()
}

#[cfg(test)]
mod tests {
    use super::{RevisionContext, question_revision_hash, question_revision_payload};
    use crate::domain::answers::normalize_answer_contract;
    use serde_json::json;

    #[test]
    fn builds_python_shaped_question_revision_payload() {
        let row = json!({
            "type":"QCS",
            "text":"<p>Question</p>",
            "language":"fr",
            "explanation":"<b>Reason</b>",
            "suggestions":[
                {"id":"A","text":"<p>First</p>","isCorrect":true,"explanation":"<i>Why</i>"},
                {"id":"B","text":"Second","isCorrect":false}
            ],
            "Image":["q.png"],
            "explanationCitations":[{"title":"Source","snippet":"Quoted evidence","score":0.9}]
        });
        let answer = normalize_answer_contract(&row);
        let context = RevisionContext {
            include_option_explanations: true,
            include_question_explanations: true,
            ..RevisionContext::default()
        };
        let payload = question_revision_payload(&row, &answer, &context).unwrap();
        assert_eq!(payload["text"], "Question");
        assert_eq!(payload["options"][0]["text"], "First");
        assert_eq!(payload["options"][0]["explanations"][0]["text"], "*Why*");
        assert_eq!(
            payload["questionExplanations"][0]["citations"][0]["sourceTitle"],
            "Source"
        );
        assert_eq!(payload["media"][0]["role"], "question");
        assert_eq!(
            question_revision_hash(&row, &answer, &context)
                .unwrap()
                .len(),
            64
        );
    }

    #[test]
    fn preserves_case_context_and_profile_exclusions() {
        let row = json!({
            "type":"QCS","text":"Question","casClinik":"3/5",
            "suggestions":[
                {"id":"A","text":"A","isCorrect":true},
                {"id":"B","text":"B"}
            ],
            "explanation":"Reason"
        });
        let answer = normalize_answer_contract(&row);
        let context = RevisionContext {
            case_source_key: Some("case-key"),
            case_revision_hash: Some("case-hash"),
            include_option_explanations: false,
            include_question_explanations: false,
            ..RevisionContext::default()
        };
        let payload = question_revision_payload(&row, &answer, &context).unwrap();
        assert_eq!(payload["case"]["position"], 2);
        assert!(
            payload["questionExplanations"]
                .as_array()
                .unwrap()
                .is_empty()
        );
        assert!(
            payload["options"][0]["explanations"]
                .as_array()
                .unwrap()
                .is_empty()
        );
    }
}
