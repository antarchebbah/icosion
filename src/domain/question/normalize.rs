//! Source-question normalization helpers ported from question_snapshot/question_helpers.py.
//!
//! These functions normalize source representation only. They do not invent
//! answer content or infer a response type when the source omits one.

use regex::Regex;
use serde_json::{Map, Value};

const LETTERS: &[u8; 10] = b"ABCDEFGHIJ";

#[derive(Debug, Clone, PartialEq)]
pub struct NormalizedOption {
    pub label: String,
    pub text: String,
    pub explanation: Option<String>,
    pub is_correct: bool,
}

pub fn normalize_response_type(value: Option<&str>) -> Option<&'static str> {
    let compact: String = value?
        .trim()
        .to_lowercase()
        .chars()
        .filter(|character| character.is_ascii_alphanumeric())
        .collect();

    match compact.as_str() {
        "qcm" | "mcq" | "multi" | "multiple" | "multiplechoice" | "multiplecorrectchoice" => {
            Some("mcq")
        }
        "qcs" | "sba" | "scq" | "single" | "singlechoice" | "singlebestanswer" => Some("scq"),
        "qroc" | "saq" | "short" | "shortanswer" => Some("saq"),
        "combinaison" | "combination" => Some("combination"),
        _ => None,
    }
}

/// Reproduce the Python helper's source envelope expansion and set-default
/// metadata behavior. Non-object question entries are ignored.
pub fn extract_question_rows(document: &Value) -> Vec<Value> {
    let mut rows = Vec::new();
    match document {
        Value::Array(items) => {
            for item in items {
                if let Some(object) = item.as_object()
                    && !add_envelope(object, &mut rows)
                {
                    push_question(object, None, None, None, &mut rows);
                }
            }
        }
        Value::Object(envelope) => {
            add_envelope(envelope, &mut rows);
        }
        _ => {}
    }
    rows
}

fn push_question(
    item: &Map<String, Value>,
    quiz_name: Option<&str>,
    bundle: Option<&Map<String, Value>>,
    ordinal: Option<usize>,
    rows: &mut Vec<Value>,
) {
    let mut row = item.clone();
    if let Some(name) = quiz_name.filter(|name| !name.trim().is_empty()) {
        row.entry("quizName")
            .or_insert_with(|| Value::String(name.to_owned()));
    }
    if let Some(bundle) = bundle {
        for (source, target) in [
            ("id", "sourceBundleId"),
            ("name", "sourceBundleName"),
            ("type", "sourceBundleType"),
            ("savedAt", "sourceBundleSavedAtMs"),
            ("questionsCount", "sourceBundleQuestionsCount"),
            ("size", "sourceBundleSize"),
            ("sourceAuthority", "sourceAuthority"),
            ("taxonomyAuthority", "taxonomyAuthority"),
            ("collectionAuthority", "collectionAuthority"),
        ] {
            if let Some(value) = bundle.get(source).filter(|value| !value.is_null()) {
                let value = if matches!(
                    source,
                    "id" | "name"
                        | "type"
                        | "sourceAuthority"
                        | "taxonomyAuthority"
                        | "collectionAuthority"
                ) {
                    Value::String(
                        value
                            .as_str()
                            .map(str::to_owned)
                            .unwrap_or_else(|| value.to_string()),
                    )
                } else {
                    value.clone()
                };
                row.entry(target).or_insert(value);
            }
        }
    }
    if let Some(ordinal) = ordinal {
        row.entry("sourceBundleOrdinal")
            .or_insert(Value::from(ordinal));
    }
    rows.push(Value::Object(row));
}

fn add_envelope(envelope: &Map<String, Value>, rows: &mut Vec<Value>) -> bool {
    let data = envelope.get("data").and_then(Value::as_object);
    let data_questions = data
        .and_then(|data| data.get("questions"))
        .and_then(Value::as_array);
    let envelope_questions = envelope.get("questions").and_then(Value::as_array);
    let (questions, quiz_name) = if let Some(questions) = data_questions {
        let name = data
            .and_then(|data| data.get("name"))
            .and_then(value_string)
            .or_else(|| envelope.get("name").and_then(value_string));
        (questions, name)
    } else if let Some(questions) = envelope_questions {
        let name = envelope
            .get("quizName")
            .and_then(value_string)
            .or_else(|| envelope.get("name").and_then(value_string));
        (questions, name)
    } else {
        return false;
    };

    for (ordinal, item) in questions.iter().enumerate() {
        if let Some(item) = item.as_object() {
            push_question(
                item,
                quiz_name.as_deref(),
                Some(envelope),
                Some(ordinal),
                rows,
            );
        }
    }
    true
}

fn value_string(value: &Value) -> Option<String> {
    let text = match value {
        Value::String(text) => text.clone(),
        Value::Null => return None,
        other => other.to_string(),
    };
    let text = text.trim().to_owned();
    (!text.is_empty()).then_some(text)
}

pub fn extract_options(row: &Value) -> Vec<NormalizedOption> {
    let local = row.get("suggestionsLocal").filter(|value| {
        !value.is_null()
            && **value != Value::Bool(false)
            && !matches!(*value, Value::Array(items) if items.is_empty())
    });
    let suggestions = local
        .or_else(|| row.get("suggestions"))
        .or_else(|| row.get("options"))
        .or_else(|| row.get("answers"))
        .or_else(|| row.get("choices"));

    if let Some(items) = suggestions.and_then(Value::as_array) {
        let mut used_labels = std::collections::HashSet::new();
        let mut options = Vec::new();

        for (index, item) in items.iter().take(LETTERS.len()).enumerate() {
            let Some(object) = item.as_object() else {
                continue;
            };
            let Some(text) = first_string(object, &["text", "label", "value", "content"]) else {
                continue;
            };

            let label = option_label(object.get("id"), index, &used_labels);
            used_labels.insert(label.clone());
            options.push(NormalizedOption {
                label,
                text,
                explanation: first_string(object, &["explanation"]),
                is_correct: ["isCorrect", "is_correct", "correct"]
                    .iter()
                    .any(|key| truthy_source_value(object.get(*key))),
            });
        }
        return options;
    }

    LETTERS
        .iter()
        .enumerate()
        .filter_map(|(_index, letter)| {
            let upper = (*letter as char).to_string();
            let lower = upper.to_lowercase();
            first_string(row.as_object()?, &[&upper, &lower]).map(|text| NormalizedOption {
                label: upper,
                text,
                explanation: None,
                is_correct: false,
            })
        })
        .collect()
}

fn truthy_source_value(value: Option<&Value>) -> bool {
    matches!(value, Some(Value::Bool(true)))
        || matches!(value, Some(Value::Number(number)) if number.as_i64() == Some(1) || number.as_u64() == Some(1))
        || matches!(value, Some(Value::String(text)) if text == "true" || text == "True")
}

fn first_string(object: &Map<String, Value>, keys: &[&str]) -> Option<String> {
    keys.iter()
        .find_map(|key| object.get(*key).and_then(value_string))
}

fn option_label(
    value: Option<&Value>,
    index: usize,
    used_labels: &std::collections::HashSet<String>,
) -> String {
    let candidate = value
        .and_then(value_string)
        .unwrap_or_default()
        .to_uppercase();
    if candidate.len() == 1
        && candidate.as_bytes()[0].is_ascii_uppercase()
        && (b'A'..=b'J').contains(&candidate.as_bytes()[0])
        && !used_labels.contains(&candidate)
    {
        return candidate;
    }

    LETTERS
        .iter()
        .skip(index)
        .chain(LETTERS.iter())
        .map(|letter| (*letter as char).to_string())
        .find(|label| !used_labels.contains(label))
        .unwrap_or_else(|| (LETTERS[index] as char).to_string())
}

pub fn infer_correct(options: &[NormalizedOption]) -> Option<String> {
    let labels = options
        .iter()
        .filter(|option| option.is_correct)
        .map(|option| option.label.as_str())
        .collect::<String>();
    (!labels.is_empty()).then_some(labels)
}

pub fn normalize_combination(value: &str) -> String {
    let mut letters = value
        .chars()
        .filter(|character| character.is_ascii_alphabetic())
        .map(|character| character.to_ascii_uppercase())
        .filter(|character| ('A'..='J').contains(character))
        .collect::<Vec<_>>();
    letters.sort_unstable();
    letters.into_iter().collect()
}

pub fn combination_list(value: &Value) -> Vec<String> {
    let parts: Vec<String> = match value {
        Value::Null => Vec::new(),
        Value::Array(items) => items.iter().filter_map(value_string).collect(),
        other => value_string(other)
            .map(|text| {
                if text.starts_with('[') {
                    serde_json::from_str::<Vec<String>>(&text).unwrap_or_else(|_| vec![text])
                } else {
                    text.split(',').map(str::to_owned).collect()
                }
            })
            .unwrap_or_default(),
    };
    let mut result = Vec::new();
    for part in parts {
        for token in part.split(|character: char| {
            character.is_whitespace() || character == ',' || character == ';'
        }) {
            let normalized = normalize_combination(token);
            if !normalized.is_empty() && !result.contains(&normalized) {
                result.push(normalized);
            }
        }
    }
    result
}

/// Conservative markup cleanup. This strips tags and ignored script/style
/// blocks while retaining text, line breaks, list markers and simple emphasis.
pub fn clean_to_markdown(input: Option<&str>) -> Option<String> {
    clean_markup(input, true)
}

pub fn clean_to_pure_text(input: Option<&str>) -> Option<String> {
    clean_markup(input, false)
}

fn clean_markup(input: Option<&str>, markdown: bool) -> Option<String> {
    let input = input?;
    if input.is_empty() {
        return Some(input.to_owned());
    }
    let decoded = html_escape::decode_html_entities(input).to_string();
    let malformed = Regex::new(r"(?i)<> *p *>").ok()?;
    let decoded = malformed.replace_all(&decoded, "<p>");
    let scripts = Regex::new(r"(?is)<script\b[^>]*>.*?</script\s*>").ok()?;
    let without_scripts = scripts.replace_all(&decoded, "");
    let styles = Regex::new(r"(?is)<style\b[^>]*>.*?</style\s*>").ok()?;
    let without_ignored = styles.replace_all(&without_scripts, "");
    let breaks = Regex::new(r"(?i)<br\s*/?>|</?(?:address|article|aside|blockquote|div|figcaption|figure|footer|h[1-6]|header|main|nav|p|section|tr)\b[^>]*>").ok()?;
    let lists = Regex::new(r"(?i)<li\b[^>]*>").ok()?;
    let text = lists.replace_all(&without_ignored, "\n- ");
    let text = breaks.replace_all(&text, "\n");
    let emphasis = if markdown {
        let bold_open = Regex::new(r"(?i)<(?:b|strong)\b[^>]*>").ok()?;
        let bold_close = Regex::new(r"(?i)</(?:b|strong)\s*>").ok()?;
        let italic_open = Regex::new(r"(?i)<(?:i|em)\b[^>]*>").ok()?;
        let italic_close = Regex::new(r"(?i)</(?:i|em)\s*>").ok()?;
        let value = bold_open.replace_all(&text, "**");
        let value = bold_close.replace_all(&value, "**");
        let value = italic_open.replace_all(&value, "*");
        italic_close.replace_all(&value, "*").into_owned()
    } else {
        Regex::new(r"(?is)</?(?:b|strong|i|em)\b[^>]*>")
            .ok()?
            .replace_all(&text, "")
            .into_owned()
    };
    let tags = Regex::new(r"</?[a-zA-Z][^>]*>|<!--(?s:.*?)-->").ok()?;
    let text = tags.replace_all(&emphasis, "");
    let text = text.replace("&nbsp;", " ").replace('\u{a0}', " ");
    let text = if markdown {
        text
    } else {
        Regex::new(r"\*\*|__|\*|_")
            .ok()?
            .replace_all(&text, "")
            .into_owned()
    };
    let whitespace = Regex::new(r"[ \t]+").ok()?;
    let mut lines = Vec::new();
    for line in text.lines() {
        let line = whitespace.replace_all(line, " ");
        let line = line.trim().trim_matches('|').trim().to_owned();
        lines.push(line);
    }
    let joined = lines.join("\n");
    let repeated = Regex::new(r"\n{3,}").ok()?;
    Some(repeated.replace_all(&joined, "\n\n").trim().to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes_python_response_type_aliases_without_guessing() {
        assert_eq!(normalize_response_type(Some("Q.C.M.")), Some("mcq"));
        assert_eq!(normalize_response_type(Some("QCS")), Some("scq"));
        assert_eq!(normalize_response_type(Some("QROC")), Some("saq"));
        assert_eq!(
            normalize_response_type(Some("combinaison")),
            Some("combination")
        );
        assert_eq!(normalize_response_type(Some("clinical_case")), None);
        assert_eq!(normalize_response_type(None), None);
    }

    #[test]
    fn expands_source_quiz_envelope_and_preserves_existing_metadata() {
        let document = serde_json::json!({
            "id":"bundle-1",
            "name":"Quiz",
            "questions":[{"id":"q1","quizName":"source override"},{"id":"q2"}]
        });
        let rows = extract_question_rows(&document);
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0]["quizName"], "source override");
        assert_eq!(rows[0]["sourceBundleId"], "bundle-1");
        assert_eq!(rows[1]["sourceBundleOrdinal"], 1);
    }

    #[test]
    fn extracts_options_and_correctness_like_python_helper() {
        let row = serde_json::json!({
            "suggestions":[
                {"id":"B","text":"Second","isCorrect":true,"explanation":"Why"},
                {"id":"bad","text":"First","isCorrect":false}
            ]
        });
        let options = extract_options(&row);
        assert_eq!(options[0].label, "B");
        assert!(options[0].is_correct);
        assert_eq!(options[1].label, "C");
        assert_eq!(infer_correct(&options).as_deref(), Some("B"));
    }

    #[test]
    fn cleans_markup_and_entities() {
        assert_eq!(
            clean_to_markdown(Some("<p>A &amp; B</p><p>C</p>")).as_deref(),
            Some("A & B\nC")
        );
        assert_eq!(
            clean_to_pure_text(Some("<strong>Bold</strong> _x_")).as_deref(),
            Some("Bold x")
        );
    }

    #[test]
    fn normalizes_combination_letters_and_deduplicates() {
        assert_eq!(normalize_combination("c aB"), "ABC");
        assert_eq!(
            combination_list(&serde_json::json!(["AB", "BA", "C"])),
            vec!["AB", "C"]
        );
    }
    #[test]
    fn falls_back_to_suggestions_when_local_options_are_empty() {
        let row = serde_json::json!({
            "suggestionsLocal": [],
            "suggestions": [{"id":"A","text":"Fallback","isCorrect":1}]
        });
        let options = extract_options(&row);
        assert_eq!(options.len(), 1);
        assert_eq!(options[0].text, "Fallback");
        assert!(options[0].is_correct);
    }

    #[test]
    fn invalid_option_labels_use_their_position() {
        let row = serde_json::json!({
            "suggestions": [
                {"id":"bad","text":"First"},
                {"id":"Z","text":"Second"}
            ]
        });
        let options = extract_options(&row);
        assert_eq!(
            options
                .iter()
                .map(|option| option.label.as_str())
                .collect::<Vec<_>>(),
            vec!["A", "B"]
        );
    }

    #[test]
    fn extracts_canonical_options_and_correctness_aliases() {
        let row = serde_json::json!({
            "options": [
                {"label":"First","correct":true},
                {"value":"Second","is_correct":false}
            ]
        });
        let options = extract_options(&row);
        assert_eq!(options.len(), 2);
        assert_eq!(options[0].text, "First");
        assert!(options[0].is_correct);
        assert_eq!(options[1].text, "Second");
    }
}
