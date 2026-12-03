use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::domain::question::{canonical_component, clinical_case_identity, question_identity};
use crate::domain::revision::clinical_case_revision_hash;
use crate::domain::text::{clean_to_pure_text, contains_html_markup};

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

/// Explicit identity policy loaded from the same registry JSON used by Python.
/// Alias sources must be temporary IDs and targets must be durable IDs.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct ClinicalCaseIdentityRegistry {
    #[serde(default = "default_source_authority", rename = "sourceAuthority")]
    pub source_authority: String,
    #[serde(default, rename = "allowedTemporaryClinicalCaseIds")]
    pub allowed_temporary_ids: Vec<String>,
    #[serde(default, rename = "temporaryClinicalCaseIdAliases")]
    pub temporary_id_aliases: BTreeMap<String, String>,
}

fn default_source_authority() -> String {
    "icosion-legacy-algiers".to_owned()
}

impl Default for ClinicalCaseIdentityRegistry {
    fn default() -> Self {
        Self {
            source_authority: default_source_authority(),
            allowed_temporary_ids: Vec::new(),
            temporary_id_aliases: BTreeMap::new(),
        }
    }
}

impl ClinicalCaseIdentityRegistry {
    pub fn validate(&self) -> Result<(), String> {
        canonical_component(&Value::String(self.source_authority.clone()))?;
        for (source, target) in &self.temporary_id_aliases {
            let source = canonical_component(&Value::String(source.clone()))?;
            let target = canonical_component(&Value::String(target.clone()))?;
            if !source.starts_with("temp-master-") {
                return Err(format!(
                    "temporary clinical-case alias source must start with 'temp-master-': {source}"
                ));
            }
            if target.starts_with("temp-master-") || source == target {
                return Err(format!(
                    "temporary clinical-case alias must resolve to a stable ID: {source} -> {target}"
                ));
            }
        }
        for value in &self.allowed_temporary_ids {
            let value = canonical_component(&Value::String(value.clone()))?;
            if !value.starts_with("temp-master-") {
                return Err(format!(
                    "approved temporary clinical-case ID must start with 'temp-master-': {value}"
                ));
            }
        }
        Ok(())
    }

    fn resolve(&self, raw: &str) -> Result<String, String> {
        let raw = canonical_component(&Value::String(raw.to_owned()))?;
        if raw.starts_with("temp-master-")
            && !self.allowed_temporary_ids.contains(&raw)
            && !self.temporary_id_aliases.contains_key(&raw)
        {
            return Err(format!(
                "temporary clinical-case ID is not registry-approved: {raw}"
            ));
        }
        Ok(self.temporary_id_aliases.get(&raw).cloned().unwrap_or(raw))
    }
}

fn raw_case_key(row: &Value) -> Option<String> {
    [
        "masterId",
        "masterID",
        "clinicalCaseSourceKey",
        "clinical_case_source_key",
        "Cas",
        "cas",
    ]
    .iter()
    .find_map(|key| {
        row.get(*key).and_then(|value| {
            let text = match value {
                Value::String(text) => text.replace('\0', "").trim().to_owned(),
                Value::Number(number) => number.to_string(),
                _ => return None,
            };
            (!text.is_empty()).then_some(text)
        })
    })
}

fn vignette(row: &Value) -> Option<String> {
    ["casContent", "caseContent", "clinicalCase", "clinical_case"]
        .iter()
        .find_map(|key| {
            row.get(*key).and_then(|value| match value {
                Value::String(text) => Some(text.as_str()),
                _ => None,
            })
        })
        .and_then(|text| clean_to_pure_text(Some(text)))
        .map(|text| text.trim().to_owned())
        .filter(|text| !text.is_empty())
}

fn content_shaped_key(value: &str) -> bool {
    contains_html_markup(Some(value)) || value.contains('\n') || value.chars().count() > 256
}

/// Resolve question-source-key -> canonical clinical-case UUID using only
/// evidence-backed vignette aliases. Distinct durable IDs are never merged
/// solely because their vignette text happens to match.
pub fn resolve_clinical_case_identities(
    rows: &[Value],
    registry: &ClinicalCaseIdentityRegistry,
) -> Result<BTreeMap<String, Option<String>>, String> {
    registry.validate()?;
    let mut resolved = BTreeMap::new();
    let mut seen = std::collections::BTreeSet::new();
    let mut by_vignette =
        BTreeMap::<String, Vec<(String, Option<String>, Option<String>, Option<u32>)>>::new();
    let mut unresolved_content_keys = Vec::new();

    for (index, row) in rows.iter().enumerate() {
        let external_id = row.get("id").cloned().unwrap_or_else(|| json!(index));
        let question_key = question_identity(&registry.source_authority, &external_id)?.to_string();
        if !seen.insert(question_key.clone()) {
            continue;
        }
        let raw = raw_case_key(row);
        let text = vignette(row);
        let malformed = raw.as_deref().is_some_and(content_shaped_key);
        let identity = if let Some(raw_key) = raw.as_deref().filter(|_| !malformed) {
            let canonical = registry.resolve(raw_key)?;
            Some(
                clinical_case_identity(&registry.source_authority, &Value::String(canonical))?
                    .to_string(),
            )
        } else {
            None
        };
        if malformed {
            unresolved_content_keys.push(question_key.clone());
        }
        resolved.insert(question_key.clone(), identity.clone());
        if let Some(text) = text {
            let total = row
                .get("casClinik")
                .and_then(|value| value.as_str())
                .and_then(parse_case_total);
            by_vignette
                .entry(text)
                .or_default()
                .push((question_key, raw, identity, total));
        }
    }

    for entries in by_vignette.values() {
        let malformed: Vec<_> = entries
            .iter()
            .filter(|entry| entry.1.as_deref().is_some_and(content_shaped_key))
            .collect();
        if malformed.is_empty() {
            continue;
        }
        let durable: std::collections::BTreeSet<_> = entries
            .iter()
            .filter_map(|entry| entry.1.as_deref().filter(|key| !content_shaped_key(key)))
            .collect();
        let totals: std::collections::BTreeSet<_> =
            entries.iter().filter_map(|entry| entry.3).collect();
        if durable.len() != 1 || totals.len() > 1 {
            continue;
        }
        let canonical = registry.resolve(durable.iter().next().expect("one durable key"))?;
        let case_id =
            clinical_case_identity(&registry.source_authority, &Value::String(canonical))?
                .to_string();
        for entry in entries {
            if entry.1.as_deref() == durable.iter().next().copied()
                || entry.1.as_deref().is_some_and(content_shaped_key)
            {
                resolved.insert(entry.0.clone(), Some(case_id.clone()));
                unresolved_content_keys.retain(|key| key != &entry.0);
            }
        }
    }
    if !unresolved_content_keys.is_empty() {
        unresolved_content_keys.sort();
        return Err(format!(
            "content-shaped clinical-case IDs could not be resolved to a durable source ID for questions: {}",
            unresolved_content_keys
                .iter()
                .take(5)
                .cloned()
                .collect::<Vec<_>>()
                .join(", ")
        ));
    }
    for (index, row) in rows.iter().enumerate() {
        if vignette(row).is_some() && raw_case_key(row).is_none() {
            let external_id = row.get("id").cloned().unwrap_or_else(|| json!(index));
            let question_key =
                question_identity(&registry.source_authority, &external_id)?.to_string();
            return Err(format!(
                "clinical case for question {question_key} has a vignette but no source ID"
            ));
        }
    }
    Ok(resolved)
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
    fn resolves_only_evidence_backed_content_shaped_aliases() {
        use super::{ClinicalCaseIdentityRegistry, resolve_clinical_case_identities};
        let rows = vec![
            json!({"id":"1","masterId":"durable-1","casContent":"Shared vignette","casClinik":"1/2"}),
            json!({"id":"2","masterId":"<p>Shared vignette</p>","casContent":"Shared vignette","casClinik":"2/2"}),
        ];
        let resolved =
            resolve_clinical_case_identities(&rows, &ClinicalCaseIdentityRegistry::default())
                .unwrap();
        assert_eq!(
            resolved
                .values()
                .collect::<std::collections::BTreeSet<_>>()
                .len(),
            1
        );
    }

    #[test]
    fn refuses_ambiguous_content_shaped_case_aliases() {
        use super::{ClinicalCaseIdentityRegistry, resolve_clinical_case_identities};
        let rows = vec![
            json!({"id":"1","masterId":"durable-1","casContent":"Shared","casClinik":"1/2"}),
            json!({"id":"2","masterId":"durable-2","casContent":"Shared","casClinik":"2/2"}),
            json!({"id":"3","masterId":"<p>Shared</p>","casContent":"Shared","casClinik":"3/3"}),
        ];
        assert!(
            resolve_clinical_case_identities(&rows, &ClinicalCaseIdentityRegistry::default())
                .is_err()
        );
    }

    #[test]
    fn validates_temporary_case_alias_registry() {
        use super::ClinicalCaseIdentityRegistry;
        let registry = ClinicalCaseIdentityRegistry {
            temporary_id_aliases: BTreeMap::from([("temp-master-1".into(), "stable-1".into())]),
            ..ClinicalCaseIdentityRegistry::default()
        };
        assert!(registry.validate().is_ok());
        let invalid = ClinicalCaseIdentityRegistry {
            temporary_id_aliases: BTreeMap::from([(
                "temp-master-1".into(),
                "temp-master-2".into(),
            )]),
            ..ClinicalCaseIdentityRegistry::default()
        };
        assert!(invalid.validate().is_err());
    }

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
