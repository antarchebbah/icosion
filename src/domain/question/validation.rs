use serde_json::Value;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ResponseType {
    Mcq,
    Scq,
    Combination,
    Saq,
}

impl ResponseType {
    pub fn parse(value: &str) -> Option<Self> {
        match value.trim().to_ascii_lowercase().as_str() {
            "mcq" | "qcm" => Some(Self::Mcq),
            "scq" | "qcs" | "sba" => Some(Self::Scq),
            "combination" | "combinaison" => Some(Self::Combination),
            "saq" | "qroc" => Some(Self::Saq),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ValidationIssue {
    pub code: &'static str,
    pub message: String,
}

/// Validate response rules without rewriting or inventing answer content.
/// The accepted field aliases are deliberately conservative pending source fixtures.
pub fn validate_question(row: &Value) -> Vec<ValidationIssue> {
    let mut issues = Vec::new();
    let response = [
        "responseType",
        "response_type",
        "questionType",
        "question_type",
        "type",
    ]
    .iter()
    .find_map(|key| row.get(*key).and_then(Value::as_str))
    .and_then(|value| super::normalize::normalize_response_type(Some(value)));

    let Some(response) = response else {
        issues.push(ValidationIssue {
            code: "unsupported_response_type",
            message: "missing or unsupported response type".into(),
        });
        return issues;
    };

    if response == "saq" {
        return issues;
    }

    let options = super::normalize::extract_options(row);
    if options.len() < 2 {
        issues.push(ValidationIssue {
            code: "too_few_options",
            message: "choice question requires at least two options".into(),
        });
    }

    let mut labels = options
        .iter()
        .map(|option| option.text.trim().to_lowercase())
        .collect::<Vec<_>>();
    if labels.iter().any(String::is_empty) {
        issues.push(ValidationIssue {
            code: "empty_option",
            message: "each option must have a non-empty display label".into(),
        });
    }
    labels.sort();
    if labels.windows(2).any(|pair| pair[0] == pair[1]) {
        issues.push(ValidationIssue {
            code: "duplicate_option",
            message: "choice question contains duplicate option labels".into(),
        });
    }

    let correct_count = options.iter().filter(|option| option.is_correct).count();
    match response {
        "mcq" if correct_count == 0 => issues.push(ValidationIssue {
            code: "missing_correct_option",
            message: "MCQ requires at least one correct option".into(),
        }),
        "scq" | "combination" if correct_count != 1 => issues.push(ValidationIssue {
            code: "incorrect_correct_option_count",
            message: "SCQ and combination questions require exactly one correct option".into(),
        }),
        _ => {}
    }

    issues
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_source_suggestions_after_normalization() {
        let row = serde_json::json!({
            "responseType": "QCS",
            "suggestionsLocal": [],
            "suggestions": [
                {"id":"A","text":"Option A","isCorrect":1},
                {"id":"B","text":"Option B","isCorrect":0}
            ]
        });
        assert!(validate_question(&row).is_empty());
    }

    #[test]
    fn rejects_multiple_correct_source_suggestions_for_single_choice() {
        let row = serde_json::json!({
            "type": "SBA",
            "suggestions": [
                {"id":"A","text":"Option A","isCorrect":true},
                {"id":"B","text":"Option B","isCorrect":true}
            ]
        });
        assert!(
            validate_question(&row)
                .iter()
                .any(|issue| { issue.code == "incorrect_correct_option_count" })
        );
    }

    #[test]
    fn maps_source_response_codes() {
        assert_eq!(ResponseType::parse("QCM"), Some(ResponseType::Mcq));
        assert_eq!(ResponseType::parse("QCS"), Some(ResponseType::Scq));
        assert_eq!(ResponseType::parse("SBA"), Some(ResponseType::Scq));
        assert_eq!(ResponseType::parse("QROC"), Some(ResponseType::Saq));
        assert_eq!(
            ResponseType::parse("combinaison"),
            Some(ResponseType::Combination)
        );
    }

    #[test]
    fn validates_scq_exactly_one_correct_option() {
        let row = serde_json::json!({
            "type":"QCS",
            "options":[
                {"text":"A","is_correct":true},
                {"text":"B","is_correct":false}
            ]
        });
        assert!(validate_question(&row).is_empty());
    }

    #[test]
    fn flags_mcq_without_correct_option() {
        let row = serde_json::json!({
            "type":"QCM",
            "options":[{"text":"A"},{"text":"B"}]
        });
        assert!(
            validate_question(&row)
                .iter()
                .any(|issue| issue.code == "missing_correct_option")
        );
    }

    #[test]
    fn saq_does_not_require_options_or_explanation() {
        let row = serde_json::json!({"type":"QROC","question":"Explain"});
        assert!(validate_question(&row).is_empty());
    }
}
