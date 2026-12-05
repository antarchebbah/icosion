//! Persist reviewed taxonomy placements into the server's stable-ID schema.
//!
//! This is intentionally separate from the learner content-pack SQLite schema,
//! whose legacy category and subcategory primary keys are integers.

use std::collections::HashSet;

use laravel::db;

use super::taxonomy_resolution::TaxonomyResolutionBatch;

/// Upsert all resolved category/subcategory identities and their localized
/// display names. Unresolved rows are ignored; their diagnostics remain in
/// the resolution batch for the import report.
pub async fn persist_taxonomy_resolution(
    resolution: &TaxonomyResolutionBatch,
    language_code: &str,
) -> laravel::Result<()> {
    let language_code = language_code.trim().to_owned();
    let mut persisted_categories = HashSet::new();
    let mut persisted_subcategories = HashSet::new();

    for placement in resolution.placements.iter().flatten() {
        if persisted_categories.insert(placement.category_id.clone()) {
            let category_id = placement.category_id.clone();
            let source_key = placement.category_source_key.clone();
            let sort_order = i64::from(placement.category_order);
            let study_level = placement.study_level.map(i64::from);

            db::query!(
                "INSERT INTO categories (id, source_key, sort_order, study_level)
                 VALUES ({category_id}, {source_key}, {sort_order}, {study_level})
                 ON CONFLICT(source_key) DO UPDATE SET
                     sort_order = excluded.sort_order,
                     study_level = excluded.study_level,
                     updated_at = CURRENT_TIMESTAMP"
            )
            .insert()
            .await?;

            let name = placement.category_name.clone();
            db::query!(
                "INSERT INTO category_translations (category_id, language_code, name)
                 VALUES ({category_id}, {language_code}, {name})
                 ON CONFLICT(category_id, language_code) DO UPDATE SET
                     name = excluded.name"
            )
            .insert()
            .await?;
        }

        if persisted_subcategories.insert(placement.subcategory_id.clone()) {
            let subcategory_id = placement.subcategory_id.clone();
            let category_id = placement.category_id.clone();
            let source_key = placement.subcategory_source_key.clone();
            let sort_order = i64::from(placement.subcategory_order);

            db::query!(
                "INSERT INTO subcategories (id, category_id, source_key, sort_order)
                 VALUES ({subcategory_id}, {category_id}, {source_key}, {sort_order})
                 ON CONFLICT(source_key) DO UPDATE SET
                     category_id = excluded.category_id,
                     sort_order = excluded.sort_order,
                     updated_at = CURRENT_TIMESTAMP"
            )
            .insert()
            .await?;

            let name = placement.subcategory_name.clone();
            db::query!(
                "INSERT INTO subcategory_translations (subcategory_id, language_code, name)
                 VALUES ({subcategory_id}, {language_code}, {name})
                 ON CONFLICT(subcategory_id, language_code) DO UPDATE SET
                     name = excluded.name"
            )
            .insert()
            .await?;
        }
    }

    Ok(())
}
