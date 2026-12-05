use laravel::db::AnyTransaction;

pub async fn migrate(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    tx.query(
        "CREATE TABLE categories (
            id TEXT PRIMARY KEY NOT NULL,
            source_key TEXT NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            study_level INTEGER CHECK (study_level BETWEEN 1 AND 6),
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE category_translations (
            category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            PRIMARY KEY (category_id, language_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE subcategories (
            id TEXT PRIMARY KEY NOT NULL,
            category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE RESTRICT,
            source_key TEXT NOT NULL UNIQUE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE subcategory_translations (
            subcategory_id TEXT NOT NULL REFERENCES subcategories(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT,
            PRIMARY KEY (subcategory_id, language_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE questions (
            id TEXT PRIMARY KEY NOT NULL,
            source_key TEXT NOT NULL UNIQUE,
            subcategory_id TEXT NOT NULL REFERENCES subcategories(id) ON DELETE RESTRICT,
            response_type TEXT NOT NULL CHECK (response_type IN ('mcq', 'scq', 'combination', 'saq')),
            difficulty INTEGER CHECK (difficulty BETWEEN 1 AND 5),
            status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'review', 'published', 'archived')),
            revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE question_translations (
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            prompt TEXT NOT NULL,
            hint TEXT,
            PRIMARY KEY (question_id, language_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE answer_options (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_correct INTEGER NOT NULL DEFAULT 0 CHECK (is_correct IN (0, 1)),
            UNIQUE (question_id, sort_order)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE answer_option_translations (
            option_id TEXT NOT NULL REFERENCES answer_options(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            label TEXT NOT NULL,
            body TEXT NOT NULL,
            PRIMARY KEY (option_id, language_code),
            UNIQUE (option_id, language_code, label)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE question_explanations (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            body TEXT NOT NULL,
            format TEXT NOT NULL DEFAULT 'markdown',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (question_id, language_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE question_reports (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            reporter_user_id TEXT,
            language_code TEXT,
            report_type TEXT NOT NULL,
            details TEXT,
            status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'triaged', 'resolved', 'rejected')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            resolved_at TEXT
        )",
    )
    .statement()
    .await?;

    tx.query("CREATE INDEX idx_subcategories_category ON subcategories(category_id, sort_order)")
        .statement()
        .await?;
    tx.query("CREATE INDEX idx_questions_subcategory_status ON questions(subcategory_id, status)")
        .statement()
        .await?;
    tx.query("CREATE INDEX idx_questions_status_updated ON questions(status, updated_at)")
        .statement()
        .await?;
    tx.query("CREATE INDEX idx_question_reports_status ON question_reports(status, created_at)")
        .statement()
        .await?;

    Ok(())
}
