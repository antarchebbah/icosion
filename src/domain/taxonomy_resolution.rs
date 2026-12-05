use std::collections::{BTreeMap, BTreeSet};

use super::question::models::QuestionImportBatch;
use super::taxonomy::{CurriculumTaxonomy, stable_taxonomy_id};

/// Raw category/topic evidence attached to one source question before
/// taxonomy resolution. IDs are source identifiers, never display labels.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TaxonomyEvidence {
    pub source_path: String,
    pub row_index: usize,
    pub category_source_id: Option<String>,
    pub category_label: Option<String>,
    pub subcategory_source_id: Option<String>,
    pub subcategory_label: Option<String>,
}

/// A resolved category/subcategory pair using stable source-qualified keys.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TaxonomyPlacement {
    pub category_id: String,
    pub category_source_key: String,
    pub category_name: String,
    pub study_level: Option<u8>,
    pub category_order: u32,
    pub subcategory_id: String,
    pub subcategory_source_key: String,
    pub subcategory_name: String,
    pub subcategory_order: u32,
    pub category_name_inferred: bool,
    pub source_category_id: String,
    pub source_category_labels: Vec<String>,
    pub source_subcategory_id: Option<String>,
    pub source_subcategory_labels: Vec<String>,
}

/// A failed row is quarantined with its original evidence intact.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TaxonomyDiagnostic {
    pub source_path: String,
    pub row_index: usize,
    pub code: &'static str,
    pub message: String,
    pub category_source_id: Option<String>,
    pub category_label: Option<String>,
    pub subcategory_source_id: Option<String>,
    pub subcategory_label: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct TaxonomyResolutionBatch {
    pub placements: Vec<Option<TaxonomyPlacement>>,
    pub diagnostics: Vec<TaxonomyDiagnostic>,
}

/// Resolve using a reviewed curriculum authority. Exact category IDs win;
/// normalized names/aliases are accepted only when the match is unique.
pub fn resolve_reviewed_taxonomy(
    evidence: &[TaxonomyEvidence],
    taxonomy: &CurriculumTaxonomy,
    authority: &str,
) -> TaxonomyResolutionBatch {
    let mut result = TaxonomyResolutionBatch {
        placements: Vec::with_capacity(evidence.len()),
        diagnostics: Vec::new(),
    };

    for item in evidence {
        let category_id = non_blank(item.category_source_id.as_deref());
        let category_label = non_blank(item.category_label.as_deref());
        let Some(category_id) = category_id else {
            result.placements.push(None);
            result.diagnostics.push(diagnostic(
                item,
                "missing_category_id",
                "source category ID is required for reviewed taxonomy resolution",
            ));
            continue;
        };

        let Some(category_label) = category_label else {
            result.placements.push(None);
            result.diagnostics.push(diagnostic(
                item,
                "missing_category_label",
                "source category label is required as resolution evidence",
            ));
            continue;
        };

        let (Some(module), inferred) = taxonomy.resolve(category_id, category_label) else {
            result.placements.push(None);
            result.diagnostics.push(diagnostic(
                item,
                "unknown_or_ambiguous_category",
                "category did not match a reviewed source key, name, or unique alias",
            ));
            continue;
        };

        let (topic_key, topic_name, topic_order) = match (
            non_blank(item.subcategory_source_id.as_deref()),
            non_blank(item.subcategory_label.as_deref()),
        ) {
            (None, None) => (
                taxonomy.general_subcategory.source_key_suffix.as_str(),
                taxonomy.general_subcategory.name.as_str(),
                0,
            ),
            (Some(key), Some(name)) => (key, name, 1),
            (None, Some(_)) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(
                    item,
                    "missing_subcategory_id",
                    "a named source subcategory must have its exact source ID",
                ));
                continue;
            }
            (Some(_), None) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(
                    item,
                    "missing_subcategory_label",
                    "a source subcategory ID must have a non-empty display label",
                ));
                continue;
            }
        };

        match make_placement(
            item,
            authority,
            &module.source_key,
            &module.name,
            module.study_level,
            module.order_index,
            inferred,
            topic_key,
            topic_name,
            topic_order,
        ) {
            Ok(placement) => result.placements.push(Some(placement)),
            Err((code, message)) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(item, code, message));
            }
        }
    }
    aggregate_source_labels(&mut result, evidence);
    result
}

/// Resolve an unreviewed pack deterministically. Categories are keyed only by
/// exact source category ID; no filename, exam year, or guessed study level is
/// used. The most frequent observed label wins, with lexical tie-breaking.
pub fn resolve_auto_taxonomy(
    evidence: &[TaxonomyEvidence],
    authority: &str,
    general_name: &str,
) -> TaxonomyResolutionBatch {
    let mut category_labels: BTreeMap<String, BTreeMap<String, usize>> = BTreeMap::new();
    for item in evidence {
        if let (Some(id), Some(label)) = (
            non_blank(item.category_source_id.as_deref()),
            non_blank(item.category_label.as_deref()),
        ) {
            *category_labels
                .entry(id.to_owned())
                .or_default()
                .entry(label.to_owned())
                .or_default() += 1;
        }
    }

    let winners: BTreeMap<String, String> = category_labels
        .into_iter()
        .filter_map(|(id, labels)| {
            labels
                .into_iter()
                .max_by(|(label_a, count_a), (label_b, count_b)| {
                    count_a.cmp(count_b).then_with(|| label_b.cmp(label_a))
                })
                .map(|(label, _)| (id, label))
        })
        .collect();

    let mut result = TaxonomyResolutionBatch {
        placements: Vec::with_capacity(evidence.len()),
        diagnostics: Vec::new(),
    };

    for item in evidence {
        let Some(category_id) = non_blank(item.category_source_id.as_deref()) else {
            result.placements.push(None);
            result.diagnostics.push(diagnostic(
                item,
                "missing_category_id",
                "auto taxonomy requires an exact source category ID",
            ));
            continue;
        };
        let Some(category_name) = winners.get(category_id) else {
            result.placements.push(None);
            result.diagnostics.push(diagnostic(
                item,
                "missing_category_label",
                "auto taxonomy requires at least one non-empty source category label",
            ));
            continue;
        };

        let (topic_key, topic_name, topic_order) = match (
            non_blank(item.subcategory_source_id.as_deref()),
            non_blank(item.subcategory_label.as_deref()),
        ) {
            (None, None) => ("general".to_owned(), general_name.to_owned(), 0),
            (Some(id), Some(name)) => (id.to_owned(), name.to_owned(), 1),
            (None, Some(_)) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(
                    item,
                    "missing_subcategory_id",
                    "a named source subcategory must have its exact source ID",
                ));
                continue;
            }
            (Some(_), None) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(
                    item,
                    "missing_subcategory_label",
                    "a source subcategory ID must have a non-empty display label",
                ));
                continue;
            }
        };

        match make_placement(
            item,
            authority,
            category_id,
            category_name,
            None,
            0,
            false,
            &topic_key,
            &topic_name,
            topic_order,
        ) {
            Ok(placement) => result.placements.push(Some(placement)),
            Err((code, message)) => {
                result.placements.push(None);
                result.diagnostics.push(diagnostic(item, code, message));
            }
        }
    }
    aggregate_source_labels(&mut result, evidence);
    result
}

/// Resolve taxonomy directly from the deduplicated question-import batch.
/// Placement indexes remain aligned with `batch.questions`, including rows
/// quarantined by the resolver, so callers can safely join results by index.
pub fn resolve_import_batch_reviewed_taxonomy(
    batch: &super::question::models::QuestionImportBatch,
    taxonomy: &CurriculumTaxonomy,
    authority: &str,
) -> TaxonomyResolutionBatch {
    let evidence = batch
        .questions
        .iter()
        .map(|question| TaxonomyEvidence {
            source_path: question.source_path.clone(),
            row_index: question.row_index,
            category_source_id: first_payload_string(
                &question.payload,
                &["categoryId", "category_id"],
            ),
            category_label: first_payload_string(
                &question.payload,
                &[
                    "categoryName",
                    "category_name",
                    "categoryLabel",
                    "category_label",
                ],
            ),
            subcategory_source_id: first_payload_string(
                &question.payload,
                &["subcategoryId", "subcategory_id"],
            ),
            subcategory_label: first_payload_string(
                &question.payload,
                &[
                    "subcategoryName",
                    "subcategory_name",
                    "subcategoryLabel",
                    "subcategory_label",
                ],
            ),
        })
        .collect::<Vec<_>>();

    resolve_reviewed_taxonomy(&evidence, taxonomy, authority)
}

fn first_payload_string(payload: &serde_json::Value, keys: &[&str]) -> Option<String> {
    keys.iter().find_map(|key| {
        let value = payload.get(*key)?;
        let text = match value {
            serde_json::Value::String(text) => text.clone(),
            serde_json::Value::Number(number) => number.to_string(),
            _ => return None,
        };
        let text = text.trim().to_owned();
        (!text.is_empty()).then_some(text)
    })
}

fn aggregate_source_labels(result: &mut TaxonomyResolutionBatch, evidence: &[TaxonomyEvidence]) {
    let mut category_labels: BTreeMap<String, BTreeSet<String>> = BTreeMap::new();
    let mut subcategory_labels: BTreeMap<(String, String), BTreeSet<String>> = BTreeMap::new();

    for item in evidence {
        let Some(category_id) = non_blank(item.category_source_id.as_deref()) else {
            continue;
        };
        if let Some(label) = non_blank(item.category_label.as_deref()) {
            category_labels
                .entry(category_id.to_owned())
                .or_default()
                .insert(label.to_owned());
        }
        if let (Some(subcategory_id), Some(label)) = (
            non_blank(item.subcategory_source_id.as_deref()),
            non_blank(item.subcategory_label.as_deref()),
        ) {
            subcategory_labels
                .entry((category_id.to_owned(), subcategory_id.to_owned()))
                .or_default()
                .insert(label.to_owned());
        }
    }

    for placement in result.placements.iter_mut().flatten() {
        placement.source_category_labels = category_labels
            .get(&placement.source_category_id)
            .map(|labels| labels.iter().cloned().collect())
            .unwrap_or_default();
        placement.source_subcategory_labels = placement
            .source_subcategory_id
            .as_ref()
            .and_then(|subcategory_id| {
                subcategory_labels
                    .get(&(placement.source_category_id.clone(), subcategory_id.clone()))
            })
            .map(|labels| labels.iter().cloned().collect())
            .unwrap_or_default();
    }
}

fn make_placement(
    item: &TaxonomyEvidence,
    authority: &str,
    category_key: &str,
    category_name: &str,
    study_level: Option<u8>,
    category_order: u32,
    category_name_inferred: bool,
    subcategory_key: &str,
    subcategory_name: &str,
    subcategory_order: u32,
) -> Result<TaxonomyPlacement, (&'static str, &'static str)> {
    if category_key.trim().is_empty() || category_name.trim().is_empty() {
        return Err((
            "invalid_category",
            "resolved category key and name must be non-empty",
        ));
    }
    if subcategory_key.trim().is_empty() || subcategory_name.trim().is_empty() {
        return Err((
            "invalid_subcategory",
            "resolved subcategory key and name must be non-empty",
        ));
    }
    let category_source_key = format!("{authority}:{category_key}");
    let subcategory_source_key = format!("{category_source_key}:{subcategory_key}");
    let source_category_id = non_blank(item.category_source_id.as_deref())
        .ok_or(("missing_category_id", "source category ID is required"))?;
    let source_subcategory_id = non_blank(item.subcategory_source_id.as_deref()).map(str::to_owned);
    let source_category_labels = item
        .category_label
        .iter()
        .filter_map(|label| non_blank(Some(label)))
        .map(str::to_owned)
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect();
    let source_subcategory_labels = item
        .subcategory_label
        .iter()
        .filter_map(|label| non_blank(Some(label)))
        .map(str::to_owned)
        .collect::<BTreeSet<_>>()
        .into_iter()
        .collect();

    Ok(TaxonomyPlacement {
        category_id: stable_taxonomy_id(authority, &category_source_key),
        category_source_key,
        category_name: category_name.to_owned(),
        study_level,
        category_order,
        subcategory_id: stable_taxonomy_id(authority, &subcategory_source_key),
        subcategory_source_key,
        subcategory_name: subcategory_name.to_owned(),
        subcategory_order,
        category_name_inferred,
        source_category_id: source_category_id.to_owned(),
        source_category_labels,
        source_subcategory_id,
        source_subcategory_labels,
    })
}

fn non_blank(value: Option<&str>) -> Option<&str> {
    value.map(str::trim).filter(|value| !value.is_empty())
}

fn diagnostic(
    item: &TaxonomyEvidence,
    code: &'static str,
    message: &'static str,
) -> TaxonomyDiagnostic {
    TaxonomyDiagnostic {
        source_path: item.source_path.clone(),
        row_index: item.row_index,
        code,
        message: message.to_owned(),
        category_source_id: item.category_source_id.clone(),
        category_label: item.category_label.clone(),
        subcategory_source_id: item.subcategory_source_id.clone(),
        subcategory_label: item.subcategory_label.clone(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(
        category_id: Option<&str>,
        category: Option<&str>,
        topic_id: Option<&str>,
        topic: Option<&str>,
    ) -> TaxonomyEvidence {
        TaxonomyEvidence {
            source_path: "pack/questions.json".into(),
            row_index: 0,
            category_source_id: category_id.map(str::to_owned),
            category_label: category.map(str::to_owned),
            subcategory_source_id: topic_id.map(str::to_owned),
            subcategory_label: topic.map(str::to_owned),
        }
    }

    #[test]
    fn reviewed_resolver_consumes_import_batch_and_preserves_alignment_and_provenance() {
        use super::super::question::models::{ImportedQuestion, QuestionImportBatch};

        let taxonomy = super::super::taxonomy::parse_taxonomy(
            r#"{
            "version": 1,
            "description": "test",
            "generalSubcategory": {"sourceKeySuffix":"general","name":"General"},
            "modules": [
                {"sourceKey":"cat-1","name":"Cardiology","studyLevel":2,"orderIndex":3}
            ]
        }"#,
        )
        .unwrap();
        let batch = QuestionImportBatch {
            questions: vec![
                ImportedQuestion {
                    source_id: "q1".into(),
                    source_path: "first.json".into(),
                    row_index: 7,
                    payload: serde_json::json!({
                        "categoryId": 1,
                        "categoryName": "Cardiology",
                        "subcategoryId": "topic-1",
                        "subcategoryName": "ECG"
                    }),
                },
                ImportedQuestion {
                    source_id: "q2".into(),
                    source_path: "second.json".into(),
                    row_index: 2,
                    payload: serde_json::json!({"categoryName":"Cardiology"}),
                },
            ],
            inputs: Vec::new(),
            duplicate_count: 0,
            overridden_count: 0,
        };

        let resolved = resolve_import_batch_reviewed_taxonomy(&batch, &taxonomy, "algiers");
        assert_eq!(resolved.placements.len(), batch.questions.len());
        assert!(resolved.placements[0].is_some());
        assert!(resolved.placements[1].is_none());
        assert_eq!(
            resolved.placements[0].as_ref().unwrap().subcategory_name,
            "ECG"
        );
        assert_eq!(resolved.diagnostics.len(), 1);
        assert_eq!(resolved.diagnostics[0].source_path, "second.json");
        assert_eq!(resolved.diagnostics[0].row_index, 2);
        assert_eq!(resolved.diagnostics[0].code, "missing_category_id");
    }

    #[test]
    fn auto_taxonomy_uses_exact_ids_and_deterministic_most_frequent_label() {
        let evidence = vec![
            row(
                Some("cat-1"),
                Some("Cardiology"),
                Some("topic-1"),
                Some("ECG"),
            ),
            row(
                Some("cat-1"),
                Some("Cardiology"),
                Some("topic-1"),
                Some("ECG"),
            ),
            row(Some("cat-1"), Some("Cardio"), Some("topic-1"), Some("ECG")),
            row(Some("cat-2"), Some("Cardiology"), None, None),
        ];
        let result = resolve_auto_taxonomy(&evidence, "pack-a", "General");
        assert_eq!(result.diagnostics.len(), 0);
        assert_eq!(
            result.placements[0].as_ref().unwrap().category_name,
            "Cardiology"
        );
        assert_eq!(
            result.placements[2].as_ref().unwrap().category_name,
            "Cardiology"
        );
        assert_eq!(
            result.placements[0]
                .as_ref()
                .unwrap()
                .subcategory_source_key,
            "pack-a:cat-1:topic-1"
        );
        assert_eq!(
            result.placements[3].as_ref().unwrap().subcategory_name,
            "General"
        );
        assert_eq!(result.placements[0].as_ref().unwrap().study_level, None);
    }

    #[test]
    fn auto_taxonomy_quarantines_unknown_or_incomplete_source_evidence() {
        let evidence = vec![
            row(None, Some("Cardiology"), None, None),
            row(Some("cat-1"), Some("Cardiology"), None, Some("ECG")),
            row(Some("cat-2"), None, None, None),
            row(Some("cat-3"), Some("Neurology"), Some("topic-3"), None),
        ];
        let result = resolve_auto_taxonomy(&evidence, "pack-a", "General");
        assert!(result.placements.iter().all(Option::is_none));
        assert_eq!(result.diagnostics.len(), 4);
        assert_eq!(result.diagnostics[0].code, "missing_category_id");
        assert_eq!(result.diagnostics[1].code, "missing_subcategory_id");
        assert_eq!(result.diagnostics[2].code, "missing_category_label");
        assert_eq!(result.diagnostics[3].code, "missing_subcategory_label");
        assert_eq!(result.diagnostics[0].source_path, "pack/questions.json");
    }

    #[test]
    fn placements_preserve_all_labels_observed_for_source_ids() {
        let evidence = vec![
            row(
                Some("cat-1"),
                Some("Cardiology"),
                Some("topic-1"),
                Some("ECG"),
            ),
            row(
                Some("cat-1"),
                Some("Cardio"),
                Some("topic-1"),
                Some("Electrocardiography"),
            ),
            row(
                Some("cat-1"),
                Some("Cardiology"),
                Some("topic-2"),
                Some("Arrhythmia"),
            ),
        ];
        let result = resolve_auto_taxonomy(&evidence, "pack-a", "General");
        let first = result.placements[0].as_ref().unwrap();
        assert_eq!(
            first.source_category_labels,
            vec!["Cardio".to_owned(), "Cardiology".to_owned()]
        );
        assert_eq!(
            first.source_subcategory_labels,
            vec!["ECG".to_owned(), "Electrocardiography".to_owned()]
        );
    }

    #[test]
    fn reviewed_taxonomy_accepts_exact_source_key_and_unique_alias() {
        let taxonomy = super::super::taxonomy::parse_taxonomy(r#"{
            "version": 1,
            "description": "test",
            "generalSubcategory": {"sourceKeySuffix":"general","name":"General"},
            "modules": [
                {"sourceKey":"cat-1","name":"Cardiology","aliases":["Cardio"],"studyLevel":2,"orderIndex":4}
            ]
        }"#).unwrap();
        let evidence = vec![
            row(Some("cat-1"), Some("wrong display label"), None, None),
            row(Some("legacy-id"), Some("Unknown category"), None, None),
        ];
        let result = resolve_reviewed_taxonomy(&evidence, &taxonomy, "reviewed-pack");
        assert_eq!(result.diagnostics.len(), 1);
        assert!(result.placements[0].is_some());
        assert!(result.placements[1].is_none());
        assert_eq!(result.placements[0].as_ref().unwrap().study_level, Some(2));
        assert!(
            !result.placements[0]
                .as_ref()
                .unwrap()
                .category_name_inferred
        );
    }

    #[test]
    fn subcategory_keys_are_category_qualified() {
        let evidence = vec![
            row(
                Some("cat-a"),
                Some("A"),
                Some("shared-topic"),
                Some("Shared"),
            ),
            row(
                Some("cat-b"),
                Some("B"),
                Some("shared-topic"),
                Some("Shared"),
            ),
        ];
        let result = resolve_auto_taxonomy(&evidence, "pack", "General");
        let first = result.placements[0].as_ref().unwrap();
        let second = result.placements[1].as_ref().unwrap();
        assert_ne!(first.subcategory_id, second.subcategory_id);
        assert_eq!(first.subcategory_source_key, "pack:cat-a:shared-topic");
        assert_eq!(second.subcategory_source_key, "pack:cat-b:shared-topic");
    }
}
