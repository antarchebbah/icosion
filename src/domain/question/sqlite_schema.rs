//! Transactional creation and verification of learner SQLite content packs.

use sqlx::{Connection, Row, SqliteConnection};

use super::schema::{CONTENT_SCHEMA_VERSION, CREATE_INDEXES_SQL, CREATE_TABLES_SQL};

/// Create the v10 content schema in an already-open SQLite connection.
///
/// DDL and indexes are applied in one transaction. The schema version is
/// written only after every statement succeeds, so a failed install cannot
/// leave a database marked as a complete v10 pack.
pub async fn initialize_content_schema(
    connection: &mut SqliteConnection,
) -> Result<(), sqlx::Error> {
    sqlx::query("PRAGMA foreign_keys = ON")
        .execute(&mut *connection)
        .await?;

    let mut transaction = connection.begin().await?;

    for statement in CREATE_TABLES_SQL.iter().chain(CREATE_INDEXES_SQL.iter()) {
        sqlx::query(*statement).execute(&mut *transaction).await?;
    }

    transaction.commit().await?;

    sqlx::query(sqlx::AssertSqlSafe(format!(
        "PRAGMA user_version = {CONTENT_SCHEMA_VERSION}"
    )))
    .execute(&mut *connection)
    .await?;

    verify_content_schema(connection).await
}

/// Verify the schema marker, core tables, FTS table and SQLite integrity.
pub async fn verify_content_schema(connection: &mut SqliteConnection) -> Result<(), sqlx::Error> {
    let version: i64 = sqlx::query_scalar("PRAGMA user_version")
        .fetch_one(&mut *connection)
        .await?;

    if version != i64::from(CONTENT_SCHEMA_VERSION) {
        return Err(sqlx::Error::Protocol(format!(
            "content schema version mismatch: expected {CONTENT_SCHEMA_VERSION}, got {version}"
        )));
    }

    for table in [
        "questions",
        "question_options",
        "clinical_cases",
        "question_exam_occurrences",
        "questions_fts",
    ] {
        let exists: i64 = sqlx::query_scalar(
            "SELECT COUNT(*) FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        )
        .bind(table)
        .fetch_one(&mut *connection)
        .await?;

        if exists != 1 {
            return Err(sqlx::Error::Protocol(format!(
                "required content table is missing: {table}"
            )));
        }
    }

    let integrity: String = sqlx::query_scalar("PRAGMA integrity_check")
        .fetch_one(&mut *connection)
        .await?;

    if integrity != "ok" {
        return Err(sqlx::Error::Protocol(format!(
            "SQLite integrity check failed: {integrity}"
        )));
    }

    let foreign_key_errors: i64 =
        sqlx::query("SELECT COUNT(*) AS count FROM pragma_foreign_key_check")
            .fetch_one(&mut *connection)
            .await?
            .try_get("count")?;

    if foreign_key_errors != 0 {
        return Err(sqlx::Error::Protocol(format!(
            "SQLite foreign-key check found {foreign_key_errors} violation(s)"
        )));
    }

    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[tokio::test]
    async fn initializes_and_verifies_an_in_memory_v10_database() {
        let mut connection = SqliteConnection::connect("sqlite::memory:").await.unwrap();

        initialize_content_schema(&mut connection).await.unwrap();
        verify_content_schema(&mut connection).await.unwrap();

        let version: i64 = sqlx::query_scalar("PRAGMA user_version")
            .fetch_one(&mut connection)
            .await
            .unwrap();
        assert_eq!(version, i64::from(CONTENT_SCHEMA_VERSION));
    }

    #[tokio::test]
    async fn schema_initialization_is_not_silently_repeatable() {
        let mut connection = SqliteConnection::connect("sqlite::memory:").await.unwrap();

        initialize_content_schema(&mut connection).await.unwrap();
        assert!(initialize_content_schema(&mut connection).await.is_err());
    }
}
