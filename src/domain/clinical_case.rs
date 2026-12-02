use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::domain::revision::clinical_case_revision_hash;

/// Aggregated case payload using the same field precedence as the Python
/// compiler. Case identity resolution is intentionally supplied by the caller
/// after applying the reviewed registry aliases.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct ClinicalCasePayload {
    pub source_key: String,
    pub revision_hash: String,
    pub title: String,
    pub vignette_text: Option<String>,
    pub language: Option<String>,
    pub declared_questions_count: Option<u32>,
    pub member_count: usize,
}

pub fn aggregate_clinical_cases(
    rows: &[Value],
    resolved_case_keys: &BTreeMap<usize, String>,
) -> Result<BTreeMap<String, ClinicalCasePayload>, String> {
    let mut grouped = BTreeMap::<String, Vec<&Value>>::new();
    for (index, case_key) in resolved_case_keys {
        let row = rows
            .get(*index)
            .ok_or_else(|| format!("case membership row index {index} is out of range"))?;
        grouped.entry(case_key.clone()).or_default().push(row);
    }

    let mut output = BTreeMap::new();
    for (source_key, members) in grouped {
        let explicit_title = members
            .iter()
            .find_map(|row| first_text(row, &["caseTitle", "clinicalCaseTitle"]));
        let mut vignettes: Vec<String> = members
            .iter()
            .filter_map(|row| {
                first_text(
                    row,
                    &["casContent", "caseContent", "clinicalCase", "clinical_case"],
                )
            })
            .collect();
        vignettes.sort_by(|a, b| (b.len(), b).cmp(&(a.len(), a)));
        let vignette_text = vignettes.into_iter().next();
        let language = members
            .iter()
            .find_map(|row| first_text(row, &["contentLanguage", "language", "originalLanguage"]));
        let declared_questions_count = members.iter().find_map(|row| {
            let label = first_text(row, &["casClinik"])?;
            parse_case_total(&label)
        });
        let title = explicit_title.unwrap_or_else(|| {
            vignette_text
                .as_deref()
                .unwrap_or(&source_key)
                .lines()
                .next()
                .unwrap_or(&source_key)
                .chars()
                .take(160)
                .collect()
        });
        let revision_hash = clinical_case_revision_hash(
            &title,
            vignette_text.as_deref(),
            language.as_deref(),
            None,
        )?;
        output.insert(
            source_key.clone(),
            ClinicalCasePayload {
                source_key,
                revision_hash,
                title,
                vignette_text,
                language,
                declared_questions_count,
                member_count: members.len(),
            },
        );
    }
    Ok(output)
}

fn first_text(row: &Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        let value = row.get(*key)?;
        let text = match value {
            Value::String(value) => value.clone(),
            Value::Number(value) => value.to_string(),
            _ => return None,
        };
        let text = text.replace('\0', "").trim().to_owned();
        (!text.is_empty()).then_some(text)
    })
}

fn parse_case_total(label: &str) -> Option<u32> {
    let bytes = label.as_bytes();
    for slash in 0..bytes.len() {
        if bytes[slash] != b'/' {
            continue;
        }
        let mut end = slash + 1;
        while end < bytes.len() && bytes[end].is_ascii_whitespace() {
            end += 1;
        }
        let start = end;
        while end < bytes.len() && bytes[end].is_ascii_digit() {
            end += 1;
        }
        if end > start {
            return label[start..end]
                .parse::<u32>()
                .ok()
                .filter(|value| *value > 0);
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::aggregate_clinical_cases;
    use serde_json::json;
    use std::collections::BTreeMap;

    #[test]
    fn aggregates_shared_vignette_and_uses_python_title_precedence() {
        let rows = vec![
            json!({"id":"1","type":"QCM","caseTitle":"Explicit case","casContent":"Short vignette","casClinik":"1/3","language":"fr"}),
            json!({"id":"2","type":"QCM","casContent":"A longer shared clinical vignette","casClinik":"2/3","language":"fr"}),
        ];
        let memberships = BTreeMap::from([(0, "case-key".to_owned()), (1, "case-key".to_owned())]);
        let cases = aggregate_clinical_cases(&rows, &memberships).unwrap();
        let case = &cases["case-key"];
        assert_eq!(case.title, "Explicit case");
        assert_eq!(
            case.vignette_text.as_deref(),
            Some("A longer shared clinical vignette")
        );
        assert_eq!(case.declared_questions_count, Some(3));
        assert_eq!(case.member_count, 2);
    }

    #[test]
    fn parses_declared_total_from_embedded_case_label() {
        let rows = vec![json!({"casContent":"Vignette","casClinik":"Question 3 / 5"})];
        let memberships = BTreeMap::from([(0, "case".to_owned())]);
        let cases = aggregate_clinical_cases(&rows, &memberships).unwrap();
        assert_eq!(cases["case"].declared_questions_count, Some(5));
    }

    #[test]
    fn invalid_membership_index_is_reported_not_ignored() {
        let memberships = BTreeMap::from([(9, "missing".to_owned())]);
        assert!(aggregate_clinical_cases(&[], &memberships).is_err());
    }
}
