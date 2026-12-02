use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use unicode_normalization::UnicodeNormalization;
use uuid::Uuid;

/// Identity epoch 2 namespaces, kept byte-for-byte compatible with
/// question_snapshot/content_identity.py.
fn question_namespace() -> Uuid {
    let root = Uuid::new_v5(&Uuid::NAMESPACE_URL, b"urn:icosion:content-identity:v2");
    Uuid::new_v5(&root, b"question")
}

fn clinical_case_namespace() -> Uuid {
    let root = Uuid::new_v5(&Uuid::NAMESPACE_URL, b"urn:icosion:content-identity:v2");
    Uuid::new_v5(&root, b"clinical-case")
}

/// Normalize an identity component exactly as the Python compiler does:
/// reject null/bool/floats, stringify integers, trim whitespace, and NFC-normalize.
pub fn canonical_component(value: &Value) -> Result<String, String> {
    let text = match value {
        Value::String(value) => value.clone(),
        Value::Number(value) if value.is_i64() || value.is_u64() => value.to_string(),
        _ => return Err(format!("invalid identity component: {value}")),
    };
    let normalized: String = text.trim().nfc().collect();
    if normalized.is_empty() {
        return Err("identity component cannot be blank".into());
    }
    Ok(normalized)
}

/// Stable question identity compatible with the existing identity epoch 2
/// Python implementation. Collection ID and language are intentionally absent.
pub fn question_identity(source_authority: &str, external_id: &Value) -> Result<Uuid, String> {
    let authority = canonical_component(&Value::String(source_authority.to_owned()))?;
    let external_id = canonical_component(external_id)?;
    let name = serde_json::to_vec(&[authority, external_id])
        .map_err(|error| format!("could not encode question identity: {error}"))?;
    Ok(Uuid::new_v5(&question_namespace(), &name))
}

/// Stable clinical-case identity compatible with the Python compiler.
/// Source-key precedence and blank-value handling mirror the Python compiler.
pub fn clinical_case_identity(
    source_authority: &str,
    external_case_id: &Value,
) -> Result<Uuid, String> {
    let authority = canonical_component(&Value::String(source_authority.to_owned()))?;
    let external_id = canonical_component(external_case_id)?;
    let name = serde_json::to_vec(&[authority, external_id])
        .map_err(|error| format!("could not encode clinical-case identity: {error}"))?;
    Ok(Uuid::new_v5(&clinical_case_namespace(), &name))
}
