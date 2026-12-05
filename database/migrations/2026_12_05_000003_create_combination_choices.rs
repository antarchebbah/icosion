use laravel::db::AnyTransaction;

/// Stores the predefined answer combinations used by combination-style questions.
pub async fn migrate(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    tx.query(
        "CREATE TABLE combination_choices (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            choice_code TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_correct INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0, 1)),
            UNIQUE (question_id, choice_code),
            UNIQUE (question_id, sort_order)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE INDEX idx_combination_choices_question
         ON combination_choices(question_id, sort_order)",
    )
    .statement()
    .await?;

    Ok(())
}
