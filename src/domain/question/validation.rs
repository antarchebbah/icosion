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
    .find_map(|key| row.get(*key).and_then(Value::as_str));

    let Some(response) = response.and_then(ResponseType::parse) else {
        issues.push(ValidationIssue {
            code: "unsupported_response_type",
            message: "missing or unsupported response type".into(),
        });
        return issues;
    };

    if response == ResponseType::Saq {
        return issues;
    }

    let options = ["options", "answers", "choices"]
        .iter()
        .find_map(|key| row.get(*key).and_then(Value::as_array));

    let Some(options) = options else {
        issues.push(ValidationIssue {
            code: "missing_options",
            message: "choice question must contain an options/answers/choices array".into(),
        });
        return issues;
    };

    if options.len() < 2 {
        issues.push(ValidationIssue {
            code: "too_few_options",
            message: "choice question requires at least two options".into(),
        });
    }

    let mut labels = Vec::with_capacity(options.len());
    let mut correct_count = 0;
    for option in options {
        let label = match option {
            Value::String(text) => text.trim().to_owned(),
            Value::Object(object) => ["text", "label", "value", "content"]
                .iter()
                .find_map(|key| object.get(*key).and_then(Value::as_str))
                .unwrap_or("")
                .trim()
                .to_owned(),
            _ => String::new(),
        };
        if label.is_empty() {
            issues.push(ValidationIssue {
                code: "empty_option",
                message: "each option must have a non-empty display label".into(),
            });
        }
        labels.push(label.to_lowercase());

        let is_correct = option.as_object().is_some_and(|object| {
            ["isCorrect", "is_correct", "correct"]
                .iter()
                .any(|key| object.get(*key).and_then(Value::as_bool) == Some(true))
        });
        if is_correct {
            correct_count += 1;
        }
    }

    labels.sort();
    if labels.windows(2).any(|pair| pair[0] == pair[1]) {
        issues.push(ValidationIssue {
            code: "duplicate_option",
            message: "choice question contains duplicate option labels".into(),
        });
    }

    match response {
        ResponseType::Mcq if correct_count == 0 => issues.push(ValidationIssue {
            code: "missing_correct_option",
            message: "MCQ requires at least one correct option".into(),
        }),
        ResponseType::Scq | ResponseType::Combination if correct_count != 1 => {
            issues.push(ValidationIssue {
                code: "incorrect_correct_option_count",
                message: "SCQ and combination questions require exactly one correct option".into(),
            });
        }
        _ => {}
    }

    issues
}

#[cfg(test)]
mod tests {
    use super::*;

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
