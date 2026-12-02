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

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SourceSnapshot {
    #[serde(default)]
    pub collections: Vec<SourceCollection>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SourceCollection {
    pub id: Value,
    pub name: String,
    #[serde(rename = "type", default)]
    pub collection_type: Option<String>,
    #[serde(rename = "questionsCount", default)]
    pub questions_count: Option<u64>,
    pub data: CollectionData,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CollectionData {
    #[serde(default)]
    pub modules: Vec<Value>,
    #[serde(default)]
    pub questions: Vec<SourceQuestion>,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct SourceQuestion {
    pub id: Value,
    #[serde(rename = "type", default)]
    pub source_type: Option<String>,
    #[serde(default)]
    pub language: Option<String>,
    #[serde(default)]
    pub text: Option<Value>,
    #[serde(default)]
    pub explanation: Option<Value>,
    #[serde(default)]
    pub suggestions: Vec<Value>,
    #[serde(rename = "casClinik", default)]
    pub case_position: Option<String>,
    #[serde(rename = "casContent", default)]
    pub case_content: Option<Value>,
    #[serde(rename = "masterId", alias = "masterID", default)]
    pub master_id: Option<Value>,
    #[serde(rename = "Cas", alias = "cas", default)]
    pub case_id: Option<Value>,
    #[serde(
        rename = "clinicalCaseSourceKey",
        alias = "clinical_case_source_key",
        default
    )]
    pub clinical_case_source_key: Option<Value>,
    #[serde(rename = "isMasterCase", default)]
    pub is_master_case: Option<bool>,
    #[serde(rename = "isCaseGroupQuestion", default)]
    pub is_case_group_question: Option<bool>,
    #[serde(default)]
    pub translation: Option<Value>,
    #[serde(rename = "categoryId", default)]
    pub category_id: Option<Value>,
    #[serde(rename = "subcategoryId", default)]
    pub subcategory_id: Option<Value>,
    #[serde(flatten)]
    pub extra: BTreeMap<String, Value>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ResponseType {
    #[serde(rename = "scq")]
    SingleCorrect,
    #[serde(rename = "mcq")]
    MultipleCorrect,
    #[serde(rename = "combination")]
    Combination,
    #[serde(rename = "saq")]
    ShortAnswer,
}

impl ResponseType {
    /// Canonical persisted code used by the existing content contract.
    pub const fn as_code(self) -> &'static str {
        match self {
            Self::SingleCorrect => "scq",
            Self::MultipleCorrect => "mcq",
            Self::Combination => "combination",
            Self::ShortAnswer => "saq",
        }
    }

    /// Normalize source labels without guessing when the source type is absent
    /// or unsupported.
    pub fn from_source(value: &str) -> Option<Self> {
        let key: String = value
            .chars()
            .filter(|character| character.is_ascii_alphanumeric())
            .flat_map(char::to_lowercase)
            .collect();

        match key.as_str() {
            "qcs" | "scq" | "sba" | "single" | "singlechoice" | "singlebestanswer" => {
                Some(Self::SingleCorrect)
            }
            "qcm" | "mcq" | "multi" | "multiple" | "multiplechoice" | "multiplecorrectchoice" => {
                Some(Self::MultipleCorrect)
            }
            "combinaison" | "combination" => Some(Self::Combination),
            "qroc" | "saq" | "short" | "shortanswer" => Some(Self::ShortAnswer),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct CasePosition {
    pub position: u32,
    pub total: Option<u32>,
}

impl SourceQuestion {
    /// Preserve the source's explicit case-group key. Do not derive a group
    /// from matching vignette text or from question order.
    pub fn clinical_case_source_id(&self) -> Option<&Value> {
        fn non_blank(value: &Value) -> bool {
            match value {
                Value::String(text) => !text.trim().is_empty(),
                Value::Number(_) => true,
                _ => false,
            }
        }

        // Empty strings are common in non-case source rows. Treat them as
        // absent, and prefer the explicit masterId relationship when present.
        self.master_id
            .as_ref()
            .filter(|value| non_blank(value))
            .or_else(|| {
                self.clinical_case_source_key
                    .as_ref()
                    .filter(|value| non_blank(value))
            })
            .or_else(|| self.case_id.as_ref().filter(|value| non_blank(value)))
    }

    pub fn is_clinical_case_member(&self) -> bool {
        self.is_case_group_question == Some(true)
            || self.is_master_case == Some(true)
            || self.clinical_case_source_id().is_some()
    }

    pub fn clinical_case_identity(&self, source_authority: &str) -> Result<Option<Uuid>, String> {
        self.clinical_case_source_id()
            .map(|id| clinical_case_identity(source_authority, id))
            .transpose()
    }

    pub fn parsed_case_position(&self) -> Option<CasePosition> {
        let raw = self.case_position.as_deref()?.trim();
        if raw.is_empty() {
            return None;
        }
        let bytes = raw.as_bytes();
        for start in 0..bytes.len() {
            if !bytes[start].is_ascii_digit() {
                continue;
            }
            let mut cursor = start;
            while cursor < bytes.len() && bytes[cursor].is_ascii_digit() {
                cursor += 1;
            }
            let position = raw[start..cursor].parse::<u32>().ok()?;
            let mut separator = cursor;
            while separator < bytes.len() && bytes[separator].is_ascii_whitespace() {
                separator += 1;
            }
            if separator < bytes.len() && bytes[separator] == b'/' {
                separator += 1;
                while separator < bytes.len() && bytes[separator].is_ascii_whitespace() {
                    separator += 1;
                }
                let total_start = separator;
                while separator < bytes.len() && bytes[separator].is_ascii_digit() {
                    separator += 1;
                }
                if separator > total_start {
                    let total = raw[total_start..separator].parse::<u32>().ok()?;
                    return Some(CasePosition {
                        position,
                        total: Some(total),
                    });
                }
            }
        }
        let position = raw.parse::<u32>().ok()?;
        Some(CasePosition {
            position,
            total: None,
        })
    }
}

impl SourceSnapshot {
    /// The reviewed Algiers export is a root-level array of quiz collections.
    /// Each collection owns its questions under data.questions.
    pub fn parse(json: &str) -> Result<Self, String> {
        let value: Value =
            serde_json::from_str(json).map_err(|error| format!("invalid source JSON: {error}"))?;
        let collections = match value {
            Value::Array(collections) => collections,
            _ => return Err("source root must be an array of quiz collections".to_owned()),
        };
        let mut parsed = Vec::with_capacity(collections.len());
        for (index, collection) in collections.into_iter().enumerate() {
            let item: SourceCollection = serde_json::from_value(collection)
                .map_err(|error| format!("invalid quiz collection at index {index}: {error}"))?;
            parsed.push(item);
        }
        Ok(Self {
            collections: parsed,
        })
    }

    pub fn question_count(&self) -> usize {
        self.collections
            .iter()
            .map(|collection| collection.data.questions.len())
            .sum()
    }

    /// Iterate without flattening away the owning collection or source ordinal.
    pub fn question_occurrences(
        &self,
    ) -> impl Iterator<Item = (&SourceCollection, usize, &SourceQuestion)> {
        self.collections.iter().flat_map(|collection| {
            collection
                .data
                .questions
                .iter()
                .enumerate()
                .map(move |(ordinal, question)| (collection, ordinal, question))
        })
    }
}

#[cfg(test)]
mod tests {
    use super::{CasePosition, ResponseType, SourceSnapshot, question_identity};
    use serde_json::json;

    const AUTHORITY: &str = "icosion-legacy-algiers";

    #[test]
    fn audits_reviewed_algiers_quizzes1_source_when_available() {
        use std::collections::HashMap;

        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("question_snapshot/data/algiers/algiers_quizzes1.json");
        if !path.exists() {
            // Small downstream builds may omit the large source fixture.
            return;
        }

        let json = std::fs::read_to_string(path).expect("read Algiers source fixture");
        let parsed = SourceSnapshot::parse(&json).expect("parse Algiers source fixture");
        assert_eq!(parsed.collections.len(), 2);
        assert_eq!(parsed.question_count(), 4_170);
        assert_eq!(
            parsed
                .collections
                .iter()
                .map(|c| c.data.modules.len())
                .sum::<usize>(),
            53
        );

        let mut types = HashMap::<String, usize>::new();
        let mut languages = HashMap::<String, usize>::new();
        let mut occurrences = HashMap::<String, Vec<String>>::new();
        let mut canonical_ids = HashMap::<String, String>::new();
        let mut case_members = 0usize;

        for (collection, _, question) in parsed.question_occurrences() {
            *types
                .entry(question.source_type.clone().unwrap_or_default())
                .or_default() += 1;
            *languages
                .entry(question.language.clone().unwrap_or_default())
                .or_default() += 1;
            let raw_id = question.id.to_string().trim_matches('"').to_owned();
            let canonical_id = question_identity(AUTHORITY, &question.id)
                .expect("canonical question identity")
                .to_string();
            if let Some(previous) = canonical_ids.insert(raw_id.clone(), canonical_id.clone()) {
                assert_eq!(
                    previous, canonical_id,
                    "identity mismatch for duplicate {raw_id}"
                );
            }
            occurrences
                .entry(raw_id)
                .or_default()
                .push(collection.id.to_string().trim_matches('"').to_owned());
            if question.is_clinical_case_member() {
                case_members += 1;
            }
        }

        assert_eq!(types.get("QCS"), Some(&2_195));
        assert_eq!(types.get("QCM"), Some(&1_190));
        assert_eq!(types.get("Combinaison"), Some(&527));
        assert_eq!(types.get("QROC"), Some(&258));
        assert_eq!(languages.get("fr"), Some(&4_170));
        assert_eq!(case_members, 875);
        assert_eq!(canonical_ids.len(), 4_165);

        let duplicate_ids: Vec<_> = occurrences
            .iter()
            .filter(|(_, collections)| collections.len() > 1)
            .map(|(id, _)| id.as_str())
            .collect();
        let mut duplicate_ids = duplicate_ids;
        duplicate_ids.sort_unstable();
        assert_eq!(
            duplicate_ids,
            vec!["520468", "520469", "520470", "520471", "520472"]
        );
        for id in duplicate_ids {
            assert_eq!(occurrences[id].len(), 2);
            assert_ne!(occurrences[id][0], occurrences[id][1]);
        }
    }

    #[test]
    fn parses_nested_collection_questions_and_keeps_provenance() {
        let source = json!([
            {
                "id": "collection-a",
                "name": "Externat biologie",
                "type": "quiz",
                "questionsCount": 1,
                "data": {
                    "modules": [],
                    "questions": [{"id": "520468", "type": "QCS", "language": "fr"}]
                }
            },
            {
                "id": "collection-b",
                "name": "Externat 2026, 2027",
                "type": "quiz",
                "questionsCount": 1,
                "data": {
                    "modules": [],
                    "questions": [{"id": "520468", "type": "QCS", "language": "fr"}]
                }
            }
        ]);

        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        assert_eq!(parsed.question_count(), 2);
        let occurrences: Vec<_> = parsed.question_occurrences().collect();
        assert_eq!(occurrences.len(), 2);
        assert_eq!(occurrences[0].0.name, "Externat biologie");
        assert_eq!(occurrences[1].0.name, "Externat 2026, 2027");
        assert_eq!(occurrences[0].2.id, occurrences[1].2.id);
    }

    #[test]
    fn repeated_id_has_same_identity_across_collections() {
        let first = question_identity(AUTHORITY, &json!("520468")).unwrap();
        let second = question_identity(AUTHORITY, &json!("520468")).unwrap();
        assert_eq!(first, second);
    }

    #[test]
    fn identity_matches_python_epoch_two_golden_value() {
        assert_eq!(
            question_identity(AUTHORITY, &json!("520468"))
                .unwrap()
                .to_string(),
            "b19520f6-23bd-5303-a040-e539936ae6c5"
        );
    }

    #[test]
    fn clinical_case_group_and_position_are_preserved() {
        let source = json!([{
            "id": "collection",
            "name": "Test",
            "data": {
                "questions": [{
                    "id": "520470",
                    "masterId": "520468",
                    "Cas": "520468",
                    "casClinik": "3/5",
                    "casContent": "Shared vignette",
                    "isCaseGroupQuestion": true
                }]
            }
        }]);
        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        let question = &parsed.collections[0].data.questions[0];
        assert_eq!(question.clinical_case_source_id(), Some(&json!("520468")));
        assert!(question.is_clinical_case_member());
        assert_eq!(
            question.parsed_case_position(),
            Some(CasePosition {
                position: 3,
                total: Some(5)
            })
        );
        assert!(
            question
                .clinical_case_identity(AUTHORITY)
                .unwrap()
                .is_some()
        );
        assert_eq!(question.case_content, Some(json!("Shared vignette")));
    }

    #[test]
    fn empty_case_fields_do_not_create_false_case_membership() {
        let source = json!([{
            "id": "collection",
            "name": "Test",
            "data": {
                "questions": [{
                    "id": "plain-question",
                    "Cas": "",
                    "casClinik": "",
                    "isMasterCase": false,
                    "isCaseGroupQuestion": false
                }]
            }
        }]);
        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        let question = &parsed.collections[0].data.questions[0];
        assert_eq!(question.clinical_case_source_id(), None);
        assert!(!question.is_clinical_case_member());
    }

    #[test]
    fn clinical_case_aliases_and_case_order_match_python() {
        let source = json!([{
            "id": "collection", "name": "Test",
            "data": {"questions": [
                {"id":"1", "masterID":"master-alias", "Cas":"case-other", "casClinik":"Q 3 / 5"},
                {"id":"2", "clinicalCaseSourceKey":"case-alias", "casClinik":"3"},
                {"id":"3", "clinical_case_source_key":"snake-alias", "casClinik":"Question 2/4"}
            ]}
        }]);
        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        let questions = &parsed.collections[0].data.questions;
        assert_eq!(
            questions[0].clinical_case_source_id(),
            Some(&json!("master-alias"))
        );
        assert_eq!(
            questions[1].clinical_case_source_id(),
            Some(&json!("case-alias"))
        );
        assert_eq!(
            questions[2].clinical_case_source_id(),
            Some(&json!("snake-alias"))
        );
        assert_eq!(
            questions[0].parsed_case_position(),
            Some(CasePosition {
                position: 3,
                total: Some(5)
            })
        );
        assert_eq!(
            questions[1].parsed_case_position(),
            Some(CasePosition {
                position: 3,
                total: None
            })
        );
        assert_eq!(
            questions[2].parsed_case_position(),
            Some(CasePosition {
                position: 2,
                total: Some(4)
            })
        );
    }

    #[test]
    fn case_identity_skips_blank_master_id_and_uses_cas() {
        let source = json!([{
            "id":"collection", "name":"Test",
            "data":{"questions":[{"id":"1","masterId":" ","Cas":"valid-case"}]}
        }]);
        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        assert_eq!(
            parsed.collections[0].data.questions[0].clinical_case_source_id(),
            Some(&json!("valid-case"))
        );
    }

    #[test]
    fn all_four_source_types_are_distinct() {
        assert_eq!(
            ResponseType::from_source("QCS"),
            Some(ResponseType::SingleCorrect)
        );
        assert_eq!(
            ResponseType::from_source("QCM"),
            Some(ResponseType::MultipleCorrect)
        );
        assert_eq!(
            ResponseType::from_source("Combinaison"),
            Some(ResponseType::Combination)
        );
        assert_eq!(
            ResponseType::from_source("QROC"),
            Some(ResponseType::ShortAnswer)
        );
        assert_eq!(ResponseType::from_source("QCS").unwrap().as_code(), "scq");
        assert_eq!(ResponseType::from_source("QCM").unwrap().as_code(), "mcq");
        assert_eq!(
            ResponseType::from_source("Combinaison").unwrap().as_code(),
            "combination"
        );
        assert_eq!(ResponseType::from_source("QROC").unwrap().as_code(), "saq");
        assert_eq!(ResponseType::from_source("unknown"), None);
        assert_eq!(ResponseType::from_source(""), None);
    }

    #[test]
    fn unknown_source_fields_are_not_discarded() {
        let source = json!([{
            "id": "collection",
            "name": "Test",
            "data": {
                "questions": [{
                    "id": "1",
                    "AI": true,
                    "qrocModelAnswer": "Preserved"
                }]
            }
        }]);
        let parsed = SourceSnapshot::parse(&source.to_string()).unwrap();
        let question = &parsed.collections[0].data.questions[0];
        assert_eq!(question.extra.get("AI"), Some(&json!(true)));
        assert_eq!(
            question.extra.get("qrocModelAnswer"),
            Some(&json!("Preserved"))
        );
    }

    #[test]
    fn canonical_question_enforces_closed_response_contract() {
        use super::{CanonicalOption, CanonicalQuestion};
        let valid = CanonicalQuestion {
            source_key: "question-1".into(),
            revision_hash: "a".repeat(64),
            text: "Choose the diagnosis".into(),
            response_type: ResponseType::SingleCorrect,
            language: Some("fr".into()),
            original_language: None,
            content_language: None,
            hint: None,
            difficulty: None,
            clinical_case_source_key: None,
            case_position: None,
            source_order_label: None,
            options: vec![
                CanonicalOption {
                    label: "A".into(),
                    text: "Correct".into(),
                    is_correct: true,
                    order_index: 0,
                },
                CanonicalOption {
                    label: "B".into(),
                    text: "Incorrect".into(),
                    is_correct: false,
                    order_index: 1,
                },
            ],
            combination_choices: vec![],
            short_answer: None,
            translations: vec![],
            explanations: vec![],
            source_memberships: vec![],
            category_source_key: "category-1".into(),
            subcategory_source_key: "subcategory-1".into(),
        };
        assert!(valid.validate().is_ok());
        let serialized = serde_json::to_value(valid).unwrap();
        assert_eq!(serialized["response_type"], "scq");

        let mut invalid = serde_json::from_value::<CanonicalQuestion>(serialized).unwrap();
        invalid.options[1].is_correct = true;
        assert!(
            invalid
                .validate()
                .unwrap_err()
                .contains("exactly one correct")
        );
    }

    #[test]
    fn normalized_qroc_requires_self_grading_and_no_choice_options() {
        use super::{CanonicalQuestion, CanonicalShortAnswer};
        let question = CanonicalQuestion {
            source_key: "qroc-1".into(),
            revision_hash: "b".repeat(64),
            text: "Explain the diagnosis".into(),
            response_type: ResponseType::ShortAnswer,
            language: Some("fr".into()),
            original_language: None,
            content_language: None,
            hint: None,
            difficulty: None,
            clinical_case_source_key: None,
            case_position: None,
            source_order_label: None,
            options: vec![],
            combination_choices: vec![],
            short_answer: Some(CanonicalShortAnswer {
                model_answer: None,
                key_points: vec![],
                grading_criteria: None,
                self_graded: true,
            }),
            translations: vec![],
            explanations: vec![],
            source_memberships: vec![],
            category_source_key: "category-1".into(),
            subcategory_source_key: "subcategory-1".into(),
        };
        assert!(question.validate().is_ok());
    }

    #[test]
    fn missing_question_id_is_rejected_for_identity() {
        assert!(question_identity(AUTHORITY, &json!(null)).is_err());
    }
}

/// Canonical, database-independent content entities. These types mirror the
/// published content contract, not SQLite row IDs. A later persistence adapter
/// is responsible for assigning local integer keys.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalClinicalCase {
    pub source_key: String,
    pub revision_hash: String,
    pub title: String,
    pub vignette_text: Option<String>,
    pub language: Option<String>,
    pub declared_questions_count: Option<u32>,
    pub media_url: Option<String>,
}

/// An answer option for MCQ/SCQ. Correctness is explicit; it is never inferred
/// by the Rust domain model from option order or display labels.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalOption {
    pub label: String,
    pub text: String,
    pub is_correct: bool,
    pub order_index: u32,
}

/// A displayed combination answer, e.g. "A + C". The source option labels
/// remain ordered and are not reconstructed from the combination string.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalCombinationChoice {
    pub combination: String,
    pub option_labels: Vec<String>,
    pub is_correct: bool,
    pub order_index: u32,
}

/// QROC/SAQ is a learner self-graded prompt in the current data contract.
/// Model answers and key points are reference material, not auto-grading rules.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalShortAnswer {
    pub model_answer: Option<String>,
    pub key_points: Vec<String>,
    pub grading_criteria: Option<Value>,
    pub self_graded: bool,
}

/// A translation edge is created only from an explicit, validated source
/// relationship. Similar text or matching external IDs do not create one.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct QuestionTranslationLink {
    pub target_source_key: String,
    pub target_language: String,
    pub relationship_source: String,
}

/// A source membership is an occurrence, not part of durable question identity.
/// This retains the same question appearing in multiple quiz collections.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct QuestionSourceMembership {
    pub source_quiz_key: String,
    pub collection_source_id: String,
    pub ordinal: u32,
    pub row_hash: Option<String>,
}

/// One immutable explanation payload. Its owner is represented by a separate
/// question/option relationship so an explanation can be shared safely.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalExplanation {
    pub text: String,
    pub language: Option<String>,
    pub format: String,
}

/// Canonical question content before local database IDs are assigned.
#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CanonicalQuestion {
    pub source_key: String,
    pub revision_hash: String,
    pub text: String,
    pub response_type: ResponseType,
    pub language: Option<String>,
    pub original_language: Option<String>,
    pub content_language: Option<String>,
    pub hint: Option<String>,
    pub difficulty: Option<u8>,
    pub clinical_case_source_key: Option<String>,
    pub case_position: Option<u32>,
    pub source_order_label: Option<String>,
    pub options: Vec<CanonicalOption>,
    pub combination_choices: Vec<CanonicalCombinationChoice>,
    pub short_answer: Option<CanonicalShortAnswer>,
    pub translations: Vec<QuestionTranslationLink>,
    pub explanations: Vec<CanonicalExplanation>,
    pub source_memberships: Vec<QuestionSourceMembership>,
    pub category_source_key: String,
    pub subcategory_source_key: String,
}

impl CanonicalQuestion {
    /// Validate the closed response contract before persistence. This checks
    /// structural invariants only; clinical correctness remains editorial.
    pub fn validate(&self) -> Result<(), String> {
        if self.source_key.trim().is_empty() {
            return Err("question source_key cannot be blank".into());
        }
        if self.revision_hash.trim().is_empty() {
            return Err("question revision_hash cannot be blank".into());
        }
        if self.text.trim().is_empty() {
            return Err("question text cannot be blank".into());
        }
        if self.category_source_key.trim().is_empty()
            || self.subcategory_source_key.trim().is_empty()
        {
            return Err("question must resolve to a category and subcategory".into());
        }
        if self.case_position.is_some() != self.clinical_case_source_key.is_some() {
            return Err("clinical case source key and case position must be set together".into());
        }
        let mut labels = std::collections::BTreeSet::new();
        for option in &self.options {
            let label = option.label.trim().to_ascii_uppercase();
            if label.is_empty() || !labels.insert(label) {
                return Err("answer option labels must be non-empty and unique".into());
            }
            if option.text.trim().is_empty() {
                return Err("answer option text cannot be blank".into());
            }
        }
        match self.response_type {
            ResponseType::SingleCorrect => {
                if self.options.len() < 2
                    || self
                        .options
                        .iter()
                        .filter(|option| option.is_correct)
                        .count()
                        != 1
                {
                    return Err(
                        "SCQ requires at least two options and exactly one correct option".into(),
                    );
                }
                if !self.combination_choices.is_empty() || self.short_answer.is_some() {
                    return Err("SCQ cannot contain combination or short-answer payloads".into());
                }
            }
            ResponseType::MultipleCorrect => {
                if self.options.len() < 2 || !self.options.iter().any(|option| option.is_correct) {
                    return Err(
                        "MCQ requires at least two options and at least one correct option".into(),
                    );
                }
                if !self.combination_choices.is_empty() || self.short_answer.is_some() {
                    return Err("MCQ cannot contain combination or short-answer payloads".into());
                }
            }
            ResponseType::Combination => {
                if self.combination_choices.len() < 2
                    || self
                        .combination_choices
                        .iter()
                        .filter(|choice| choice.is_correct)
                        .count()
                        != 1
                {
                    return Err(
                        "combination requires at least two choices and exactly one correct choice"
                            .into(),
                    );
                }
                if !self.options.is_empty() || self.short_answer.is_some() {
                    return Err(
                        "combination cannot contain MCQ options or short-answer payloads".into(),
                    );
                }
            }
            ResponseType::ShortAnswer => {
                if !self.options.is_empty()
                    || !self.combination_choices.is_empty()
                    || self
                        .short_answer
                        .as_ref()
                        .is_none_or(|answer| !answer.self_graded)
                {
                    return Err("SAQ must be self-graded and cannot contain choice options".into());
                }
            }
        }
        for link in &self.translations {
            if link.target_source_key.trim().is_empty()
                || link.target_language.trim().is_empty()
                || link.relationship_source.trim().is_empty()
            {
                return Err(
                    "translation links require explicit target, language, and source".into(),
                );
            }
        }
        Ok(())
    }
}
