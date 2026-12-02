use serde_json::{Map, Value};
use sha2::{Digest, Sha256};
use unicode_normalization::UnicodeNormalization;

/// Match question_snapshot.import_questions_db_to_flutter._compact_revision_payload:
/// recursively drop nulls, NFC-normalize strings, and retain array order.
pub fn compact_revision_payload(value: &Value) -> Value {
    match value {
        Value::Object(object) => {
            let mut normalized = Map::new();
            let mut keys: Vec<_> = object.keys().collect();
            keys.sort();
            for key in keys {
                let value = &object[key];
                if !value.is_null() {
                    normalized.insert(key.clone(), compact_revision_payload(value));
                }
            }
            Value::Object(normalized)
        }
        Value::Array(items) => Value::Array(
            items
                .iter()
                .filter(|item| !item.is_null())
                .map(compact_revision_payload)
                .collect(),
        ),
        Value::String(text) => {
            let normalized: String = text.nfc().collect();
            Value::String(normalized)
        }
        other => other.clone(),
    }
}

/// Python-compatible revision envelope and SHA-256 digest.
/// Callers must supply the exact canonical payload assembled by the content
/// compiler; this function does not infer or normalize question semantics.
pub fn revision_hash(algorithm: &str, payload: &Value) -> Result<String, String> {
    if algorithm.trim().is_empty() {
        return Err("revision algorithm cannot be blank".into());
    }
    let envelope = serde_json::json!({
        "algorithm": algorithm,
        "payload": compact_revision_payload(payload),
    });
    let encoded = serde_json::to_vec(&envelope)
        .map_err(|error| format!("could not encode revision payload: {error}"))?;
    let digest = Sha256::digest(encoded);
    Ok(digest.iter().map(|byte| format!("{byte:02x}")).collect())
}

pub fn clinical_case_revision_hash(
    title: &str,
    vignette_text: Option<&str>,
    language: Option<&str>,
    media_url: Option<&str>,
) -> Result<String, String> {
    revision_hash(
        "clinical-case-revision-v1",
        &serde_json::json!({
            "title": title,
            "vignetteText": vignette_text,
            "language": language,
            "mediaUrl": media_url,
        }),
    )
}

#[cfg(test)]
mod tests {
    use super::{clinical_case_revision_hash, compact_revision_payload, revision_hash};
    use serde_json::json;

    #[test]
    fn clinical_case_hash_matches_python_golden_value() {
        assert_eq!(
            clinical_case_revision_hash(
                "Test case",
                Some("Patient naïve"),
                Some("fr"),
                None,
            )
            .unwrap(),
            "cb3b67cd54335cd2d66faf1d60fce17f8905a630bd864fe7e91d444f7e532b80"
        );
    }

    #[test]
    fn compaction_drops_nulls_normalizes_unicode_and_preserves_array_order() {
        let value = json!({
            "z": null,
            "b": ["e\\u{301}", null, "second"],
            "a": {"empty": null, "value": "café"}
        });
        let compacted = compact_revision_payload(&value);
        assert_eq!(
            compacted,
            json!({"a": {"value": "café"}, "b": ["é", "second"]})
        );
    }

    #[test]
    fn empty_algorithm_is_rejected() {
        assert!(revision_hash(" ", &json!({})).is_err());
    }
}
