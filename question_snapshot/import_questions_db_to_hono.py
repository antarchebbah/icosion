#!/usr/bin/env python3
"""Compile snapshot JSON into the SQLite/D1 read model used by ``edge``.

The Flutter compiler remains the single normalization, identity, quarantine, and
quality-gate implementation.  This wrapper builds that approved schema in a
private staging directory, adds API-readable metadata, and exports a D1-safe SQL
seed.  Cloudflare Workers query the imported seed through a D1 binding; they do
not open the raw ``.db`` file at runtime.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time
import traceback
from typing import Any, Iterable, Iterator, Sequence, TextIO
import uuid


SCRIPT_PATH = Path(__file__).resolve()
SCRIPT_ROOT = SCRIPT_PATH.parent
REPOSITORY_ROOT = SCRIPT_PATH.parents[2]
EDGE_ROOT = REPOSITORY_ROOT / "edge"
COMPILER_PATH = SCRIPT_ROOT / "import_questions_db_to_flutter.py"
DEFAULT_DATA_ROOT = EDGE_ROOT / "data"
DEFAULT_SQLITE_OUT = DEFAULT_DATA_ROOT / "questions.db"
DEFAULT_D1_SQL_OUT = DEFAULT_DATA_ROOT / "questions.d1.sql"
DEFAULT_BUILD_SUMMARY_OUT = DEFAULT_DATA_ROOT / "build_summary.md"
DEFAULT_QUALITY_REPORT_OUT = DEFAULT_DATA_ROOT / "data_quality_report.json"

API_SCHEMA_VERSION = 1
EXPECTED_CONTENT_SCHEMA_VERSION = 10
EXPECTED_COMPILER_VERSION = "10.1.0"
EXPECTED_COMPILER_MANIFEST_VERSION = 3
EXPECTED_EXAM_PARSER_VERSION = 3
EXPECTED_IDENTITY_EPOCH = 2
EXPECTED_SCHEMA_ALGORITHM = "sqlite-master-v1"
EXPECTED_SCHEMA_FINGERPRINT = (
    "6ce98be96e70c1d4c1331c453ca2e9b1fcc65121c03f923be25edfc843dc8fda"
)
MAX_INPUT_FILES = 50
# D1 currently limits every SQL statement to 100,000 bytes.  Leave room for
# encoding/parser differences and for future schema growth.
MAX_D1_STATEMENT_BYTES = 95_000
MAX_ROWS_PER_INSERT = 100
MAX_D1_ROW_BYTES = 2_000_000
MAX_D1_IMPORT_BYTES = 5 * 1024 * 1024 * 1024
MAX_D1_DATABASE_BYTES = 10_000_000_000
D1_FREE_DATABASE_BYTES = 500_000_000
PACK_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
EXPLANATION_PROFILES = (
    "full-explanation",
    "without-option-explanation",
    "without-question-explanation",
    "without-all-explanation",
)
DUPLICATE_REVISION_POLICIES = ("fail", "later-input-wins")
REQUIRED_CONTENT_TABLES = {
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
    "questions_fts",
    "source_quizzes",
    "source_quiz_questions",
}


class HonoSnapshotImportError(RuntimeError):
    """Expected CLI, compiler, SQLite, or D1-export failure."""


def _argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Compile question-snapshot JSON into edge SQLite and a "
            "Cloudflare D1-compatible SQL seed."
        ),
        allow_abbrev=False,
    )
    parser.add_argument(
        "--input",
        "-i",
        action="append",
        required=True,
        metavar="PATH",
        help=(
            "Compiler-compatible question JSON. Repeat in the required import order."
        ),
    )
    parser.add_argument(
        "--pack-id",
        required=True,
        help="Canonical snake_case content-pack ID, such as algiers.",
    )
    parser.add_argument(
        "--pack-label",
        help="Human-readable pack label; defaults to a title-cased pack ID.",
    )
    parser.add_argument(
        "--sqlite-out",
        "-o",
        default=str(DEFAULT_SQLITE_OUT),
        metavar="PATH",
        help=f"Reviewable SQLite output (default: {DEFAULT_SQLITE_OUT}).",
    )
    parser.add_argument(
        "--d1-sql-out",
        default=str(DEFAULT_D1_SQL_OUT),
        metavar="PATH",
        help=f"D1 import SQL output (default: {DEFAULT_D1_SQL_OUT}).",
    )
    parser.add_argument(
        "--manifest-out",
        metavar="PATH",
        help=("Edge manifest path. Defaults to <sqlite-out>.manifest.json."),
    )
    parser.add_argument(
        "--build-summary-out",
        default=str(DEFAULT_BUILD_SUMMARY_OUT),
        metavar="PATH",
        help=f"Compiler build summary (default: {DEFAULT_BUILD_SUMMARY_OUT}).",
    )
    parser.add_argument(
        "--quality-report-out",
        default=str(DEFAULT_QUALITY_REPORT_OUT),
        metavar="PATH",
        help=f"Compiler quality report (default: {DEFAULT_QUALITY_REPORT_OUT}).",
    )
    parser.add_argument(
        "--generated-taxonomy-out",
        metavar="PATH",
        help=(
            "Generated taxonomy output. With auto taxonomy, defaults beside the "
            "SQLite artifact as <pack-id>_generated_taxonomy.json."
        ),
    )
    parser.add_argument(
        "--taxonomy",
        help=(
            "Curriculum taxonomy JSON or 'auto'. If omitted, Algiers uses the "
            "curated compiler taxonomy and other packs use auto taxonomy."
        ),
    )
    parser.add_argument(
        "--identity-registry",
        metavar="PATH",
        help="Optional content identity registry forwarded to the compiler.",
    )
    explanation_group = parser.add_mutually_exclusive_group()
    explanation_group.add_argument(
        "--explanation-profile",
        choices=EXPLANATION_PROFILES,
        default="full-explanation",
        help=(
            "Explanation payload to retain: full-explanation, "
            "without-option-explanation, without-question-explanation, or "
            "without-all-explanation."
        ),
    )
    explanation_group.add_argument(
        "--full-explanation",
        action="store_const",
        const="full-explanation",
        dest="explanation_profile",
        help="Include question and option explanations (default).",
    )
    explanation_group.add_argument(
        "--without-options-explanation",
        "--without-option-explanation",
        action="store_const",
        const="without-option-explanation",
        dest="explanation_profile",
        help="Include question explanations but omit option explanations.",
    )
    explanation_group.add_argument(
        "--without-questions-explanation",
        "--without-question-explanation",
        action="store_const",
        const="without-question-explanation",
        dest="explanation_profile",
        help="Include option explanations but omit question explanations.",
    )
    explanation_group.add_argument(
        "--without-all-explanation",
        "--without-all-explanations",
        action="store_const",
        const="without-all-explanation",
        dest="explanation_profile",
        help="Omit all question and option explanations.",
    )
    parser.add_argument(
        "--imported-at",
        help=(
            "Fixed ISO-8601 content timestamp. SOURCE_DATE_EPOCH is also honored; "
            "neither defaults to wall-clock time inside the database."
        ),
    )
    parser.add_argument(
        "--allow-missing-exam-occurrences",
        action="store_true",
        help=(
            "Allow otherwise valid questions without exam occurrences, matching "
            "the Flutter compiler option."
        ),
    )
    parser.add_argument(
        "--allow-quarantined-questions",
        action="store_true",
        help=(
            "Publish while compiler-quarantined source rows are excluded. The "
            "Hono health endpoint will remain not_ready until the source is fixed."
        ),
    )
    parser.add_argument(
        "--duplicate-revision-policy",
        choices=DUPLICATE_REVISION_POLICIES,
        default="fail",
        help="How conflicting revisions are resolved across ordered inputs.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace every existing output artifact after all checks pass.",
    )
    parser.add_argument(
        "--no-roundtrip-check",
        action="store_true",
        help=(
            "Skip loading the generated SQL into temporary SQLite. Intended only "
            "for constrained publisher environments; normal builds fail closed."
        ),
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Print a traceback for unexpected failures.",
    )
    return parser


def _resolved_pack_label(pack_id: str, pack_label: str | None) -> str:
    if pack_label is not None:
        label = pack_label.strip()
        if not label:
            raise HonoSnapshotImportError("--pack-label cannot be empty.")
        return label
    return " ".join(part.capitalize() for part in pack_id.split("_"))


def _resolve_path(raw_path: str) -> Path:
    return Path(raw_path).expanduser().resolve()


def _output_sidecar(path: Path, suffix: str) -> Path:
    return path.with_name(f"{path.name}{suffix}")


def _resolve_arguments(
    args: argparse.Namespace,
) -> tuple[list[Path], dict[str, Path], str, str]:
    pack_id = args.pack_id.strip()
    if not PACK_ID_PATTERN.fullmatch(pack_id):
        raise HonoSnapshotImportError(
            "--pack-id must be canonical snake_case starting with a lowercase "
            "letter (for example: algiers or sidi_bel_abbes)."
        )
    pack_label = _resolved_pack_label(pack_id, args.pack_label)

    if len(args.input) > MAX_INPUT_FILES:
        raise HonoSnapshotImportError(
            f"Import at most {MAX_INPUT_FILES} JSON files in one build."
        )
    inputs: list[Path] = []
    seen_inputs: set[Path] = set()
    for raw_path in args.input:
        path = _resolve_path(raw_path)
        if path in seen_inputs:
            raise HonoSnapshotImportError(
                f"Input path was supplied more than once: {path}"
            )
        if not path.is_file():
            raise HonoSnapshotImportError(f"Input JSON file not found: {path}")
        if path.suffix.lower() != ".json":
            raise HonoSnapshotImportError(f"Input must have a .json suffix: {path}")
        seen_inputs.add(path)
        inputs.append(path)

    sqlite_out = _resolve_path(args.sqlite_out)
    d1_sql_out = _resolve_path(args.d1_sql_out)
    manifest_out = (
        _resolve_path(args.manifest_out)
        if args.manifest_out
        else _output_sidecar(sqlite_out, ".manifest.json")
    )
    build_summary_out = _resolve_path(args.build_summary_out)
    quality_report_out = _resolve_path(args.quality_report_out)
    sqlite_hash_out = _output_sidecar(sqlite_out, ".sha256")
    d1_sql_hash_out = _output_sidecar(d1_sql_out, ".sha256")

    taxonomy_mode = args.taxonomy
    if taxonomy_mode is None and pack_id != "algiers":
        taxonomy_mode = "auto"
    generated_taxonomy_out: Path | None = None
    if args.generated_taxonomy_out:
        generated_taxonomy_out = _resolve_path(args.generated_taxonomy_out)
        if taxonomy_mode != "auto":
            raise HonoSnapshotImportError(
                "--generated-taxonomy-out requires --taxonomy auto."
            )
    elif taxonomy_mode == "auto":
        generated_taxonomy_out = sqlite_out.parent / (
            f"{pack_id}_generated_taxonomy.json"
        )

    outputs = {
        "sqlite": sqlite_out,
        "sqlite_hash": sqlite_hash_out,
        "d1_sql": d1_sql_out,
        "d1_sql_hash": d1_sql_hash_out,
        "manifest": manifest_out,
        "build_summary": build_summary_out,
        "quality_report": quality_report_out,
    }
    if generated_taxonomy_out is not None:
        outputs["generated_taxonomy"] = generated_taxonomy_out

    output_values = list(outputs.values())
    if len(set(output_values)) != len(output_values):
        raise HonoSnapshotImportError("Every output path must be distinct.")
    conflict = seen_inputs.intersection(output_values)
    if conflict:
        raise HonoSnapshotImportError(
            f"An output path would overwrite an input: {sorted(conflict)[0]}"
        )
    for path in output_values:
        if path.exists() and not path.is_file():
            raise HonoSnapshotImportError(
                f"Output path exists but is not a file: {path}"
            )
        if path.exists() and not args.overwrite:
            raise HonoSnapshotImportError(
                f"Output already exists: {path}. Pass --overwrite to replace it."
            )

    if args.identity_registry:
        identity_registry = _resolve_path(args.identity_registry)
        if not identity_registry.is_file():
            raise HonoSnapshotImportError(
                f"Identity registry not found: {identity_registry}"
            )
        args.identity_registry = str(identity_registry)
    if taxonomy_mode not in (None, "auto"):
        taxonomy_path = _resolve_path(taxonomy_mode)
        if not taxonomy_path.is_file():
            raise HonoSnapshotImportError(f"Taxonomy file not found: {taxonomy_path}")
        taxonomy_mode = str(taxonomy_path)
        args.taxonomy = taxonomy_mode

    return inputs, outputs, pack_id, pack_label


def _deterministic_timestamp(explicit: str | None) -> str | None:
    if explicit is not None:
        value = explicit.strip()
        if not value:
            raise HonoSnapshotImportError("--imported-at cannot be empty.")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise HonoSnapshotImportError(
                "--imported-at must be a valid ISO-8601 timestamp with a timezone."
            ) from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise HonoSnapshotImportError(
                "--imported-at must include a timezone (for example, Z or +01:00)."
            )
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    raw_epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if raw_epoch is None:
        return None
    try:
        epoch = int(raw_epoch)
    except ValueError as error:
        raise HonoSnapshotImportError(
            "SOURCE_DATE_EPOCH must be an integer Unix timestamp."
        ) from error
    return (
        datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")
    )


def _compiler_command(
    *,
    args: argparse.Namespace,
    inputs: Sequence[Path],
    pack_id: str,
    pack_label: str,
    staged_db: Path,
    staged_summary: Path,
    staged_quality: Path,
    staged_taxonomy: Path | None,
) -> list[str]:
    command = [sys.executable, str(COMPILER_PATH)]
    for path in inputs:
        command.extend(("--input", str(path)))
    command.extend(
        (
            "--sqlite-out",
            str(staged_db),
            "--pack-id",
            pack_id,
            "--pack-label",
            pack_label,
            "--explanation-profile",
            args.explanation_profile,
            "--duplicate-revision-policy",
            args.duplicate_revision_policy,
            "--build-summary-out",
            str(staged_summary),
            "--quality-report-out",
            str(staged_quality),
        )
    )
    taxonomy_mode = args.taxonomy
    if taxonomy_mode is None and pack_id != "algiers":
        taxonomy_mode = "auto"
    if taxonomy_mode is not None:
        command.extend(("--taxonomy", taxonomy_mode))
    if staged_taxonomy is not None:
        command.extend(("--generated-taxonomy-out", str(staged_taxonomy)))
    if args.identity_registry:
        command.extend(("--identity-registry", args.identity_registry))
    if args.imported_at:
        command.extend(("--imported-at", args.imported_at))
    if args.allow_missing_exam_occurrences:
        command.append("--allow-missing-exam-occurrences")
    return command


def _run_compiler(
    command: Sequence[str], *, cwd: Path
) -> subprocess.CompletedProcess[str]:
    if not COMPILER_PATH.is_file():
        raise HonoSnapshotImportError(
            f"Flutter question compiler not found: {COMPILER_PATH}"
        )
    result = subprocess.run(
        list(command),
        cwd=cwd,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode:
        combined = "\n".join(
            part.strip() for part in (result.stdout, result.stderr) if part.strip()
        )
        tail = "\n".join(combined.splitlines()[-40:])
        raise HonoSnapshotImportError(
            "Question compiler rejected the snapshot"
            f" (exit {result.returncode})." + (f"\n{tail}" if tail else "")
        )
    return result


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise HonoSnapshotImportError(
            f"Could not read JSON artifact {path}: {error}"
        ) from error
    if not isinstance(value, dict):
        raise HonoSnapshotImportError(f"Expected a JSON object in {path}.")
    return value


def _normalize_schema_sql(sql: object) -> str:
    return re.sub(r"\s+", " ", str(sql or "")).strip()


def _schema_contract(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute(
        """
        SELECT type, name, tbl_name, sql
        FROM sqlite_master
        WHERE type IN ('table', 'index', 'trigger', 'view')
          AND name NOT LIKE 'sqlite_%'
        ORDER BY type, name
        """
    ).fetchall()
    return [
        {
            "name": str(name),
            "sql": _normalize_schema_sql(sql),
            "table": str(table_name),
            "type": str(entry_type),
        }
        for entry_type, name, table_name, sql in rows
    ]


def _schema_fingerprint(conn: sqlite3.Connection) -> str:
    encoded = json.dumps(
        _schema_contract(conn),
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _require_manifest_value(
    payload: dict[str, Any],
    key: str,
    expected: Any,
    *,
    label: str,
) -> None:
    actual = payload.get(key)
    if actual != expected:
        raise HonoSnapshotImportError(
            f"Unsupported {label}: expected {expected!r}, found {actual!r}. "
            "Update and test the Hono API contract before accepting a new compiler."
        )


def _validate_compiler_contract(
    database: Path,
    *,
    compiler_manifest: dict[str, Any],
    quality_report: dict[str, Any],
    source_database_sha256: str,
    pack_id: str,
    pack_label: str,
    explanation_profile: str,
    allow_missing_exam_occurrences: bool,
) -> None:
    _require_manifest_value(
        compiler_manifest,
        "manifestVersion",
        EXPECTED_COMPILER_MANIFEST_VERSION,
        label="compiler manifest version",
    )
    _require_manifest_value(
        compiler_manifest,
        "contentSchemaVersion",
        EXPECTED_CONTENT_SCHEMA_VERSION,
        label="content schema version",
    )
    _require_manifest_value(
        compiler_manifest,
        "compilerVersion",
        EXPECTED_COMPILER_VERSION,
        label="compiler version",
    )
    _require_manifest_value(
        compiler_manifest,
        "examParserVersion",
        EXPECTED_EXAM_PARSER_VERSION,
        label="exam parser version",
    )
    _require_manifest_value(
        compiler_manifest,
        "explanationProfile",
        explanation_profile,
        label="explanation profile",
    )
    _require_manifest_value(
        compiler_manifest,
        "allowMissingExamOccurrences",
        allow_missing_exam_occurrences,
        label="missing-occurrence policy",
    )
    if compiler_manifest.get("pack") != {"id": pack_id, "label": pack_label}:
        raise HonoSnapshotImportError(
            "Compiler manifest pack metadata does not match the requested pack."
        )
    identity = compiler_manifest.get("identity")
    if (
        not isinstance(identity, dict)
        or identity.get("identityEpoch") != EXPECTED_IDENTITY_EPOCH
    ):
        raise HonoSnapshotImportError(
            f"Compiler identity epoch must be {EXPECTED_IDENTITY_EPOCH}."
        )
    manifest_database = compiler_manifest.get("database")
    if not isinstance(manifest_database, dict):
        raise HonoSnapshotImportError("Compiler manifest has no database contract.")
    if manifest_database.get("sha256") != source_database_sha256:
        raise HonoSnapshotImportError(
            "Compiler manifest database hash does not match the staged SQLite file."
        )
    if int(manifest_database.get("bytes", -1)) != database.stat().st_size:
        raise HonoSnapshotImportError(
            "Compiler manifest database byte count does not match the staged file."
        )
    manifest_schema = compiler_manifest.get("schema")
    if not isinstance(manifest_schema, dict):
        raise HonoSnapshotImportError("Compiler manifest has no schema fingerprint.")
    if manifest_schema.get("algorithm") != EXPECTED_SCHEMA_ALGORITHM:
        raise HonoSnapshotImportError(
            f"Unsupported compiler schema algorithm: {manifest_schema.get('algorithm')!r}."
        )

    try:
        conn = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
        actual_schema_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        actual_fingerprint = _schema_fingerprint(conn)
        actual_questions = int(
            conn.execute("SELECT count(*) FROM questions").fetchone()[0]
        )
    except sqlite3.DatabaseError as error:
        raise HonoSnapshotImportError(
            f"Could not validate compiler database contract: {error}"
        ) from error
    finally:
        if "conn" in locals():
            conn.close()
    if actual_schema_version != EXPECTED_CONTENT_SCHEMA_VERSION:
        raise HonoSnapshotImportError(
            f"Compiler database schema is {actual_schema_version}; Hono requires "
            f"{EXPECTED_CONTENT_SCHEMA_VERSION}."
        )
    if actual_fingerprint != EXPECTED_SCHEMA_FINGERPRINT:
        raise HonoSnapshotImportError(
            "Compiler SQLite schema fingerprint does not match the pinned Hono "
            f"contract ({actual_fingerprint} != {EXPECTED_SCHEMA_FINGERPRINT})."
        )
    if manifest_schema.get("fingerprint") != actual_fingerprint:
        raise HonoSnapshotImportError(
            "Compiler manifest schema fingerprint does not match the staged database."
        )
    manifest_quality = compiler_manifest.get("quality")
    if not isinstance(manifest_quality, dict):
        raise HonoSnapshotImportError("Compiler manifest has no quality summary.")
    if int(manifest_quality.get("importedQuestions", -1)) != actual_questions:
        raise HonoSnapshotImportError(
            "Compiler manifest question count does not match the staged database."
        )
    if quality_report.get("buildStatus") != "passed":
        raise HonoSnapshotImportError(
            f"Compiler quality report is not passed: {quality_report.get('buildStatus')!r}."
        )


def _enforce_quarantine_policy(
    compiler_manifest: dict[str, Any],
    *,
    allow_quarantined_questions: bool,
    quality_report: dict[str, Any] | None = None,
) -> int:
    quality = compiler_manifest.get("quality")
    quarantined = int(
        quality.get("quarantinedQuestions", 0) if isinstance(quality, dict) else 0
    )
    if quarantined and not allow_quarantined_questions:
        reason_summary = ""
        reasons = quality_report.get("quarantines") if quality_report else None
        if isinstance(reasons, dict) and reasons:
            reason_summary = " Findings: " + "; ".join(
                f"{reason}={count}" for reason, count in list(reasons.items())[:8]
            )
        raise HonoSnapshotImportError(
            f"Compiler quarantined and excluded {quarantined} source question "
            f"row(s).{reason_summary} Fix these source defects before publication, or use "
            "--allow-quarantined-questions only for an intentionally not-ready "
            "editorial deployment."
        )
    return quarantined


def _content_counts(conn: sqlite3.Connection) -> dict[str, int]:
    count_tables = (
        "categories",
        "subcategories",
        "clinical_cases",
        "questions",
        "question_options",
        "combination_choices",
        "explanations",
        "option_explanations",
        "question_explanations",
        "question_exam_occurrences",
        "tags",
        "source_quizzes",
        "source_quiz_questions",
    )
    return {
        table: int(conn.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0])
        for table in count_tables
    }


def _extend_and_audit_database(
    database: Path,
    *,
    pack_id: str,
    pack_label: str,
    compiler_manifest: dict[str, Any],
    source_database_sha256: str,
    deterministic_timestamp: str | None,
) -> tuple[dict[str, int], int]:
    try:
        conn = sqlite3.connect(database)
        conn.execute("PRAGMA foreign_keys = ON")
        quick_check = conn.execute("PRAGMA quick_check").fetchone()
        if quick_check is None or str(quick_check[0]).lower() != "ok":
            raise HonoSnapshotImportError(
                f"Compiler database quick_check failed: {quick_check!r}"
            )
        tables = {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing_tables = sorted(REQUIRED_CONTENT_TABLES - tables)
        if missing_tables:
            raise HonoSnapshotImportError(
                "Compiler database is missing required tables: "
                + ", ".join(missing_tables)
            )
        foreign_key_error = conn.execute("PRAGMA foreign_key_check").fetchone()
        if foreign_key_error is not None:
            raise HonoSnapshotImportError(
                f"Compiler database has a foreign-key violation: {foreign_key_error!r}"
            )
        schema_version = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if schema_version <= 0:
            raise HonoSnapshotImportError(
                "Compiler database has no positive PRAGMA user_version."
            )
        counts = _content_counts(conn)
        if counts["questions"] <= 0:
            raise HonoSnapshotImportError("Compiler database contains no questions.")

        input_manifest = compiler_manifest.get("input")
        identity_manifest = compiler_manifest.get("identity")
        quality_manifest = compiler_manifest.get("quality")
        schema_manifest = compiler_manifest.get("schema")
        input_aggregate_sha256 = ""
        if isinstance(input_manifest, dict):
            input_aggregate_sha256 = str(
                input_manifest.get("aggregateSha256")
                or input_manifest.get("sha256")
                or ""
            )
        metadata = {
            "api_schema_version": str(API_SCHEMA_VERSION),
            "pack_id": pack_id,
            "pack_label": pack_label,
            "content_schema_version": str(schema_version),
            "compiler_version": str(compiler_manifest.get("compilerVersion", "")),
            # This is intentionally the compiler-approved content DB hash.  The
            # final edge artifact hash lives in its external sidecar/manifest;
            # putting a file's own digest inside that file is self-referential.
            "database_sha256": source_database_sha256,
            "source_content_database_sha256": source_database_sha256,
            "explanation_profile": str(compiler_manifest.get("explanationProfile", "")),
            "input_aggregate_sha256": input_aggregate_sha256,
            "question_count": str(counts["questions"]),
            "category_count": str(counts["categories"]),
            "subcategory_count": str(counts["subcategories"]),
            "source_quiz_count": str(counts["source_quizzes"]),
            "manifest_version": str(compiler_manifest.get("manifestVersion", "")),
            "exam_parser_version": str(compiler_manifest.get("examParserVersion", "")),
            "identity_epoch": str(
                identity_manifest.get("identityEpoch", "")
                if isinstance(identity_manifest, dict)
                else ""
            ),
            "schema_fingerprint": str(
                schema_manifest.get("fingerprint", "")
                if isinstance(schema_manifest, dict)
                else ""
            ),
            "quarantined_question_count": str(
                quality_manifest.get("quarantinedQuestions", 0)
                if isinstance(quality_manifest, dict)
                else 0
            ),
            "allow_missing_exam_occurrences": (
                "1" if compiler_manifest.get("allowMissingExamOccurrences") else "0"
            ),
        }
        if deterministic_timestamp is not None:
            metadata["generated_at"] = deterministic_timestamp
        with conn:
            conn.execute(
                """
                CREATE TABLE api_metadata (
                  key TEXT PRIMARY KEY,
                  value TEXT NOT NULL
                ) WITHOUT ROWID
                """
            )
            conn.executemany(
                "INSERT INTO api_metadata (key, value) VALUES (?, ?)",
                sorted(metadata.items()),
            )
        conn.execute("ANALYZE")
        conn.commit()
        conn.execute("VACUUM")
        conn.execute("PRAGMA foreign_keys = ON")
        if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
            raise HonoSnapshotImportError(
                "Adding API metadata introduced a foreign-key violation."
            )
        if str(conn.execute("PRAGMA quick_check").fetchone()[0]).lower() != "ok":
            raise HonoSnapshotImportError(
                "SQLite quick_check failed after adding API metadata."
            )
        return counts, schema_version
    except sqlite3.DatabaseError as error:
        raise HonoSnapshotImportError(
            f"Could not prepare edge SQLite database {database}: {error}"
        ) from error
    finally:
        if "conn" in locals():
            conn.close()


def _quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _sql_literal(value: Any) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        return f"X'{value.hex().upper()}'"
    if isinstance(value, str):
        if "\x00" in value:
            encoded = value.encode("utf-8")
            return f"CAST(X'{encoded.hex().upper()}' AS TEXT)"
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise HonoSnapshotImportError(
                "D1 seed cannot represent a non-finite floating-point value."
            )
        # SQLite's default REAL literal formatting can lose the last bits
        # when it prints only 15 significant digits. Emit 17 significant
        # digits so SQLite reconstructs the identical IEEE-754 value.
        return format(value, ".17g")

    raise HonoSnapshotImportError(
        f"D1 seed cannot represent SQLite value type {type(value).__name__}."
    )


def _schema_objects(
    conn: sqlite3.Connection,
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, str]]]:
    rows = list(
        conn.execute(
            """
            SELECT type, name, sql
            FROM sqlite_master
            WHERE sql IS NOT NULL
              AND name NOT LIKE 'sqlite_%'
            ORDER BY rowid
            """
        )
    )
    virtual_tables = [
        (str(name), str(sql))
        for object_type, name, sql in rows
        if object_type == "table"
        and str(sql).lstrip().upper().startswith("CREATE VIRTUAL TABLE")
    ]
    shadow_prefixes = tuple(f"{name}_" for name, _ in virtual_tables)
    regular_tables = [
        (str(name), str(sql))
        for object_type, name, sql in rows
        if object_type == "table"
        and not str(sql).lstrip().upper().startswith("CREATE VIRTUAL TABLE")
        and not str(name).startswith(shadow_prefixes)
    ]
    indexes = sorted(
        (
            (str(name), str(sql))
            for object_type, name, sql in rows
            if object_type == "index"
        ),
        key=lambda item: item[0],
    )
    return regular_tables, virtual_tables, indexes


def _iter_table_rows(
    conn: sqlite3.Connection,
    table: str,
) -> tuple[list[str], list[str], Iterator[tuple[Any, ...]]]:
    table_info = list(conn.execute(f"PRAGMA table_info({_quote_identifier(table)})"))
    columns = [str(row[1]) for row in table_info]
    if not columns:
        raise HonoSnapshotImportError(f"Could not discover columns for {table}.")
    order_columns = [str(row[1]) for row in table_info if int(row[5]) > 0]
    locator_columns = list(order_columns)
    if not locator_columns and table == "questions_fts":
        # FTS5 does not declare a relational PK, but the compiler inserts exactly
        # one row for every internal question_id.
        locator_columns = ["question_id"]
    select_sql = (
        f"SELECT {', '.join(_quote_identifier(column) for column in columns)} "
        f"FROM {_quote_identifier(table)}"
    )
    if order_columns:
        select_sql += " ORDER BY " + ", ".join(
            _quote_identifier(column) for column in order_columns
        )
    else:
        select_sql += " ORDER BY rowid"
    return columns, locator_columns, iter(conn.execute(select_sql))


class _D1SqlWriter:
    def __init__(self, output: TextIO) -> None:
        self.output = output
        self.statement_count = 0
        self.max_statement_bytes = 0
        self.total_bytes = 0

    def _write(self, value: str) -> None:
        encoded_bytes = len(value.encode("utf-8"))
        if self.total_bytes + encoded_bytes > MAX_D1_IMPORT_BYTES:
            raise HonoSnapshotImportError(
                "Generated D1 seed would exceed Wrangler's 5 GiB import limit."
            )
        self.output.write(value)
        self.total_bytes += encoded_bytes

    def comment(self, text: str) -> None:
        self._write(f"-- {text}\n")

    def statement(self, sql: str) -> None:
        normalized = sql.strip()
        if not normalized:
            return
        if not normalized.endswith(";"):
            normalized += ";"
        size = len(normalized.encode("utf-8"))
        if size > MAX_D1_STATEMENT_BYTES:
            raise HonoSnapshotImportError(
                "Generated SQL statement exceeds the D1 safety limit "
                f"({size} > {MAX_D1_STATEMENT_BYTES} bytes)."
            )
        self._write(normalized)
        self._write("\n")
        self.statement_count += 1
        self.max_statement_bytes = max(self.max_statement_bytes, size)


def _estimated_row_bytes(row: Sequence[Any]) -> int:
    size = 0
    for value in row:
        if isinstance(value, str):
            size += len(value.encode("utf-8"))
        elif isinstance(value, bytes):
            size += len(value)
        elif value is not None:
            size += 8
    return size


def _where_clause(
    columns: Sequence[str],
    row: Sequence[Any],
    locator_columns: Sequence[str],
) -> str:
    if not locator_columns:
        raise HonoSnapshotImportError(
            "A row larger than one D1 statement requires a stable primary-key locator."
        )
    indexes = {column: index for index, column in enumerate(columns)}
    predicates = []
    for column in locator_columns:
        value = row[indexes[column]]
        if value is None:
            predicates.append(f"{_quote_identifier(column)} IS NULL")
        else:
            predicates.append(f"{_quote_identifier(column)} = {_sql_literal(value)}")
    return " AND ".join(predicates)


def _text_update_statements(
    *,
    table: str,
    column: str,
    value: str,
    where_clause: str,
) -> Iterator[str]:
    quoted_table = _quote_identifier(table)
    quoted_column = _quote_identifier(column)
    offset = 0
    append = False
    while offset < len(value):
        low = offset + 1
        high = len(value)
        best_end: int | None = None
        best_statement: str | None = None
        while low <= high:
            middle = (low + high) // 2
            literal = _sql_literal(value[offset:middle])
            assignment = f"{quoted_column} || {literal}" if append else literal
            statement = (
                f"UPDATE {quoted_table} SET {quoted_column} = {assignment} "
                f"WHERE {where_clause}"
            )
            if len((statement + ";").encode("utf-8")) <= MAX_D1_STATEMENT_BYTES:
                best_end = middle
                best_statement = statement
                low = middle + 1
            else:
                high = middle - 1
        if best_end is None or best_statement is None:
            raise HonoSnapshotImportError(
                f"Could not split oversized text in {table}.{column} into "
                "D1-compatible UPDATE statements."
            )
        yield best_statement
        offset = best_end
        append = True


def _write_large_row(
    writer: _D1SqlWriter,
    *,
    table: str,
    columns: Sequence[str],
    locator_columns: Sequence[str],
    row: Sequence[Any],
    prefix: str,
) -> None:
    estimated_bytes = _estimated_row_bytes(row)
    if estimated_bytes > MAX_D1_ROW_BYTES:
        raise HonoSnapshotImportError(
            f"One row in {table} exceeds D1's {MAX_D1_ROW_BYTES}-byte row "
            f"limit (estimated {estimated_bytes} bytes)."
        )
    locator_indexes = {columns.index(column) for column in locator_columns}
    staged_values = list(row)
    deferred: list[tuple[int, Any]] = []

    def insert_statement() -> str:
        encoded = "(" + ",".join(_sql_literal(value) for value in staged_values) + ")"
        return prefix + encoded

    while len((insert_statement() + ";").encode("utf-8")) > MAX_D1_STATEMENT_BYTES:
        candidates = [
            (len(_sql_literal(value).encode("utf-8")), index, value)
            for index, value in enumerate(staged_values)
            if index not in locator_indexes
            and isinstance(value, (str, bytes))
            and value not in ("", b"")
            and all(existing_index != index for existing_index, _ in deferred)
        ]
        if not candidates:
            raise HonoSnapshotImportError(
                f"One row in {table} cannot be split below D1's statement "
                f"limit because its primary-key locator or fixed fields are too large."
            )
        _, index, original = max(candidates)
        if isinstance(original, bytes):
            raise HonoSnapshotImportError(
                f"One BLOB in {table}.{columns[index]} is too large for a D1 "
                "SQL statement. Large binary payloads must be published outside D1."
            )
        placeholder_hash = hashlib.sha256(original.encode("utf-8")).hexdigest()
        staged_values[index] = f"__icosion_d1_seed_{placeholder_hash}__"
        deferred.append((index, original))

    writer.statement(insert_statement())
    where_clause = _where_clause(columns, row, locator_columns)
    for index, original in deferred:
        assert isinstance(original, str)
        for statement in _text_update_statements(
            table=table,
            column=columns[index],
            value=original,
            where_clause=where_clause,
        ):
            writer.statement(statement)


def _write_table_data(
    writer: _D1SqlWriter,
    conn: sqlite3.Connection,
    table: str,
) -> int:
    columns, locator_columns, rows = _iter_table_rows(conn, table)
    prefix = (
        f"INSERT INTO {_quote_identifier(table)} "
        f"({', '.join(_quote_identifier(column) for column in columns)}) VALUES\n"
    )
    encoded_prefix_bytes = len(prefix.encode("utf-8"))
    pending: list[str] = []
    pending_bytes = encoded_prefix_bytes + 1
    row_count = 0

    def flush() -> None:
        nonlocal pending, pending_bytes
        if pending:
            writer.statement(prefix + ",\n".join(pending))
            pending = []
            pending_bytes = encoded_prefix_bytes + 1

    for row in rows:
        if _estimated_row_bytes(row) > MAX_D1_ROW_BYTES:
            raise HonoSnapshotImportError(
                f"One row in {table} exceeds D1's {MAX_D1_ROW_BYTES}-byte row limit."
            )
        encoded_row = "(" + ",".join(_sql_literal(value) for value in row) + ")"
        encoded_row_bytes = len(encoded_row.encode("utf-8"))
        separator_bytes = 2 if pending else 0
        if pending and (
            len(pending) >= MAX_ROWS_PER_INSERT
            or pending_bytes + separator_bytes + encoded_row_bytes
            > MAX_D1_STATEMENT_BYTES
        ):
            flush()
            separator_bytes = 0
        if pending_bytes + separator_bytes + encoded_row_bytes > MAX_D1_STATEMENT_BYTES:
            _write_large_row(
                writer,
                table=table,
                columns=columns,
                locator_columns=locator_columns,
                row=row,
                prefix=prefix,
            )
            row_count += 1
            continue
        pending.append(encoded_row)
        pending_bytes += separator_bytes + encoded_row_bytes
        row_count += 1
    flush()
    return row_count


def _export_d1_sql(
    database: Path,
    output: Path,
    *,
    pack_id: str,
    database_sha256: str,
) -> dict[str, Any]:
    try:
        conn = sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)
        regular_tables, virtual_tables, indexes = _schema_objects(conn)
        all_table_names = {name for name, _ in regular_tables + virtual_tables}
        missing = sorted((REQUIRED_CONTENT_TABLES | {"api_metadata"}) - all_table_names)
        if missing:
            raise HonoSnapshotImportError(
                "Cannot export D1 seed; required tables are missing: "
                + ", ".join(missing)
            )

        output.parent.mkdir(parents=True, exist_ok=True)
        table_counts: dict[str, int] = {}
        with output.open("w", encoding="utf-8", newline="\n") as target:
            writer = _D1SqlWriter(target)
            writer.comment("Generated by import_questions_db_to_hono.py; do not edit.")
            writer.comment(f"pack_id={pack_id}")
            writer.comment(f"edge_database_sha256={database_sha256}")
            writer.comment(
                f"max_statement_bytes={MAX_D1_STATEMENT_BYTES} (D1 limit: 100000)"
            )
            writer.statement("PRAGMA defer_foreign_keys = ON")

            # Drop the virtual table first so SQLite/D1 also removes its shadow
            # tables.  D1's reserved _cf_KV table is never discovered or touched.
            for name, _ in reversed(virtual_tables):
                writer.statement(f"DROP TABLE IF EXISTS {_quote_identifier(name)}")
            for name, _ in reversed(regular_tables):
                writer.statement(f"DROP TABLE IF EXISTS {_quote_identifier(name)}")

            for _, create_sql in regular_tables:
                writer.statement(create_sql)
            for _, create_sql in virtual_tables:
                writer.statement(create_sql)

            for name, _ in regular_tables:
                table_counts[name] = _write_table_data(writer, conn, name)
            for name, _ in virtual_tables:
                table_counts[name] = _write_table_data(writer, conn, name)

            for _, create_sql in indexes:
                writer.statement(create_sql)
            # D1 rejects writable PRAGMA user_version with SQLITE_AUTH. The
            # pinned content version is stored in api_metadata instead.
            writer.statement("PRAGMA optimize")
            writer.statement("PRAGMA defer_foreign_keys = OFF")
        return {
            "statements": writer.statement_count,
            "maxStatementBytes": writer.max_statement_bytes,
            "tableRows": table_counts,
        }
    except (OSError, sqlite3.DatabaseError) as error:
        raise HonoSnapshotImportError(
            f"Could not export D1 SQL seed {output}: {error}"
        ) from error
    finally:
        if "conn" in locals():
            conn.close()


def _iter_sql_statements(path: Path) -> Iterable[str]:
    buffer: list[str] = []
    with path.open("r", encoding="utf-8", newline="") as source:
        for line in source:
            buffer.append(line)
            candidate = "".join(buffer)
            if sqlite3.complete_statement(candidate):
                if candidate.strip():
                    yield candidate
                buffer.clear()
    if "".join(buffer).strip(" \t\r\n-"):
        raise HonoSnapshotImportError(
            f"Generated D1 SQL ends with an incomplete statement: {path}"
        )


def _digest_sqlite_value(digest: Any, value: Any) -> None:
    if value is None:
        digest.update(b"N")
        return
    if isinstance(value, int):
        encoded = str(value).encode("ascii")
        digest.update(b"I" + struct.pack(">Q", len(encoded)) + encoded)
        return
    if isinstance(value, float):
        digest.update(b"F" + struct.pack(">d", value))
        return
    if isinstance(value, str):
        encoded = value.encode("utf-8")
        digest.update(b"T" + struct.pack(">Q", len(encoded)) + encoded)
        return
    if isinstance(value, bytes):
        digest.update(b"B" + struct.pack(">Q", len(value)) + value)
        return
    raise HonoSnapshotImportError(
        f"Cannot digest SQLite value type {type(value).__name__}."
    )


def _table_digest(conn: sqlite3.Connection, table: str) -> str:
    columns, _, rows = _iter_table_rows(conn, table)
    digest = hashlib.sha256()
    for column in columns:
        _digest_sqlite_value(digest, column)
    for row in rows:
        digest.update(b"R")
        for value in row:
            _digest_sqlite_value(digest, value)
    return digest.hexdigest()


def _fts_match_digest(conn: sqlite3.Connection, expression: str) -> str:
    digest = hashlib.sha256()
    for row in conn.execute(
        """
        SELECT question_id, text
        FROM questions_fts
        WHERE questions_fts MATCH ?
        ORDER BY question_id
        """,
        (expression,),
    ):
        digest.update(b"R")
        for value in row:
            _digest_sqlite_value(digest, value)
    return digest.hexdigest()


def _representative_fts_expression(conn: sqlite3.Connection) -> str:
    for (text,) in conn.execute(
        "SELECT text FROM questions_fts WHERE text <> '' LIMIT 100"
    ):
        if not isinstance(text, str):
            continue
        match = re.search(r"[^\W_]{3,}", text, flags=re.UNICODE)
        if match:
            return '"' + match.group(0).replace('"', '""') + '"'
    return '"icosion_no_match_probe"'


def _roundtrip_check(
    source_database: Path,
    sql_path: Path,
    temporary_root: Path,
) -> None:
    roundtrip_path = temporary_root / "d1_roundtrip.db"
    try:
        target = sqlite3.connect(roundtrip_path)
        target.execute("PRAGMA foreign_keys = ON")
        target.execute("BEGIN")
        for statement in _iter_sql_statements(sql_path):
            size = len(statement.strip().encode("utf-8"))
            if size > MAX_D1_STATEMENT_BYTES:
                raise HonoSnapshotImportError(
                    f"Round-trip found an oversized SQL statement ({size} bytes)."
                )
            target.execute(statement)
        target.commit()

        if str(target.execute("PRAGMA quick_check").fetchone()[0]).lower() != "ok":
            raise HonoSnapshotImportError("D1 SQL round-trip quick_check failed.")
        foreign_key_error = target.execute("PRAGMA foreign_key_check").fetchone()
        if foreign_key_error is not None:
            raise HonoSnapshotImportError(
                f"D1 SQL round-trip has a foreign-key violation: {foreign_key_error!r}"
            )

        source = sqlite3.connect(
            f"{source_database.as_uri()}?mode=ro",
            uri=True,
        )
        try:
            source_regular, source_virtual, _ = _schema_objects(source)
            if _schema_contract(source) != _schema_contract(target):
                raise HonoSnapshotImportError(
                    "D1 SQL round-trip changed the logical SQLite schema."
                )
            for table, _ in source_regular + source_virtual:
                source_count = int(
                    source.execute(
                        f"SELECT count(*) FROM {_quote_identifier(table)}"
                    ).fetchone()[0]
                )
                target_count = int(
                    target.execute(
                        f"SELECT count(*) FROM {_quote_identifier(table)}"
                    ).fetchone()[0]
                )
                if source_count != target_count:
                    raise HonoSnapshotImportError(
                        f"D1 SQL round-trip row mismatch in {table}: "
                        f"{source_count} != {target_count}"
                    )
                source_digest = _table_digest(source, table)
                target_digest = _table_digest(target, table)
                if source_digest != target_digest:
                    raise HonoSnapshotImportError(
                        f"D1 SQL round-trip value mismatch in {table}: "
                        f"{source_digest} != {target_digest}"
                    )
            source_schema_version = int(
                source.execute("PRAGMA user_version").fetchone()[0]
            )
            target_schema_metadata = target.execute(
                "SELECT value FROM api_metadata WHERE key = 'content_schema_version'"
            ).fetchone()
            if (
                target_schema_metadata is None
                or int(target_schema_metadata[0]) != source_schema_version
            ):
                raise HonoSnapshotImportError(
                    "D1 SQL round-trip lost the content schema version metadata."
                )
            fts_expression = _representative_fts_expression(source)
            if _fts_match_digest(source, fts_expression) != _fts_match_digest(
                target, fts_expression
            ):
                raise HonoSnapshotImportError(
                    "D1 SQL round-trip changed FTS5 MATCH results."
                )
        finally:
            source.close()
    except sqlite3.DatabaseError as error:
        raise HonoSnapshotImportError(
            f"Generated SQL could not be loaded as a D1-compatible SQLite seed: {error}"
        ) from error
    finally:
        if "target" in locals():
            target.close()


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return (
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    ).encode("utf-8")


def _manifest_path(path: Path, manifest: Path) -> str:
    try:
        return path.relative_to(manifest.parent).as_posix()
    except ValueError:
        return path.as_posix()


def _build_edge_manifest(
    *,
    outputs: dict[str, Path],
    compiler_manifest: dict[str, Any],
    pack_id: str,
    pack_label: str,
    counts: dict[str, int],
    content_schema_version: int,
    source_database_sha256: str,
    edge_database_sha256: str,
    d1_sql_sha256: str,
    staged_db: Path,
    staged_sql: Path,
    sql_stats: dict[str, Any],
    deterministic_timestamp: str | None,
) -> dict[str, Any]:
    manifest_path = outputs["manifest"]
    return {
        "manifestVersion": 1,
        "target": "hono-d1",
        "apiSchemaVersion": API_SCHEMA_VERSION,
        "contentSchemaVersion": content_schema_version,
        "compilerVersion": compiler_manifest.get("compilerVersion"),
        "pack": {"id": pack_id, "label": pack_label},
        "explanationProfile": compiler_manifest.get("explanationProfile"),
        "generatedAt": deterministic_timestamp,
        "inputs": compiler_manifest.get("inputs", []),
        "input": compiler_manifest.get("input"),
        "identity": compiler_manifest.get("identity"),
        "quality": compiler_manifest.get("quality"),
        "schema": compiler_manifest.get("schema"),
        "counts": counts,
        "artifacts": {
            "sqlite": {
                "path": _manifest_path(outputs["sqlite"], manifest_path),
                "bytes": staged_db.stat().st_size,
                "sha256": edge_database_sha256,
                "contentDatabaseSha256": source_database_sha256,
            },
            "d1Sql": {
                "path": _manifest_path(outputs["d1_sql"], manifest_path),
                "bytes": staged_sql.stat().st_size,
                "sha256": d1_sql_sha256,
                **sql_stats,
            },
            "buildSummary": _manifest_path(outputs["build_summary"], manifest_path),
            "qualityReport": _manifest_path(outputs["quality_report"], manifest_path),
        },
        "d1": {
            "binding": "QUESTIONS_DB",
            "databaseName": "icosion-questions",
            "importCommand": (
                "npx wrangler d1 execute QUESTIONS_DB --local --file "
                + _manifest_path(outputs["d1_sql"], manifest_path)
            ),
        },
    }


def _write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def _replace_with_retry(source: Path, destination: Path) -> None:
    delays = (0.05, 0.1, 0.2, 0.4, 0.8, 1.0)
    for attempt, delay in enumerate((*delays, 0.0)):
        try:
            os.replace(source, destination)
            return
        except PermissionError as error:
            if attempt >= len(delays) or getattr(error, "winerror", None) not in (
                5,
                32,
            ):
                raise
            time.sleep(delay)


def _unlink_with_retry(path: Path) -> None:
    delays = (0.05, 0.1, 0.2, 0.4, 0.8, 1.0)
    for attempt, delay in enumerate((*delays, 0.0)):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError as error:
            if attempt >= len(delays) or getattr(error, "winerror", None) not in (
                5,
                32,
            ):
                raise
            time.sleep(delay)


def _publish(staged_outputs: dict[str, Path], outputs: dict[str, Path]) -> list[str]:
    if set(staged_outputs) != set(outputs):
        raise HonoSnapshotImportError(
            "Staged and destination publication sets do not match."
        )
    missing = [name for name, path in staged_outputs.items() if not path.is_file()]
    if missing:
        raise HonoSnapshotImportError(
            "Staged publication is incomplete: " + ", ".join(sorted(missing))
        )
    for destination in outputs.values():
        destination.parent.mkdir(parents=True, exist_ok=True)

    required_by_volume: dict[str, int] = {}
    probe_by_volume: dict[str, Path] = {}
    for name, destination in outputs.items():
        volume = destination.anchor.casefold()
        required_by_volume[volume] = (
            required_by_volume.get(volume, 0) + staged_outputs[name].stat().st_size
        )
        probe_by_volume[volume] = destination.parent
    for volume, required in required_by_volume.items():
        free = shutil.disk_usage(probe_by_volume[volume]).free
        if free < required + 64 * 1024 * 1024:
            raise HonoSnapshotImportError(
                f"Insufficient free space on {volume or probe_by_volume[volume]} "
                f"for rollback-safe publication: need at least "
                f"{required + 64 * 1024 * 1024} bytes, found {free}."
            )

    token = uuid.uuid4().hex
    prepared = {
        name: destination.with_name(f".{destination.name}.publish-{token}")
        for name, destination in outputs.items()
    }
    backups = {
        name: destination.with_name(f".{destination.name}.backup-{token}")
        for name, destination in outputs.items()
    }
    originally_present = {
        name: destination.exists() for name, destination in outputs.items()
    }
    committed: set[str] = set()
    try:
        for name, prepared_path in prepared.items():
            shutil.copyfile(staged_outputs[name], prepared_path)
            if prepared_path.stat().st_size != staged_outputs[name].stat().st_size:
                raise HonoSnapshotImportError(
                    f"Prepared publication copy is truncated: {prepared_path}"
                )
        for name, destination in outputs.items():
            if originally_present[name]:
                _replace_with_retry(destination, backups[name])
        for name, destination in outputs.items():
            _replace_with_retry(prepared[name], destination)
            committed.add(name)
    except Exception as publication_error:
        rollback_errors: list[str] = []
        for name, destination in reversed(list(outputs.items())):
            try:
                if backups[name].exists():
                    _unlink_with_retry(destination)
                    _replace_with_retry(backups[name], destination)
                elif name in committed and not originally_present[name]:
                    _unlink_with_retry(destination)
            except OSError as rollback_error:
                rollback_errors.append(f"{destination}: {rollback_error}")
        if rollback_errors:
            raise HonoSnapshotImportError(
                "Artifact publication failed and rollback was incomplete. "
                "Recovery backups use suffix "
                f".backup-{token}: {'; '.join(rollback_errors)}"
            ) from publication_error
        raise HonoSnapshotImportError(
            f"Artifact publication failed; all prior outputs were restored: "
            f"{publication_error}"
        ) from publication_error
    finally:
        for path in prepared.values():
            try:
                _unlink_with_retry(path)
            except OSError:
                pass
    cleanup_warnings: list[str] = []
    for path in backups.values():
        try:
            _unlink_with_retry(path)
        except OSError as error:
            cleanup_warnings.append(
                "Publication succeeded, but a recoverable prior-artifact backup "
                f"could not be removed: {path} ({error})"
            )
    return cleanup_warnings


def _run(args: argparse.Namespace) -> dict[str, Any]:
    inputs, outputs, pack_id, pack_label = _resolve_arguments(args)
    deterministic_timestamp = _deterministic_timestamp(args.imported_at)
    args.imported_at = deterministic_timestamp
    outputs["sqlite"].parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(
        dir=outputs["sqlite"].parent,
        prefix=f".{outputs['sqlite'].name}.hono-staging-",
        # On Windows, virus scanners can briefly retain a failed build's large
        # SQLite file.  Cleanup must never mask the actual compiler/export error.
        ignore_cleanup_errors=True,
    ) as temporary_directory:
        staging_root = Path(temporary_directory)
        staged_db = staging_root / "questions.db"
        staged_compiler_manifest = _output_sidecar(staged_db, ".manifest.json")
        staged_compiler_hash = _output_sidecar(staged_db, ".sha256")
        staged_summary = staging_root / "build_summary.md"
        staged_quality = staging_root / "data_quality_report.json"
        staged_sql = staging_root / "questions.d1.sql"
        staged_taxonomy = (
            staging_root / "generated_taxonomy.json"
            if "generated_taxonomy" in outputs
            else None
        )

        command = _compiler_command(
            args=args,
            inputs=inputs,
            pack_id=pack_id,
            pack_label=pack_label,
            staged_db=staged_db,
            staged_summary=staged_summary,
            staged_quality=staged_quality,
            staged_taxonomy=staged_taxonomy,
        )
        _run_compiler(command, cwd=staging_root)
        if not staged_db.is_file() or not staged_compiler_manifest.is_file():
            raise HonoSnapshotImportError(
                "Compiler reported success without publishing its database/manifest."
            )
        compiler_manifest = _read_json(staged_compiler_manifest)
        quality_report = _read_json(staged_quality)
        source_database_sha256 = _sha256_file(staged_db)
        expected_source_hash = staged_compiler_hash.read_text(encoding="utf-8").strip()
        if source_database_sha256 != expected_source_hash:
            raise HonoSnapshotImportError(
                "Compiler database hash does not match its published sidecar."
            )
        _validate_compiler_contract(
            staged_db,
            compiler_manifest=compiler_manifest,
            quality_report=quality_report,
            source_database_sha256=source_database_sha256,
            pack_id=pack_id,
            pack_label=pack_label,
            explanation_profile=args.explanation_profile,
            allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
        )
        quarantined_questions = _enforce_quarantine_policy(
            compiler_manifest,
            allow_quarantined_questions=args.allow_quarantined_questions,
            quality_report=quality_report,
        )

        counts, schema_version = _extend_and_audit_database(
            staged_db,
            pack_id=pack_id,
            pack_label=pack_label,
            compiler_manifest=compiler_manifest,
            source_database_sha256=source_database_sha256,
            deterministic_timestamp=deterministic_timestamp,
        )
        edge_database_sha256 = _sha256_file(staged_db)
        sql_stats = _export_d1_sql(
            staged_db,
            staged_sql,
            pack_id=pack_id,
            database_sha256=edge_database_sha256,
        )
        if not args.no_roundtrip_check:
            _roundtrip_check(staged_db, staged_sql, staging_root)
        if staged_db.stat().st_size > MAX_D1_DATABASE_BYTES:
            raise HonoSnapshotImportError(
                "Edge SQLite artifact exceeds D1's 10 GB database limit "
                f"({staged_db.stat().st_size} bytes)."
            )
        if staged_sql.stat().st_size > MAX_D1_IMPORT_BYTES:
            raise HonoSnapshotImportError(
                "D1 seed exceeds Wrangler's 5 GiB import-file limit "
                f"({staged_sql.stat().st_size} bytes)."
            )
        d1_sql_sha256 = _sha256_file(staged_sql)

        manifest = _build_edge_manifest(
            outputs=outputs,
            compiler_manifest=compiler_manifest,
            pack_id=pack_id,
            pack_label=pack_label,
            counts=counts,
            content_schema_version=schema_version,
            source_database_sha256=source_database_sha256,
            edge_database_sha256=edge_database_sha256,
            d1_sql_sha256=d1_sql_sha256,
            staged_db=staged_db,
            staged_sql=staged_sql,
            sql_stats=sql_stats,
            deterministic_timestamp=deterministic_timestamp,
        )
        staged_manifest = staging_root / "edge_manifest.json"
        staged_sqlite_hash = staging_root / "questions.db.edge.sha256"
        staged_sql_hash = staging_root / "questions.d1.sql.sha256"
        _write_bytes(staged_manifest, _json_bytes(manifest))
        _write_bytes(staged_sqlite_hash, f"{edge_database_sha256}\n".encode())
        _write_bytes(staged_sql_hash, f"{d1_sql_sha256}\n".encode())

        staged_outputs = {
            "sqlite": staged_db,
            "sqlite_hash": staged_sqlite_hash,
            "d1_sql": staged_sql,
            "d1_sql_hash": staged_sql_hash,
            "manifest": staged_manifest,
            "build_summary": staged_summary,
            "quality_report": staged_quality,
        }
        if staged_taxonomy is not None:
            staged_outputs["generated_taxonomy"] = staged_taxonomy
        publication_warnings = _publish(staged_outputs, outputs)

    warnings = []
    warnings.extend(publication_warnings)
    if quarantined_questions:
        warnings.append(
            f"The compiler quarantined and excluded {quarantined_questions} "
            "source question row(s); review the quality report before remote publish."
        )
    if outputs["sqlite"].stat().st_size > D1_FREE_DATABASE_BYTES:
        warnings.append(
            "The edge SQLite artifact exceeds D1 Free's 500 MB per-database "
            "allowance; use a paid database or publish smaller per-pack databases."
        )
    return {
        "pack": {"id": pack_id, "label": pack_label},
        "sqlite": str(outputs["sqlite"]),
        "sqliteSha256": edge_database_sha256,
        "d1Sql": str(outputs["d1_sql"]),
        "d1SqlSha256": d1_sql_sha256,
        "manifest": str(outputs["manifest"]),
        "counts": counts,
        "contentSchemaVersion": schema_version,
        "apiSchemaVersion": API_SCHEMA_VERSION,
        "quarantinedQuestions": quarantined_questions,
        "roundtripChecked": not args.no_roundtrip_check,
        "warnings": warnings,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = _argument_parser()
    args = parser.parse_args(argv)
    try:
        result = _run(args)
        print("\nHono/D1 snapshot publication complete:")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except HonoSnapshotImportError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("error: import interrupted", file=sys.stderr)
        return 130
    except Exception as error:  # pragma: no cover - defensive CLI boundary.
        print(f"error: unexpected failure: {error}", file=sys.stderr)
        if args.debug:
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
