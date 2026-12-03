use std::collections::HashSet;

use serde::Deserialize;
use unicode_normalization::{UnicodeNormalization, char::is_combining_mark};
use uuid::Uuid;

const ALGIERS_TAXONOMY_JSON: &str =
    include_str!("../../question_snapshot/data/algiers/algiers_curriculum_taxonomy.json");

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct CurriculumTaxonomy {
    pub version: u32,
    pub description: String,
    pub general_subcategory: GeneralSubcategory,
    pub modules: Vec<CurriculumModule>,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct GeneralSubcategory {
    pub source_key_suffix: String,
    pub name: String,
}

#[derive(Debug, Clone, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "camelCase")]
pub struct CurriculumModule {
    pub source_key: String,
    pub name: String,
    pub study_level: Option<u8>,
    pub order_index: u32,
    #[serde(default)]
    pub aliases: Vec<String>,
}

impl CurriculumTaxonomy {
    pub fn validate(&self) -> Result<(), String> {
        if self.version == 0 {
            return Err("taxonomy version must be greater than zero".into());
        }

        if self.general_subcategory.source_key_suffix.trim().is_empty()
            || self.general_subcategory.name.trim().is_empty()
        {
            return Err("general subcategory key suffix and name are required".into());
        }

        let mut source_keys = HashSet::with_capacity(self.modules.len());

        for module in &self.modules {
            if module.source_key.trim().is_empty() {
                return Err("module source_key must not be empty".into());
            }
            if module.name.trim().is_empty() {
                return Err(format!("module {} has an empty name", module.source_key));
            }
            if !source_keys.insert(module.source_key.as_str()) {
                return Err(format!(
                    "duplicate module source_key: {}",
                    module.source_key
                ));
            }
            if let Some(level) = module.study_level
                && level == 0
            {
                return Err(format!(
                    "module {} has unsupported study level {}",
                    module.source_key, level
                ));
            }
            if module.aliases.iter().any(|alias| alias.trim().is_empty()) {
                return Err(format!(
                    "module {} contains an empty alias",
                    module.source_key
                ));
            }
        }

        Ok(())
    }

    /// Match exact source keys first, then unique normalized names or aliases.
    /// Ambiguous aliases are deliberately left unresolved instead of guessing.
    pub fn resolve(
        &self,
        source_key: &str,
        source_name: &str,
    ) -> (Option<&CurriculumModule>, bool) {
        if let Some(module) = self
            .modules
            .iter()
            .find(|module| module.source_key == source_key)
        {
            return (Some(module), false);
        }

        let candidate = normalized_lookup(source_name);
        if candidate.is_empty() {
            return (None, false);
        }

        let mut matched: Option<&CurriculumModule> = None;
        for module in &self.modules {
            let owns_name = std::iter::once(module.name.as_str())
                .chain(module.aliases.iter().map(String::as_str))
                .any(|name| normalized_lookup(name) == candidate);
            if owns_name {
                if matched.is_some() {
                    return (None, false);
                }
                matched = Some(module);
            }
        }

        (matched, matched.is_some())
    }
}

fn normalized_lookup(value: &str) -> String {
    value
        .nfkd()
        .filter(|character| !is_combining_mark(*character))
        .flat_map(char::to_lowercase)
        .map(|character| {
            if character.is_ascii_alphanumeric() {
                character
            } else {
                ' '
            }
        })
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
}

pub fn parse_taxonomy(json: &str) -> Result<CurriculumTaxonomy, String> {
    let taxonomy: CurriculumTaxonomy =
        serde_json::from_str(json).map_err(|error| format!("invalid taxonomy JSON: {error}"))?;
    taxonomy.validate()?;
    Ok(taxonomy)
}

pub fn algiers_taxonomy() -> Result<CurriculumTaxonomy, String> {
    parse_taxonomy(ALGIERS_TAXONOMY_JSON)
}

pub fn stable_taxonomy_id(authority: &str, source_key: &str) -> String {
    let identity = format!("https://icosion.app/identity/{authority}/{source_key}");
    Uuid::new_v5(&Uuid::NAMESPACE_URL, identity.as_bytes()).to_string()
}

#[cfg(test)]
mod tests {
    use super::{algiers_taxonomy, parse_taxonomy};

    #[test]
    fn bundled_algiers_taxonomy_is_valid() {
        let taxonomy = algiers_taxonomy().expect("bundled Algiers taxonomy should be valid");

        assert_eq!(taxonomy.version, 2);
        assert_eq!(taxonomy.modules.len(), 50);
        assert_eq!(taxonomy.general_subcategory.name, "General");
        assert!(
            taxonomy
                .modules
                .iter()
                .all(|module| { module.study_level.is_some_and(|level| level > 0) })
        );
    }

    #[test]
    fn resolves_exact_keys_before_names_and_aliases() {
        let taxonomy = parse_taxonomy(
            r#"{
                "version": 1,
                "description": "test",
                "generalSubcategory": {"sourceKeySuffix": "general", "name": "General"},
                "modules": [
                    {"sourceKey":"module-a","name":"Cardiologie","aliases":["Cardio"],"studyLevel":1,"orderIndex":0},
                    {"sourceKey":"module-b","name":"Neurologie","aliases":["Neuro"],"studyLevel":2,"orderIndex":1}
                ]
            }"#,
        )
        .unwrap();

        let (module, inferred) = taxonomy.resolve("module-a", "Neuro");
        assert_eq!(
            module.map(|item| item.source_key.as_str()),
            Some("module-a")
        );
        assert!(!inferred);

        let (module, inferred) = taxonomy.resolve("unknown", "CARDIO");
        assert_eq!(
            module.map(|item| item.source_key.as_str()),
            Some("module-a")
        );
        assert!(inferred);
    }

    #[test]
    fn normalized_aliases_are_accent_insensitive_and_ambiguous_aliases_do_not_resolve() {
        let taxonomy = parse_taxonomy(
            r#"{
                "version": 1,
                "description": "test",
                "generalSubcategory": {"sourceKeySuffix": "general", "name": "General"},
                "modules": [
                    {"sourceKey":"module-a","name":"Anatomie","aliases":["Anatómie"],"studyLevel":1,"orderIndex":0},
                    {"sourceKey":"module-b","name":"Biologie","aliases":["Anatomie"],"studyLevel":2,"orderIndex":1}
                ]
            }"#,
        )
        .unwrap();

        let (module, inferred) = taxonomy.resolve("unknown", "Anatomie");
        assert_eq!(module, None);
        assert!(!inferred);
    }

    #[test]
    fn duplicate_module_source_keys_are_rejected() {
        let json = r#"{
            "version": 1,
            "description": "test",
            "generalSubcategory": {"sourceKeySuffix": "general", "name": "General"},
            "modules": [
                {"sourceKey": "Alg1", "name": "Anatomy", "studyLevel": 1, "orderIndex": 0},
                {"sourceKey": "Alg1", "name": "Biology", "studyLevel": 1, "orderIndex": 1}
            ]
        }"#;

        assert!(parse_taxonomy(json).is_err());
    }
}
