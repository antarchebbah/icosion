use laravel::db::AnyTransaction;

/// Adds the provenance, clinical-case, media, SAQ, and import-audit tables
/// required by the content-data contract. These tables are deliberately
/// separate from the durable question identity and its language translations.
pub async fn migrate(tx: &mut AnyTransaction<'_>) -> laravel::Result<()> {
    tx.query(
        "CREATE TABLE clinical_cases (
            id TEXT PRIMARY KEY NOT NULL,
            source_key TEXT NOT NULL UNIQUE,
            title TEXT,
            status TEXT NOT NULL DEFAULT 'draft'
                CHECK (status IN ('draft', 'review', 'published', 'archived')),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE clinical_case_translations (
            clinical_case_id TEXT NOT NULL REFERENCES clinical_cases(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            title TEXT,
            vignette TEXT NOT NULL,
            PRIMARY KEY (clinical_case_id, language_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE clinical_case_questions (
            clinical_case_id TEXT NOT NULL REFERENCES clinical_cases(id) ON DELETE CASCADE,
            question_id TEXT NOT NULL UNIQUE REFERENCES questions(id) ON DELETE RESTRICT,
            position INTEGER NOT NULL CHECK (position >= 0),
            PRIMARY KEY (clinical_case_id, position),
            UNIQUE (clinical_case_id, question_id)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE exam_occurrences (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            source_code TEXT,
            family_code TEXT,
            session_kind_code TEXT,
            institution_code TEXT,
            exam_year INTEGER CHECK (exam_year BETWEEN 1900 AND 2200),
            exam_number TEXT,
            raw_tag TEXT,
            completeness TEXT NOT NULL DEFAULT 'partial'
                CHECK (completeness IN ('complete', 'partial', 'manual_review')),
            occurrence_fingerprint TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (question_id, occurrence_fingerprint)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE tags (
            id TEXT PRIMARY KEY NOT NULL,
            tag_type TEXT NOT NULL,
            tag_code TEXT NOT NULL,
            display_name TEXT,
            UNIQUE (tag_type, tag_code)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE question_tags (
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            tag_id TEXT NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
            PRIMARY KEY (question_id, tag_id)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE media_assets (
            id TEXT PRIMARY KEY NOT NULL,
            source_key TEXT UNIQUE,
            storage_key TEXT NOT NULL UNIQUE,
            media_type TEXT NOT NULL,
            mime_type TEXT,
            byte_size INTEGER CHECK (byte_size IS NULL OR byte_size >= 0),
            sha256 TEXT,
            width INTEGER CHECK (width IS NULL OR width > 0),
            height INTEGER CHECK (height IS NULL OR height > 0),
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE question_media (
            question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
            language_code TEXT,
            role TEXT NOT NULL DEFAULT 'illustration',
            sort_order INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (question_id, media_asset_id, role)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE answer_option_media (
            option_id TEXT NOT NULL REFERENCES answer_options(id) ON DELETE CASCADE,
            media_asset_id TEXT NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
            language_code TEXT,
            sort_order INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (option_id, media_asset_id)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE saq_grading_contracts (
            question_id TEXT PRIMARY KEY NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
            grading_mode TEXT NOT NULL DEFAULT 'self'
                CHECK (grading_mode IN ('self', 'rubric', 'automated')),
            rubric_json TEXT,
            notes TEXT
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE saq_accepted_answers (
            id TEXT PRIMARY KEY NOT NULL,
            question_id TEXT NOT NULL REFERENCES saq_grading_contracts(question_id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            answer_text TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            UNIQUE (question_id, language_code, sort_order)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE content_imports (
            id TEXT PRIMARY KEY NOT NULL,
            pack_id TEXT NOT NULL,
            import_version INTEGER NOT NULL DEFAULT 1 CHECK (import_version > 0),
            input_hash TEXT NOT NULL,
            policy TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'validated', 'committed', 'failed')),
            total_rows INTEGER NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
            imported_rows INTEGER NOT NULL DEFAULT 0 CHECK (imported_rows >= 0),
            quarantined_rows INTEGER NOT NULL DEFAULT 0 CHECK (quarantined_rows >= 0),
            report_json TEXT,
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            completed_at TEXT,
            UNIQUE (pack_id, input_hash)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE content_import_sources (
            id TEXT PRIMARY KEY NOT NULL,
            import_id TEXT NOT NULL REFERENCES content_imports(id) ON DELETE CASCADE,
            source_path TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            row_count INTEGER NOT NULL DEFAULT 0 CHECK (row_count >= 0),
            load_status TEXT NOT NULL
                CHECK (load_status IN ('loaded', 'empty', 'skipped', 'failed')),
            input_order INTEGER NOT NULL CHECK (input_order >= 0),
            UNIQUE (import_id, input_order),
            UNIQUE (import_id, source_path)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE content_import_issues (
            id TEXT PRIMARY KEY NOT NULL,
            import_id TEXT NOT NULL REFERENCES content_imports(id) ON DELETE CASCADE,
            source_path TEXT,
            source_row INTEGER CHECK (source_row IS NULL OR source_row >= 0),
            source_question_key TEXT,
            severity TEXT NOT NULL CHECK (severity IN ('warning', 'error')),
            issue_code TEXT NOT NULL,
            details TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE TABLE content_publications (
            id TEXT PRIMARY KEY NOT NULL,
            pack_id TEXT NOT NULL,
            schema_version INTEGER NOT NULL CHECK (schema_version > 0),
            parser_version INTEGER NOT NULL CHECK (parser_version > 0),
            manifest_hash TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            question_count INTEGER NOT NULL DEFAULT 0 CHECK (question_count >= 0),
            published_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (pack_id, manifest_hash)
        )",
    )
    .statement()
    .await?;

    tx.query(
        "CREATE INDEX idx_case_questions_case_position
         ON clinical_case_questions(clinical_case_id, position)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_exam_occurrences_question
         ON exam_occurrences(question_id, exam_year)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_exam_occurrences_filters
         ON exam_occurrences(source_code, family_code, session_kind_code, institution_code)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_question_tags_tag
         ON question_tags(tag_id, question_id)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_question_media_question
         ON question_media(question_id, sort_order)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_import_issues_import
         ON content_import_issues(import_id, severity, issue_code)",
    )
    .statement()
    .await?;
    tx.query(
        "CREATE INDEX idx_publications_pack_date
         ON content_publications(pack_id, published_at)",
    )
    .statement()
    .await?;

    Ok(())
}
