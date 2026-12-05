use laravel::db;

use crate::domain::taxonomy::{algiers_taxonomy, stable_taxonomy_id};

const TAXONOMY_AUTHORITY: &str = "icosion-curriculum-algiers";

#[laravel::db::seeder(default)]
pub async fn seed_algiers_taxonomy() -> laravel::Result<()> {
    let taxonomy = algiers_taxonomy()
        .unwrap_or_else(|error| panic!("bundled Algiers taxonomy is invalid: {error}"));

    for module in taxonomy.modules {
        let category_id = stable_taxonomy_id(TAXONOMY_AUTHORITY, &module.source_key);
        let category_source_key = format!("{TAXONOMY_AUTHORITY}:{}", module.source_key);
        let sort_order = i64::from(module.order_index);
        let study_level = module.study_level.map(i64::from);

        db::query!(
            "INSERT INTO categories (id, source_key, sort_order, study_level)
             VALUES ({category_id}, {category_source_key}, {sort_order}, {study_level})
             ON CONFLICT(source_key) DO UPDATE SET
                 sort_order = excluded.sort_order,
                 study_level = excluded.study_level,
                 updated_at = CURRENT_TIMESTAMP"
        )
        .insert()
        .await?;

        let language_code = "fr";
        let category_name = module.name;

        db::query!(
            "INSERT INTO category_translations (category_id, language_code, name)
             VALUES ({category_id}, {language_code}, {category_name})
             ON CONFLICT(category_id, language_code) DO UPDATE SET
                 name = excluded.name"
        )
        .insert()
        .await?;

        let subcategory_source_key = format!(
            "{category_source_key}:{}",
            taxonomy.general_subcategory.source_key_suffix
        );
        let subcategory_id = stable_taxonomy_id(TAXONOMY_AUTHORITY, &subcategory_source_key);

        db::query!(
            "INSERT INTO subcategories (id, category_id, source_key, sort_order)
             VALUES ({subcategory_id}, {category_id}, {subcategory_source_key}, 0)
             ON CONFLICT(source_key) DO UPDATE SET
                 category_id = excluded.category_id,
                 sort_order = excluded.sort_order,
                 updated_at = CURRENT_TIMESTAMP"
        )
        .insert()
        .await?;

        let subcategory_name = taxonomy.general_subcategory.name.clone();

        db::query!(
            "INSERT INTO subcategory_translations (subcategory_id, language_code, name)
             VALUES ({subcategory_id}, {language_code}, {subcategory_name})
             ON CONFLICT(subcategory_id, language_code) DO UPDATE SET
                 name = excluded.name"
        )
        .insert()
        .await?;
    }

    Ok(())
}
