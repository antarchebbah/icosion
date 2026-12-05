use laravel::db::AnyTransaction;

/// Adds localized explanations to translated answer options.
pub async fn migrate(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    tx.query("ALTER TABLE answer_option_translations ADD COLUMN explanation TEXT")
        .statement()
        .await?;

    Ok(())
}
