//! Stable content identities compatible with question_snapshot/content_identity.py.
//!
//! Do not change namespaces or canonicalization without an identity-epoch migration.
use serde_json::Value;
use unicode_normalization::UnicodeNormalization;
use uuid::Uuid;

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

pub fn canonical_component(value: &Value) -> Result<String, IdentityError> {
    let raw = match value {
        Value::String(value) => value.clone(),
        Value::Number(value) if value.is_i64() || value.is_u64() => value.to_string(),
        Value::Null => return Err(IdentityError::Missing),
        Value::Bool(_) | Value::Number(_) | Value::Array(_) | Value::Object(_) => {
            return Err(IdentityError::InvalidType);
        }
    };
    let canonical: String = raw.nfc().collect();
    let canonical = canonical.trim().to_owned();
    if canonical.is_empty() {
        return Err(IdentityError::Blank);
    }
    Ok(canonical)
}

pub fn question_source_id(row: &Value) -> Result<String, IdentityError> {
    let object = row.as_object().ok_or(IdentityError::InvalidType)?;
    for key in ["id", "sourceId", "source_id"] {
        if let Some(value) = object.get(key) {
            if value.is_null() || value.as_str().is_some_and(|text| text.trim().is_empty()) {
                continue;
            }
            return canonical_component(value);
        }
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
mod tests {
    use super::*;

    #[test]
    fn question_uuid_matches_python_identity_v2_fixture() {
        assert_eq!(
            question_uuid("icosion-legacy-algiers", "123").unwrap(),
            "061c52fc-5e5f-59f3-9125-3a3335663d8a"
        );
    }

    #[test]
    fn accepts_supported_source_id_aliases_and_integer_ids() {
        assert_eq!(
            question_source_id(&serde_json::json!({"source_id": " q-1 "})).unwrap(),
            "q-1"
        );
        assert_eq!(
            question_source_id(&serde_json::json!({"sourceId": 42})).unwrap(),
            "42"
        );
    }

    #[test]
    fn rejects_missing_boolean_float_and_blank_ids() {
        assert_eq!(
            question_source_id(&serde_json::json!({"text": "x"})),
            Err(IdentityError::Missing)
        );
        assert_eq!(
            question_source_id(&serde_json::json!({"id": true})),
            Err(IdentityError::InvalidType)
        );
        assert_eq!(
            question_source_id(&serde_json::json!({"id": 1.5})),
            Err(IdentityError::InvalidType)
        );
        assert_eq!(
            question_source_id(&serde_json::json!({"id": "  "})),
            Err(IdentityError::Blank)
        );
    }
}
