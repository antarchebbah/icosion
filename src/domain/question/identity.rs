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

/// Compiler-compatible identity errors and source-row identity helpers.
pub const IDENTITY_EPOCH: u32 = 2;
pub const ROOT_NAMESPACE: &str = "aca61d36-99ac-5527-b219-d72b95146fef";
pub const QUESTION_NAMESPACE: &str = "9f4d6644-3747-5e7c-98ec-399dc9bb0257";
pub const CATEGORY_NAMESPACE: &str = "aca2ea32-0aff-5481-94eb-e076a10864b2";
pub const SUBCATEGORY_NAMESPACE: &str = "193e3b4d-7472-5b53-9bdc-87d0bcba28fd";
pub const CLINICAL_CASE_NAMESPACE: &str = "35d017be-9997-5071-98f2-1bc2fc61ae0e";
pub const OPTION_NAMESPACE: &str = "3cd3fe96-57a8-512b-b160-b18564ec662c";
pub const SOURCE_QUIZ_NAMESPACE: &str = "b762b6aa-7629-5dc7-bce0-35565062bff3";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum IdentityError {
    Missing,
    InvalidType,
    Blank,
}

impl std::fmt::Display for IdentityError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Missing => write!(f, "source question ID is missing"),
            Self::InvalidType => write!(f, "identity component must be a string or integer"),
            Self::Blank => write!(f, "identity component cannot be blank"),
        }
    }
}
impl std::error::Error for IdentityError {}

pub fn question_source_id(row: &Value) -> Result<String, IdentityError> {
    let object = row.as_object().ok_or(IdentityError::InvalidType)?;
    for key in ["id", "sourceId", "source_id"] {
        let Some(value) = object.get(key) else {
            continue;
        };
        if value.is_null()
            || matches!(value, Value::String(text) if text.trim().is_empty())
        {
            continue;
        }
        return canonical_component(value).map_err(|_| IdentityError::InvalidType);
    }
    Err(IdentityError::Missing)
}

pub fn stable_uuid(namespace: &str, components: &[&str]) -> Result<String, IdentityError> {
    let namespace = Uuid::parse_str(namespace).map_err(|_| IdentityError::InvalidType)?;
    let canonical = serde_json::to_vec(components).map_err(|_| IdentityError::InvalidType)?;
    Ok(Uuid::new_v5(&namespace, &canonical).to_string())
}

pub fn question_uuid(source_authority: &str, external_id: &str) -> Result<String, IdentityError> {
    stable_uuid(QUESTION_NAMESPACE, &[source_authority, external_id])
}


#[cfg(test)]
mod identity_fallback_tests {
    use super::question_source_id;

    #[test]
    fn blank_or_null_primary_id_falls_back_to_next_alias() {
        let row = serde_json::json!({
            "id": "   ",
            "sourceId": "  q-source  ",
            "source_id": "ignored"
        });
        assert_eq!(question_source_id(&row).unwrap(), "q-source");

        let row = serde_json::json!({
            "id": null,
            "source_id": "q-legacy"
        });
        assert_eq!(question_source_id(&row).unwrap(), "q-legacy");
    }

    #[test]
    fn invalid_nonblank_primary_id_does_not_fall_through() {
        let row = serde_json::json!({
            "id": false,
            "sourceId": "q-source"
        });
        assert!(question_source_id(&row).is_err());
    }
}
