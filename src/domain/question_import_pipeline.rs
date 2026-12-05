//! Reviewed-taxonomy question import pipeline.
//!
//! This module is the single orchestration entrypoint for source JSON documents:
//! ordered import/deduplication, reviewed Algiers taxonomy resolution, stable
//! input fingerprinting, and persistence with an audit record.

use sha2::{Digest, Sha256};

use super::{
    question::{
        importer::import_documents,
        models::{DuplicatePolicy, ImportError, QuestionImportBatch},
    },
    question_persistence::{QuestionPersistenceReport, persist_question_import_with_audit},
    taxonomy::algiers_taxonomy,
    taxonomy_resolution::{TaxonomyResolutionBatch, resolve_import_batch_reviewed_taxonomy},
};

pub const ALGIERS_TAXONOMY_AUTHORITY: &str = "algiers-medical-curriculum";
pub const QUESTION_SOURCE_AUTHORITY: &str = "icosion-question-source";

/// All deterministic inputs needed by the persistence stage.
#[derive(Debug, Clone, PartialEq)]
pub struct PreparedQuestionImport {
    pub batch: QuestionImportBatch,
    pub resolution: TaxonomyResolutionBatch,
    pub input_hash: String,
}

/// Import source documents in caller order and resolve every surviving question
/// against the bundled, reviewed Algiers curriculum. The placement vector is
/// index-aligned with `batch.questions`; unresolved rows remain quarantined.
pub fn prepare_algiers_question_import(
    documents: &[(String, String)],
    duplicate_policy: DuplicatePolicy,
) -> Result<PreparedQuestionImport, ImportError> {
    let batch = import_documents(documents, duplicate_policy)?;
    let curriculum = algiers_taxonomy().map_err(|message| ImportError {
        source_path: "question_snapshot/data/algiers/algiers_curriculum_taxonomy.json".into(),
        row_index: None,
        message,
    })?;
    let resolution =
        resolve_import_batch_reviewed_taxonomy(&batch, &curriculum, ALGIERS_TAXONOMY_AUTHORITY);
    let input_hash = fingerprint_inputs(&batch);

    Ok(PreparedQuestionImport {
        batch,
        resolution,
        input_hash,
    })
}

/// Persist the prepared import and its provenance audit. This deliberately
/// reuses the existing persistence boundary; database transactionality remains
/// the responsibility of the repository adapter.
pub async fn persist_prepared_question_import(
    prepared: &PreparedQuestionImport,
    language_code: &str,
    pack_id: &str,
    policy: &str,
) -> laravel::Result<(QuestionPersistenceReport, String)> {
    persist_question_import_with_audit(
        &prepared.batch,
        &prepared.resolution,
        language_code,
        pack_id,
        &prepared.input_hash,
        policy,
    )
    .await
}

/// Stable aggregate hash: ordered source path and each document's SHA-256 are
/// length-delimited to avoid ambiguous concatenations.
fn fingerprint_inputs(batch: &QuestionImportBatch) -> String {
    let mut digest = Sha256::new();
    digest.update(b"icosion-question-import-v1\0");
    for input in &batch.inputs {
        digest.update((input.source_path.len() as u64).to_be_bytes());
        digest.update(input.source_path.as_bytes());
        digest.update((input.sha256.len() as u64).to_be_bytes());
        digest.update(input.sha256.as_bytes());
    }
    digest
        .finalize()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::prepare_algiers_question_import;
    use crate::domain::question::models::DuplicatePolicy;

    #[test]
    fn prepares_a_batch_with_aligned_reviewed_taxonomy_and_stable_fingerprint() {
        let documents = vec![(
            "algiers.json".to_owned(),
            r#"[{
                "id":"question-1",
                "text":"Test question",
                "type":"qcm",
                "categoryId":"unknown-category",
                "categoryName":"Unknown category"
            }]"#
            .to_owned(),
        )];

        let first = prepare_algiers_question_import(
            &documents,
            DuplicatePolicy::RejectConflictingRevisions,
        )
        .expect("source document should import");
        let second = prepare_algiers_question_import(
            &documents,
            DuplicatePolicy::RejectConflictingRevisions,
        )
        .expect("same source document should import deterministically");

        assert_eq!(first.batch.questions.len(), 1);
        assert_eq!(
            first.resolution.placements.len(),
            first.batch.questions.len()
        );
        assert!(first.resolution.placements[0].is_none());
        assert_eq!(first.input_hash, second.input_hash);
        assert!(!first.input_hash.is_empty());
    }

    #[test]
    fn input_order_is_part_of_the_import_fingerprint() {
        let a = ("a.json".to_owned(), r#"[{"id":"a"}]"#.to_owned());
        let b = ("b.json".to_owned(), r#"[{"id":"b"}]"#.to_owned());
        let forward = vec![a.clone(), b.clone()];
        let reverse = vec![b, a];

        let forward =
            prepare_algiers_question_import(&forward, DuplicatePolicy::RejectConflictingRevisions)
                .unwrap();
        let reverse =
            prepare_algiers_question_import(&reverse, DuplicatePolicy::RejectConflictingRevisions)
                .unwrap();

        assert_ne!(forward.input_hash, reverse.input_hash);
    }
}
