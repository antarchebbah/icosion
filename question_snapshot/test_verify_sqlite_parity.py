from __future__ import annotations

import sqlite3
from pathlib import Path

from verify_sqlite_parity import compare_snapshots, database_snapshot


def create_database(path: Path, *, include_api_metadata: bool, content_value: str = "same") -> None:
    connection = sqlite3.connect(path)
    try:
        connection.executescript(
            """
            PRAGMA user_version = 10;
            CREATE TABLE content (id INTEGER PRIMARY KEY, source_key TEXT NOT NULL UNIQUE, value TEXT NOT NULL);
            INSERT INTO content (id, source_key, value) VALUES (1, 'source-1', 'same');
            """
        )
        if content_value != "same":
            connection.execute("UPDATE content SET value = ? WHERE id = 1", (content_value,))
        if include_api_metadata:
            connection.executescript(
                """
                CREATE TABLE api_metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
                INSERT INTO api_metadata (key, value) VALUES ('api_runtime', 'test');
                """
            )
        connection.commit()
    finally:
        connection.close()


def snapshot(path: Path, ignored: set[str] | None = None) -> dict:
    return database_snapshot(path, max_samples=5, include_housekeeping=False, ignored_tables=ignored or set())


def test_platform_metadata_allowlist_preserves_content_parity(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.db"
    candidate_path = tmp_path / "candidate.db"
    create_database(reference_path, include_api_metadata=False)
    create_database(candidate_path, include_api_metadata=True)

    result = compare_snapshots(
        snapshot(reference_path, {"api_metadata"}),
        snapshot(candidate_path, {"api_metadata"}),
        check_data=True,
    )

    assert result == {"passed": True, "mismatch_count": 0, "mismatches": []}


def test_unallowlisted_platform_table_is_reported(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.db"
    candidate_path = tmp_path / "candidate.db"
    create_database(reference_path, include_api_metadata=False)
    create_database(candidate_path, include_api_metadata=True)

    result = compare_snapshots(
        snapshot(reference_path),
        snapshot(candidate_path),
        check_data=True,
    )

    assert result["passed"] is False
    assert any(item["kind"] == "extra_table" and item["table"] == "api_metadata" for item in result["mismatches"])


def test_flutter_content_mismatch_is_not_hidden_by_allowlist(tmp_path: Path) -> None:
    reference_path = tmp_path / "reference.db"
    candidate_path = tmp_path / "candidate.db"
    create_database(reference_path, include_api_metadata=False)
    create_database(candidate_path, include_api_metadata=True, content_value="different")

    result = compare_snapshots(
        snapshot(reference_path, {"api_metadata"}),
        snapshot(candidate_path, {"api_metadata"}),
        check_data=True,
    )

    assert result["passed"] is False
    assert any(item["kind"] == "row_data" and item["table"] == "content" for item in result["mismatches"])

