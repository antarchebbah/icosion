#!/usr/bin/env python3
"""Export canonical question aggregate payloads for content-release sync.

The SQLite snapshot remains the canonical offline artifact. This exporter only
creates transport payloads for question aggregates whose source_key/revision_hash
changed between two validated releases.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from pathlib import Path
from typing import Any


def rows(conn: sqlite3.Connection, sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
    conn.row_factory = sqlite3.Row
    return [dict(row) for row in conn.execute(sql, params).fetchall()]


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def question_payload(conn: sqlite3.Connection, source_key: str) -> dict[str, Any] | None:
    q = rows(conn, "SELECT * FROM questions WHERE source_key=?", (source_key,))
    if not q:
        return None
    question = q[0]
    question_id = question["id"]

    result: dict[str, Any] = {"question": question}

    def add(name: str, sql: str) -> None:
        if table_exists(conn, name):
            result[name] = rows(conn, sql, (question_id,))

    add("question_options", "SELECT * FROM question_options WHERE question_id=? ORDER BY order_index, id")
    add("combination_choices", "SELECT * FROM combination_choices WHERE question_id=? ORDER BY order_index, id")
    add("question_explanations", "SELECT * FROM question_explanations WHERE question_id=? ORDER BY position, explanation_id")
    add("question_tags", "SELECT * FROM question_tags WHERE question_id=? ORDER BY position, tag_id")
    add("question_exam_occurrences", "SELECT * FROM question_exam_occurrences WHERE question_id=? ORDER BY exam_year DESC, id")

    if table_exists(conn, "clinical_cases") and question.get("clinical_case_id") is not None:
        result["clinical_case"] = rows(
            conn, "SELECT * FROM clinical_cases WHERE id=?", (question["clinical_case_id"],)
        )
    else:
        result["clinical_case"] = []

    if table_exists(conn, "question_options") and table_exists(conn, "option_explanations"):
        result["option_explanations"] = rows(
            conn,
            """SELECT oe.* FROM option_explanations oe
               JOIN question_options qo ON qo.id=oe.option_id
               WHERE qo.question_id=? ORDER BY oe.option_id, oe.position, oe.explanation_id""",
            (question_id,),
        )

    if table_exists(conn, "explanations"):
        explanation_ids: set[int] = set()
        for item in result.get("question_explanations", []):
            explanation_ids.add(int(item["explanation_id"]))
        for item in result.get("option_explanations", []):
            explanation_ids.add(int(item["explanation_id"]))
        if explanation_ids:
            placeholders = ",".join("?" for _ in explanation_ids)
            result["explanations"] = rows(
                conn,
                f"SELECT * FROM explanations WHERE id IN ({placeholders}) ORDER BY id",
                tuple(sorted(explanation_ids)),
            )
        else:
            result["explanations"] = []

    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--source-key", action="append", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--release-id", required=True)
    args = parser.parse_args()

    conn = sqlite3.connect(args.database)
    try:
        payloads: list[dict[str, Any]] = []
        missing: list[str] = []
        for source_key in sorted(set(args.source_key)):
            payload = question_payload(conn, source_key)
            if payload is None:
                missing.append(source_key)
                continue
            payloads.append({
                "sourceKey": source_key,
                "revisionHash": payload["question"]["revision_hash"],
                "operation": "upsert",
                "payload": payload,
            })
    finally:
        conn.close()

    if missing:
        raise SystemExit("Missing source_key(s): " + ", ".join(missing))

    document = {
        "releaseId": args.release_id,
        "entityType": "question",
        "changes": payloads,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
