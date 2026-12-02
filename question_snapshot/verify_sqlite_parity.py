#!/usr/bin/env python3
"""Verify schema, integrity, row counts, and canonical data parity for SQLite databases.

The verifier treats the reference database as authoritative. It returns:
  0  when all enabled checks pass;
  1  when a parity or integrity check fails;
  2  when the verifier cannot be run because an input or SQLite operation fails.

Example:
  python verify_sqlite_parity.py \
    --reference app/icosion/assets/database/packs/algiers_questions.db \
    --candidate web/icosion/data/content-packs/algiers_questions.db \
    --report-out reports/algiers-parity.json \
    --markdown-out reports/algiers-parity.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any, Iterable


HOUSEKEEPING_TABLES = {"sqlite_sequence"}
PLATFORM_METADATA_TABLES = {"api_metadata"}


def quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def normalize_sql(value: Any) -> str | None:
    if value is None:
        return None
    return " ".join(str(value).split())


def canonical_value(value: Any) -> dict[str, Any]:
    if value is None:
        return {"type": "null", "value": None}
    if isinstance(value, bytes):
        return {"type": "blob", "value": value.hex()}
    if isinstance(value, float):
        return {"type": "real", "value": value.hex()}
    if isinstance(value, int):
        return {"type": "integer", "value": value}
    if isinstance(value, str):
        return {"type": "text", "value": value}
    return {"type": type(value).__name__, "value": repr(value)}


def canonical_row(columns: list[str], values: tuple[Any, ...]) -> str:
    payload = {
        column: canonical_value(value)
        for column, value in zip(columns, values)
    }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest_rows(rows: Iterable[str]) -> str:
    digest = hashlib.sha256()
    for row in rows:
        encoded = row.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()


def open_readonly(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)


def sqlite_metadata(connection: sqlite3.Connection) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for pragma in (
        "user_version",
        "application_id",
        "page_size",
        "encoding",
        "auto_vacuum",
    ):
        metadata[pragma] = connection.execute(f"PRAGMA {pragma}").fetchone()[0]
    return metadata


def integrity_report(connection: sqlite3.Connection) -> dict[str, Any]:
    quick_check = connection.execute("PRAGMA quick_check").fetchall()
    foreign_key_check = connection.execute("PRAGMA foreign_key_check").fetchall()
    return {
        "quick_check": [row[0] if len(row) == 1 else list(row) for row in quick_check],
        "foreign_key_errors": [list(row) for row in foreign_key_check],
        "passed": quick_check == [("ok",)] and not foreign_key_check,
    }


def schema_objects(
    connection: sqlite3.Connection,
    ignored_tables: set[str],
) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for object_type, name, table_name, sql in connection.execute(
        """
        SELECT type, name, tbl_name, sql
        FROM sqlite_master
        WHERE name NOT LIKE 'sqlite_%'
        ORDER BY type, name
        """
    ):
        if str(name) in ignored_tables or str(table_name) in ignored_tables:
            continue
        key = f"{object_type}:{name}"
        result[key] = {
            "type": str(object_type),
            "name": str(name),
            "table": str(table_name),
            "sql": normalize_sql(sql),
        }
    return result


def table_names(
    connection: sqlite3.Connection,
    include_housekeeping: bool,
    ignored_tables: set[str],
) -> list[str]:
    names = [
        str(row[0])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        if str(row[0]) not in ignored_tables
    ]
    if include_housekeeping:
        for name in HOUSEKEEPING_TABLES:
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (name,),
            ).fetchone()
            if exists:
                names.append(name)
    return sorted(set(names))


def table_info(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    quoted = quote_identifier(table)
    try:
        rows = connection.execute(f"PRAGMA table_xinfo({quoted})").fetchall()
    except sqlite3.DatabaseError:
        rows = connection.execute(f"PRAGMA table_info({quoted})").fetchall()
    return [
        {
            "cid": int(row[0]),
            "name": str(row[1]),
            "type": str(row[2]),
            "notnull": int(row[3]),
            "default": row[4],
            "pk": int(row[5]),
            "hidden": int(row[6]) if len(row) > 6 else 0,
        }
        for row in rows
    ]


def foreign_key_info(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    rows = connection.execute(
        f"PRAGMA foreign_key_list({quote_identifier(table)})"
    ).fetchall()
    return [
        {
            "id": int(row[0]),
            "seq": int(row[1]),
            "table": str(row[2]),
            "from": str(row[3]),
            "to": str(row[4]),
            "on_update": str(row[5]),
            "on_delete": str(row[6]),
            "match": str(row[7]),
        }
        for row in rows
    ]


def index_info(connection: sqlite3.Connection, table: str) -> list[dict[str, Any]]:
    indexes: list[dict[str, Any]] = []
    for row in connection.execute(f"PRAGMA index_list({quote_identifier(table)})"):
        index_name = str(row[1])
        details: list[dict[str, Any]] = []
        try:
            index_rows = connection.execute(
                f"PRAGMA index_xinfo({quote_identifier(index_name)})"
            ).fetchall()
            for index_row in index_rows:
                details.append(
                    {
                        "seqno": int(index_row[0]),
                        "cid": int(index_row[1]),
                        "name": index_row[2],
                        "desc": int(index_row[3]),
                        "coll": index_row[4],
                        "key": int(index_row[5]),
                    }
                )
        except sqlite3.DatabaseError:
            for index_row in connection.execute(
                f"PRAGMA index_info({quote_identifier(index_name)})"
            ):
                details.append(
                    {
                        "seqno": int(index_row[0]),
                        "cid": int(index_row[1]),
                        "name": index_row[2],
                    }
                )
        indexes.append(
            {
                "name": index_name,
                "unique": int(row[2]),
                "origin": str(row[3]),
                "partial": int(row[4]),
                "columns": details,
            }
        )
    return sorted(indexes, key=lambda item: item["name"])


def row_query(
    connection: sqlite3.Connection,
    table: str,
    columns: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    visible = [item for item in columns if item["hidden"] == 0]
    names = [item["name"] for item in visible]
    if not names:
        return f"SELECT rowid FROM {quote_identifier(table)} ORDER BY rowid", ["rowid"]
    select_columns = ", ".join(quote_identifier(name) for name in names)
    primary_key = [item for item in visible if item["pk"] > 0]
    if primary_key:
        order = sorted(primary_key, key=lambda item: item["pk"])
    else:
        order = visible
    order_columns = ", ".join(quote_identifier(item["name"]) for item in order)
    return (
        f"SELECT {select_columns} FROM {quote_identifier(table)} ORDER BY {order_columns}",
        names,
    )


def row_snapshot(
    connection: sqlite3.Connection,
    table: str,
    max_samples: int,
) -> dict[str, Any]:
    columns = table_info(connection, table)
    query, names = row_query(connection, table, columns)
    cursor = connection.execute(query)
    count = 0
    digest = hashlib.sha256()
    samples: list[str] = []
    for values in cursor:
        row = canonical_row(names, values)
        encoded = row.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
        if len(samples) < max_samples:
            samples.append(row)
        count += 1
    return {
        "columns": names,
        "count": count,
        "digest": digest.hexdigest(),
        "samples": samples,
    }


def database_snapshot(
    path: Path,
    max_samples: int,
    include_housekeeping: bool,
    ignored_tables: set[str],
) -> dict[str, Any]:
    connection = open_readonly(path)
    try:
        tables: dict[str, Any] = {}
        for table in table_names(connection, include_housekeeping, ignored_tables):
            tables[table] = {
                "columns": table_info(connection, table),
                "foreign_keys": foreign_key_info(connection, table),
                "indexes": index_info(connection, table),
                "rows": row_snapshot(connection, table, max_samples),
            }
        return {
            "path": str(path),
            "bytes": path.stat().st_size,
            "metadata": sqlite_metadata(connection),
            "integrity": integrity_report(connection),
            "objects": schema_objects(connection, ignored_tables),
            "tables": tables,
            "ignoredTables": sorted(ignored_tables),
        }
    finally:
        connection.close()


def compare_snapshots(
    reference: dict[str, Any],
    candidate: dict[str, Any],
    check_data: bool,
) -> dict[str, Any]:
    mismatches: list[dict[str, Any]] = []

    if reference["metadata"] != candidate["metadata"]:
        mismatches.append(
            {
                "kind": "metadata",
                "reference": reference["metadata"],
                "candidate": candidate["metadata"],
            }
        )
    if not reference["integrity"]["passed"]:
        mismatches.append({"kind": "reference_integrity", "value": reference["integrity"]})
    if not candidate["integrity"]["passed"]:
        mismatches.append({"kind": "candidate_integrity", "value": candidate["integrity"]})

    reference_objects = reference["objects"]
    candidate_objects = candidate["objects"]
    for key in sorted(set(reference_objects) - set(candidate_objects)):
        mismatches.append({"kind": "missing_schema_object", "object": reference_objects[key]})
    for key in sorted(set(candidate_objects) - set(reference_objects)):
        mismatches.append({"kind": "extra_schema_object", "object": candidate_objects[key]})
    for key in sorted(set(reference_objects) & set(candidate_objects)):
        if reference_objects[key] != candidate_objects[key]:
            mismatches.append(
                {
                    "kind": "schema_object_definition",
                    "object_key": key,
                    "reference": reference_objects[key],
                    "candidate": candidate_objects[key],
                }
            )

    reference_tables = reference["tables"]
    candidate_tables = candidate["tables"]
    for table in sorted(set(reference_tables) - set(candidate_tables)):
        mismatches.append({"kind": "missing_table", "table": table})
    for table in sorted(set(candidate_tables) - set(reference_tables)):
        mismatches.append({"kind": "extra_table", "table": table})
    for table in sorted(set(reference_tables) & set(candidate_tables)):
        left = reference_tables[table]
        right = candidate_tables[table]
        for field in ("columns", "foreign_keys", "indexes"):
            if left[field] != right[field]:
                mismatches.append(
                    {
                        "kind": f"{field}_definition",
                        "table": table,
                        "reference": left[field],
                        "candidate": right[field],
                    }
                )
        left_rows = left["rows"]
        right_rows = right["rows"]
        if (
            left_rows["count"] != right_rows["count"]
            or (
                check_data
                and (
                    left_rows["columns"] != right_rows["columns"]
                    or left_rows["digest"] != right_rows["digest"]
                )
            )
        ):
            mismatches.append(
                {
                    "kind": "row_data" if check_data else "row_count",
                    "table": table,
                    "reference": left_rows,
                    "candidate": right_rows,
                }
            )

    return {
        "passed": not mismatches,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
    }


def render_markdown(result: dict[str, Any]) -> str:
    reference = result["reference"]
    candidate = result["candidate"]
    comparison = result["comparison"]
    lines = [
        "# SQLite Post-Import Parity Verification",
        "",
        f"- Reference: `{reference['path']}`",
        f"- Candidate: `{candidate['path']}`",
        f"- Result: **{'PASS' if comparison['passed'] else 'FAIL'}**",
        f"- Mismatches: **{comparison['mismatch_count']}**",
        f"- Ignored platform tables: `{', '.join(reference.get('ignoredTables', [])) or 'none'}`",
        "",
        "## Database Summary",
        "",
        "| Metric | Reference | Candidate |",
        "|---|---:|---:|",
        f"| File bytes | {reference['bytes']} | {candidate['bytes']} |",
        f"| SQLite user version | {reference['metadata']['user_version']} | {candidate['metadata']['user_version']} |",
        f"| Tables checked | {len(reference['tables'])} | {len(candidate['tables'])} |",
        f"| Integrity | {'pass' if reference['integrity']['passed'] else 'fail'} | {'pass' if candidate['integrity']['passed'] else 'fail'} |",
        "",
        "## Row Counts",
        "",
        "| Table | Reference rows | Candidate rows | Status |",
        "|---|---:|---:|:---:|",
    ]
    all_tables = sorted(set(reference["tables"]) | set(candidate["tables"]))
    for table in all_tables:
        left = reference["tables"].get(table)
        right = candidate["tables"].get(table)
        left_count = left["rows"]["count"] if left else "missing"
        right_count = right["rows"]["count"] if right else "missing"
        status = "pass" if left and right and left["rows"]["count"] == right["rows"]["count"] else "fail"
        lines.append(f"| `{table}` | {left_count} | {right_count} | {status} |")
    lines.extend(["", "## Mismatches", ""])
    if comparison["passed"]:
        lines.append("All enabled integrity, schema, row-count, and canonical row-data checks passed.")
    else:
        for index, mismatch in enumerate(comparison["mismatches"], start=1):
            lines.append(f"### {index}. `{mismatch['kind']}`")
            if "table" in mismatch:
                lines.append(f"- Table: `{mismatch['table']}`")
            lines.append("```json")
            lines.append(json.dumps(mismatch, ensure_ascii=False, indent=2, sort_keys=True, default=str))
            lines.append("```")
    return "\n".join(lines) + "\n"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", "--app", required=True, type=Path)
    parser.add_argument("--candidate", "--web", required=True, type=Path)
    parser.add_argument("--report-out", type=Path)
    parser.add_argument("--markdown-out", type=Path)
    parser.add_argument("--max-samples", type=int, default=5)
    parser.add_argument(
        "--schema-only",
        action="store_true",
        help="Skip row-data digests while still checking row counts and schema.",
    )
    parser.add_argument(
        "--include-housekeeping",
        action="store_true",
        help="Also compare SQLite housekeeping table sqlite_sequence.",
    )
    parser.add_argument(
        "--ignore-table",
        action="append",
        default=[],
        metavar="NAME",
        help=(
            "Allowlist a platform-only table to exclude from parity. "
            "The only supported value is api_metadata; repeat for multiple names."
        ),
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    reference_path = args.reference.expanduser().resolve()
    candidate_path = args.candidate.expanduser().resolve()
    for label, path in (("reference", reference_path), ("candidate", candidate_path)):
        if not path.is_file():
            print(f"error: {label} database not found: {path}", file=sys.stderr)
            return 2
    if args.max_samples < 0:
        print("error: --max-samples must be zero or greater", file=sys.stderr)
        return 2
    ignored_tables = set(args.ignore_table)
    unsupported_ignored_tables = sorted(ignored_tables - PLATFORM_METADATA_TABLES)
    if unsupported_ignored_tables:
        print(
            "error: only platform metadata tables may be ignored: "
            + ", ".join(sorted(PLATFORM_METADATA_TABLES)),
            file=sys.stderr,
        )
        return 2

    try:
        reference = database_snapshot(
            reference_path,
            args.max_samples,
            args.include_housekeeping,
            ignored_tables,
        )
        candidate = database_snapshot(
            candidate_path,
            args.max_samples,
            args.include_housekeeping,
            ignored_tables,
        )
    except (OSError, sqlite3.DatabaseError) as error:
        print(f"error: could not inspect SQLite databases: {error}", file=sys.stderr)
        return 2

    comparison = compare_snapshots(reference, candidate, not args.schema_only)
    result = {
        "verifierVersion": 1,
        "reference": reference,
        "candidate": candidate,
        "comparison": comparison,
    }
    if args.report_out:
        report_path = args.report_out.expanduser().resolve()
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n",
            encoding="utf-8",
        )
    if args.markdown_out:
        markdown_path = args.markdown_out.expanduser().resolve()
        markdown_path.parent.mkdir(parents=True, exist_ok=True)
        markdown_path.write_text(render_markdown(result), encoding="utf-8")

    print(
        json.dumps(
            {
                "passed": comparison["passed"],
                "mismatch_count": comparison["mismatch_count"],
                "reference_tables": len(reference["tables"]),
                "candidate_tables": len(candidate["tables"]),
                "ignored_tables": sorted(ignored_tables),
                "report": str(args.report_out.resolve()) if args.report_out else None,
                "markdown": str(args.markdown_out.resolve()) if args.markdown_out else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if comparison["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

