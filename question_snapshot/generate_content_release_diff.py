#!/usr/bin/env python3
"""Generate the deterministic question-content release diff.

The compiler owns canonical identity.  For the first sync protocol generation,
questions are the aggregate boundary: source_key identifies the aggregate and
revision_hash identifies its canonical content revision.  Related rows are
therefore transferred as part of the question aggregate by the future payload
publisher; this ledger only answers which aggregates changed.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


class DiffError(RuntimeError):
    pass


def canonical_json(value: Any) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def open_db(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise DiffError(f"database does not exist: {path}")
    connection = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def require_questions_table(connection: sqlite3.Connection) -> None:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='questions'"
    ).fetchone()
    if row is None:
        raise DiffError("database is missing the required questions table")


def load_questions(connection: sqlite3.Connection) -> dict[str, str]:
    require_questions_table(connection)
    columns = {
        row[1] for row in connection.execute("PRAGMA table_info(questions)").fetchall()
    }
    required = {"source_key", "revision_hash"}
    missing = required - columns
    if missing:
        raise DiffError(f"questions table is missing required columns: {sorted(missing)}")

    rows = connection.execute(
        "SELECT source_key, revision_hash FROM questions ORDER BY source_key"
    ).fetchall()
    result: dict[str, str] = {}
    for row in rows:
        source_key = row["source_key"]
        revision_hash = row["revision_hash"]
        if not isinstance(source_key, str) or not source_key:
            raise DiffError("questions contains an empty/non-string source_key")
        if not isinstance(revision_hash, str) or not revision_hash:
            raise DiffError(f"question {source_key!r} has an empty/non-string revision_hash")
        if source_key in result:
            raise DiffError(f"duplicate question source_key: {source_key}")
        result[source_key] = revision_hash
    return result


def generate_diff(old_db: Path, new_db: Path, *, from_release: int, to_release: int, pack_id: str) -> dict[str, Any]:
    if from_release <= 0 or to_release <= 0 or from_release >= to_release:
        raise DiffError("from-release and to-release must be positive and from-release < to-release")
    if not pack_id or any(ch not in "abcdefghijklmnopqrstuvwxyz0123456789._-" for ch in pack_id):
        raise DiffError("pack-id must contain only lowercase letters, digits, '.', '_' or '-'")

    with open_db(old_db) as old_connection, open_db(new_db) as new_connection:
        old_questions = load_questions(old_connection)
        new_questions = load_questions(new_connection)

    changes: list[dict[str, Any]] = []
    for source_key in sorted(set(old_questions) | set(new_questions)):
        old_revision = old_questions.get(source_key)
        new_revision = new_questions.get(source_key)
        if old_revision == new_revision:
            continue
        if new_revision is None:
            operation = "delete"
            revision_hash = None
        else:
            operation = "upsert"
            revision_hash = new_revision
        changes.append(
            {
                "sequence": len(changes) + 1,
                "entityType": "question",
                "sourceKey": source_key,
                "operation": operation,
                "revisionHash": revision_hash,
            }
        )

    return {
        "schemaVersion": 1,
        "packId": pack_id,
        "fromRelease": from_release,
        "toRelease": to_release,
        "entityBoundary": "question",
        "changes": changes,
        "changeCount": len(changes),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate an Icosion content-release question diff.")
    parser.add_argument("--old-db", type=Path, required=True)
    parser.add_argument("--new-db", type=Path, required=True)
    parser.add_argument("--from-release", type=int, required=True)
    parser.add_argument("--to-release", type=int, required=True)
    parser.add_argument("--pack-id", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    document = generate_diff(
        args.old_db,
        args.new_db,
        from_release=args.from_release,
        to_release=args.to_release,
        pack_id=args.pack_id,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(canonical_json(document))
    print(f"generated {document['changeCount']} changes: {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except DiffError as error:
        raise SystemExit(f"ERROR: {error}")
