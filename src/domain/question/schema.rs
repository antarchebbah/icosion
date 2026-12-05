//! Immutable SQLite content-pack schema, ported from the Python v10 compiler.
//! Keep this DDL aligned with question_snapshot/import_questions_db_to_flutter.py.

pub const CONTENT_SCHEMA_VERSION: u32 = 10;
pub const EXAM_OCCURRENCE_PARSER_VERSION: u32 = 3;
pub const MANIFEST_VERSION: u32 = 3;
pub const SCHEMA_FINGERPRINT_ALGORITHM: &str = "sqlite-master-v1";

pub const CREATE_TABLES_SQL: &[&str] = &[
    r#"
CREATE TABLE categories (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          name TEXT NOT NULL,
          source_key TEXT NOT NULL UNIQUE,
          questions_count INTEGER,
          father TEXT,
          disabled INTEGER NOT NULL DEFAULT 0,
          created_seconds INTEGER,
          created_nanoseconds INTEGER,
          order_index INTEGER,
          study_level INTEGER
        )
    "#,
    r#"
CREATE TABLE subcategories (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          category_id INTEGER NOT NULL,
          name TEXT NOT NULL,
          source_key TEXT NOT NULL UNIQUE,
          questions_count INTEGER,
          father TEXT,
          disabled INTEGER NOT NULL DEFAULT 0,
          created_seconds INTEGER,
          created_nanoseconds INTEGER,
          order_index INTEGER,
          study_level INTEGER,
          FOREIGN KEY (category_id) REFERENCES categories(id)
        )
    "#,
    r#"
CREATE TABLE clinical_cases (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          source_key TEXT NOT NULL UNIQUE,
          revision_hash TEXT NOT NULL,
          title TEXT NOT NULL DEFAULT '',
          vignette_text TEXT,
          language TEXT,
          declared_questions_count INTEGER,
          media_url TEXT,
          created_at TEXT,
          updated_at TEXT
        )
    "#,
    r#"
CREATE TABLE exam_sources (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          code TEXT UNIQUE NOT NULL,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
    "#,
    r#"
CREATE TABLE exam_families (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          numbered INTEGER NOT NULL DEFAULT 0,
          order_index INTEGER NOT NULL DEFAULT 0
        )
    "#,
    r#"
CREATE TABLE exam_session_kinds (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
    "#,
    r#"
CREATE TABLE exam_institutions (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
    "#,
    r#"
CREATE TABLE questions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          source_key TEXT NOT NULL UNIQUE,
          revision_hash TEXT NOT NULL,
          text TEXT NOT NULL,
          subcategory_id INTEGER NOT NULL,
          response_type TEXT NOT NULL
            CHECK (response_type IN ('mcq', 'scq', 'combination', 'saq')),
          latest_exam_year INTEGER,
          clinical_case_id INTEGER,
          case_position INTEGER,
          source_order_label TEXT,
          language TEXT,
          original_language TEXT,
          content_language TEXT,
          hint TEXT,
          difficulty INTEGER,
          position INTEGER NOT NULL DEFAULT 0,
          created_at TEXT,
          updated_at TEXT,
          FOREIGN KEY (subcategory_id) REFERENCES subcategories(id),
          FOREIGN KEY (clinical_case_id) REFERENCES clinical_cases(id),
          CHECK (
            (clinical_case_id IS NULL AND case_position IS NULL)
            OR
            (clinical_case_id IS NOT NULL AND case_position IS NOT NULL)
          )
        )
    "#,
    r#"
CREATE TABLE question_exam_occurrences (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          fingerprint TEXT NOT NULL UNIQUE,
          question_id INTEGER NOT NULL,
          source_code TEXT NOT NULL,
          family_code TEXT,
          exam_number INTEGER,
          session_kind_code TEXT NOT NULL DEFAULT 'regular',
          institution_code TEXT,
          exam_year INTEGER,
          raw_tag TEXT NOT NULL,
          normalization_status TEXT NOT NULL
            CHECK (normalization_status IN ('parsed', 'partial', 'manual_review')),
          parser_version INTEGER NOT NULL,
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (source_code) REFERENCES exam_sources(code),
          FOREIGN KEY (family_code) REFERENCES exam_families(code),
          FOREIGN KEY (session_kind_code) REFERENCES exam_session_kinds(code),
          FOREIGN KEY (institution_code) REFERENCES exam_institutions(code)
        )
    "#,
    r#"
CREATE TABLE question_options (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          question_id INTEGER NOT NULL,
          label TEXT NOT NULL,
          text TEXT NOT NULL,
          is_correct INTEGER NOT NULL DEFAULT 0,
          order_index INTEGER NOT NULL DEFAULT 0,
          FOREIGN KEY (question_id) REFERENCES questions(id),
          UNIQUE (question_id, label)
        )
    "#,
    r#"
CREATE TABLE combination_choices (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          question_id INTEGER NOT NULL,
          combination TEXT NOT NULL,
          is_correct INTEGER NOT NULL DEFAULT 0,
          option_labels_json TEXT NOT NULL DEFAULT '[]',
          order_index INTEGER NOT NULL DEFAULT 0,
          FOREIGN KEY (question_id) REFERENCES questions(id),
          UNIQUE (question_id, combination)
        )
    "#,
    r#"
CREATE TABLE explanations (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          text TEXT NOT NULL,
          language TEXT,
          format TEXT NOT NULL DEFAULT 'markdown'
        )
    "#,
    r#"
CREATE TABLE option_explanations (
          option_id INTEGER NOT NULL,
          explanation_id INTEGER NOT NULL,
          position INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (option_id, explanation_id),
          FOREIGN KEY (option_id) REFERENCES question_options(id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
    "#,
    r#"
CREATE TABLE question_explanations (
          question_id INTEGER NOT NULL,
          explanation_id INTEGER NOT NULL,
          position INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (question_id, explanation_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
    "#,
    r#"
CREATE TABLE explanation_citations (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          explanation_id INTEGER NOT NULL,
          position INTEGER NOT NULL DEFAULT 0,
          source_title TEXT,
          source_filename TEXT,
          source_url TEXT,
          source_subcategory_key TEXT,
          citation_text TEXT,
          relevance_score REAL,
          raw_json TEXT,
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
    "#,
    r#"
CREATE TABLE tags (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          name TEXT,
          slug TEXT UNIQUE,
          type TEXT DEFAULT 'topic',
          is_active INTEGER NOT NULL DEFAULT 1,
          description TEXT,
          order_index INTEGER,
          created_at TEXT,
          updated_at TEXT
        )
    "#,
    r#"
CREATE TABLE question_tags (
          question_id INTEGER NOT NULL,
          tag_id INTEGER NOT NULL,
          position INTEGER,
          PRIMARY KEY (question_id, tag_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (tag_id) REFERENCES tags(id)
        )
    "#,
    r#"
CREATE TABLE category_tags (
          category_id INTEGER NOT NULL,
          tag_id INTEGER NOT NULL,
          position INTEGER,
          PRIMARY KEY (category_id, tag_id),
          FOREIGN KEY (category_id) REFERENCES categories(id),
          FOREIGN KEY (tag_id) REFERENCES tags(id)
        )
    "#,
    r#"
CREATE TABLE subcategory_sources (
          subcategory_id INTEGER NOT NULL,
          source_name TEXT NOT NULL,
          PRIMARY KEY (subcategory_id, source_name),
          FOREIGN KEY (subcategory_id) REFERENCES subcategories(id)
        )
    "#,
    r#"
CREATE TABLE saq_answers (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          question_id INTEGER NOT NULL,
          expected_answer TEXT NOT NULL,
          is_case_sensitive INTEGER NOT NULL DEFAULT 0,
          grading_mode TEXT NOT NULL DEFAULT 'accepted_answer'
            CHECK (grading_mode = 'accepted_answer'),
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
    "#,
    r#"
CREATE TABLE media (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          filename TEXT NOT NULL,
          url TEXT,
          type TEXT,
          description TEXT,
          original_value TEXT
        )
    "#,
    r#"
CREATE TABLE question_media (
          question_id INTEGER NOT NULL,
          media_id INTEGER NOT NULL,
          PRIMARY KEY (question_id, media_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (media_id) REFERENCES media(id)
        )
    "#,
    r#"
CREATE TABLE explanation_media (
          explanation_id INTEGER NOT NULL,
          media_id INTEGER NOT NULL,
          PRIMARY KEY (explanation_id, media_id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id),
          FOREIGN KEY (media_id) REFERENCES media(id)
        )
    "#,
    r#"
CREATE TABLE media_attachments (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          media_id INTEGER NOT NULL,
          question_id INTEGER,
          explanation_id INTEGER,
          role TEXT NOT NULL,
          masks_json TEXT,
          order_index INTEGER NOT NULL DEFAULT 0,
          created_at TEXT,
          updated_at TEXT,
          FOREIGN KEY (media_id) REFERENCES media(id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
    "#,
    r#"
CREATE TABLE imported_question_stats (
          question_id INTEGER PRIMARY KEY,
          correct_rate INTEGER,
          error_rate INTEGER,
          raw_json TEXT,
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
    "#,
    r#"
CREATE TABLE imported_option_stats (
          question_id INTEGER NOT NULL,
          option_label TEXT NOT NULL,
          selected_percentage INTEGER,
          raw_json TEXT,
          PRIMARY KEY (question_id, option_label),
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
    "#,
    r#"
CREATE TABLE source_quizzes (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          source_key TEXT NOT NULL UNIQUE,
          name TEXT NOT NULL,
          type TEXT,
          saved_at_ms INTEGER,
          declared_questions_count INTEGER,
          payload_size INTEGER,
          payload_hash TEXT,
          duplicate_of_source_key TEXT,
          order_index INTEGER
        )
    "#,
    r#"
CREATE TABLE source_quiz_questions (
          source_quiz_id INTEGER NOT NULL,
          question_id INTEGER NOT NULL,
          question_source_key TEXT NOT NULL,
          ordinal INTEGER NOT NULL,
          row_hash TEXT,
          PRIMARY KEY (source_quiz_id, ordinal),
          FOREIGN KEY (source_quiz_id) REFERENCES source_quizzes(id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (question_source_key) REFERENCES questions(source_key)
        )
    "#,
    r#"
CREATE VIRTUAL TABLE questions_fts USING fts5(
          question_id UNINDEXED,
          text
        )
    "#,
];

pub const CREATE_INDEXES_SQL: &[&str] = &[
    "CREATE UNIQUE INDEX idx_tags_slug ON tags(slug)",
    "CREATE INDEX idx_subcategories_category_id ON subcategories(category_id)",
    "CREATE INDEX idx_questions_subcategory_format_case ON questions(subcategory_id, response_type, clinical_case_id)",
    "CREATE INDEX idx_questions_latest_year_source ON questions(latest_exam_year DESC, source_key)",
    "CREATE INDEX idx_questions_position_id ON questions(position, id)",
    "CREATE UNIQUE INDEX idx_case_question_position ON questions(clinical_case_id, case_position) WHERE clinical_case_id IS NOT NULL",
    "CREATE INDEX idx_occurrence_filter ON question_exam_occurrences(source_code, family_code, exam_number, session_kind_code, institution_code, exam_year, question_id)",
    "CREATE INDEX idx_occurrence_question ON question_exam_occurrences(question_id)",
    "CREATE INDEX idx_occurrence_year_question ON question_exam_occurrences(exam_year DESC, question_id)",
    "CREATE INDEX idx_question_options_question_id ON question_options(question_id)",
    "CREATE INDEX idx_question_options_question_order ON question_options(question_id, order_index)",
    "CREATE INDEX idx_combination_choices_question_id ON combination_choices(question_id)",
    "CREATE INDEX idx_combination_choices_question_order ON combination_choices(question_id, order_index)",
    "CREATE INDEX idx_question_tags_tag ON question_tags(tag_id)",
    "CREATE INDEX idx_question_tags_tag_question ON question_tags(tag_id, question_id)",
    "CREATE INDEX idx_question_tags_question_order ON question_tags(question_id, position)",
    "CREATE INDEX idx_saq_answers_question ON saq_answers(question_id)",
    "CREATE INDEX idx_media_attachments_media ON media_attachments(media_id)",
    "CREATE INDEX idx_option_explanations_option_order ON option_explanations(option_id, position)",
    "CREATE INDEX idx_option_explanations_explanation ON option_explanations(explanation_id)",
    "CREATE INDEX idx_question_explanations_question_order ON question_explanations(question_id, position)",
    "CREATE INDEX idx_question_explanations_explanation ON question_explanations(explanation_id)",
    "CREATE INDEX idx_explanation_citations_explanation_order ON explanation_citations(explanation_id, position)",
    "CREATE INDEX idx_media_attachments_question ON media_attachments(question_id)",
    "CREATE INDEX idx_media_attachments_explanation ON media_attachments(explanation_id)",
    "CREATE INDEX idx_categories_order ON categories(order_index, name)",
    "CREATE INDEX idx_categories_study_order ON categories(study_level, order_index, name)",
    "CREATE INDEX idx_subcategories_category_order ON subcategories(category_id, order_index, name)",
    "CREATE INDEX idx_subcategories_category_study_order ON subcategories(category_id, study_level, order_index, name)",
    "CREATE INDEX idx_tags_order ON tags(order_index, name)",
    "CREATE INDEX idx_imported_option_stats_question ON imported_option_stats(question_id)",
    "CREATE INDEX idx_source_quiz_questions_quiz_order ON source_quiz_questions(source_quiz_id, ordinal)",
    "CREATE INDEX idx_source_quiz_questions_question ON source_quiz_questions(question_id)",
];

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn schema_contract_contains_all_python_v10_content_tables() {
        let sql = CREATE_TABLES_SQL.join("\n").to_ascii_lowercase();
        for table in [
            "categories",
            "subcategories",
            "clinical_cases",
            "exam_sources",
            "exam_families",
            "exam_session_kinds",
            "exam_institutions",
            "questions",
            "question_exam_occurrences",
            "question_options",
            "combination_choices",
            "explanations",
            "option_explanations",
            "question_explanations",
            "explanation_citations",
            "tags",
            "question_tags",
            "category_tags",
            "subcategory_sources",
            "saq_answers",
            "media",
            "question_media",
            "explanation_media",
            "media_attachments",
            "imported_question_stats",
            "imported_option_stats",
            "source_quizzes",
            "source_quiz_questions",
            "questions_fts",
        ] {
            assert!(
                sql.contains(&format!("create table {table}"))
                    || sql.contains(&format!("create virtual table {table}")),
                "missing table {table}"
            );
        }
        assert_eq!(CREATE_TABLES_SQL.len(), 29);
    }

    #[test]
    fn schema_contract_contains_critical_indexes_and_versions() {
        assert_eq!(CONTENT_SCHEMA_VERSION, 10);
        assert_eq!(EXAM_OCCURRENCE_PARSER_VERSION, 3);
        assert_eq!(MANIFEST_VERSION, 3);
        assert!(
            CREATE_INDEXES_SQL
                .iter()
                .any(|sql| sql.contains("idx_occurrence_filter"))
        );
        assert!(
            CREATE_INDEXES_SQL
                .iter()
                .any(|sql| sql.contains("idx_case_question_position"))
        );
    }
}
