from __future__ import annotations

import hashlib
from io import StringIO
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from content_identity import question_uuid
from import_questions_db_to_hono import (
    HonoSnapshotImportError,
    MAX_D1_STATEMENT_BYTES,
    _D1SqlWriter,
    _argument_parser,
    _enforce_quarantine_policy,
    _iter_sql_statements,
    _publish,
    _sql_literal,
    _write_table_data,
)


SCRIPT_PATH = Path(__file__).with_name(
    "import_questions_db_to_hono.py"
).resolve()


def _snapshot() -> list[dict[str, object]]:
    return [
        {
            "id": "quiz-001",
            "name": "Edge teaching quiz",
            "type": "revision",
            "savedAt": 123456789,
            "questionsCount": 1,
            "data": {
                "name": "Edge teaching quiz",
                "questions": [
                    {
                        "id": "question-001",
                        "text": "Quel est le diagnostic d'aujourd'hui ?\nChoisir; une réponse.",
                        "type": "QCS",
                        "categoryId": "cat-medicine",
                        "categoryName": "Medicine",
                        "subcategoryId": "topic-general",
                        "subcategoryName": "General",
                        "language": "fr",
                        "Tag": ["Externat", "EMD1 2024"],
                        "explanation": "L'explication générale; reste lisible.",
                        "suggestionsLocal": [
                            {
                                "id": "A",
                                "text": "Réponse d'aujourd'hui",
                                "isCorrect": True,
                                "explanation": "L'option A est correcte.",
                            },
                            {
                                "id": "B",
                                "text": "Autre réponse",
                                "isCorrect": False,
                                "explanation": "L'option B est incorrecte.",
                            },
                        ],
                    }
                ],
            },
        }
    ]


def _taxonomy() -> dict[str, object]:
    return {
        "modules": [
            {
                "sourceKey": "cat-medicine",
                "name": "Medicine",
                "studyLevel": 1,
                "orderIndex": 0,
            }
        ]
    }


class HonoImportCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.input_path = self.root / "questions.json"
        self.taxonomy_path = self.root / "taxonomy.json"
        self.input_path.write_text(
            json.dumps(_snapshot(), ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        self.taxonomy_path.write_text(
            json.dumps(_taxonomy(), ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _paths(self, directory: Path) -> dict[str, Path]:
        return {
            "sqlite": directory / "questions.db",
            "sql": directory / "questions.d1.sql",
            "manifest": directory / "questions.edge.json",
            "summary": directory / "build_summary.md",
            "quality": directory / "data_quality_report.json",
        }

    def _command(
        self,
        paths: dict[str, Path],
        *,
        overwrite: bool = False,
    ) -> list[str]:
        command = [
            sys.executable,
            str(SCRIPT_PATH),
            "--input",
            str(self.input_path),
            "--pack-id",
            "test_pack",
            "--pack-label",
            "Test Pack",
            "--taxonomy",
            str(self.taxonomy_path),
            "--sqlite-out",
            str(paths["sqlite"]),
            "--d1-sql-out",
            str(paths["sql"]),
            "--manifest-out",
            str(paths["manifest"]),
            "--build-summary-out",
            str(paths["summary"]),
            "--quality-report-out",
            str(paths["quality"]),
        ]
        if overwrite:
            command.append("--overwrite")
        return command

    def _run(
        self,
        paths: dict[str, Path],
        *,
        overwrite: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self._command(paths, overwrite=overwrite),
            cwd=self.root,
            env={**os.environ, "SOURCE_DATE_EPOCH": "0"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )

    def test_explanation_flag_aliases_select_expected_profiles(self) -> None:
        parser = _argument_parser()
        common = [
            "--input",
            str(self.input_path),
            "--pack-id",
            "test_pack",
        ]
        expected = {
            "--full-explanation": "full-explanation",
            "--without-options-explanation": "without-option-explanation",
            "--without-questions-explanation": "without-question-explanation",
            "--without-all-explanation": "without-all-explanation",
        }
        for flag, profile in expected.items():
            with self.subTest(flag=flag):
                args = parser.parse_args([*common, flag])
                self.assertEqual(profile, args.explanation_profile)

        self.assertEqual(
            "full-explanation",
            parser.parse_args(common).explanation_profile,
        )

    def test_explanation_profile_and_alias_cannot_be_combined(self) -> None:
        parser = _argument_parser()
        with self.assertRaises(SystemExit):
            parser.parse_args(
                [
                    "--input",
                    str(self.input_path),
                    "--pack-id",
                    "test_pack",
                    "--explanation-profile",
                    "full-explanation",
                    "--without-all-explanation",
                ]
            )

    def test_compiles_sqlite_and_roundtrippable_d1_seed(self) -> None:
        paths = self._paths(self.root / "published")
        result = self._run(paths)

        self.assertEqual(0, result.returncode, result.stderr)
        for path in paths.values():
            self.assertTrue(path.is_file(), path)
        sqlite_hash_path = paths["sqlite"].with_name("questions.db.sha256")
        sql_hash_path = paths["sql"].with_name("questions.d1.sql.sha256")
        self.assertTrue(sqlite_hash_path.is_file())
        self.assertTrue(sql_hash_path.is_file())
        self.assertEqual(
            hashlib.sha256(paths["sqlite"].read_bytes()).hexdigest(),
            sqlite_hash_path.read_text(encoding="utf-8").strip(),
        )
        self.assertEqual(
            hashlib.sha256(paths["sql"].read_bytes()).hexdigest(),
            sql_hash_path.read_text(encoding="utf-8").strip(),
        )

        database = sqlite3.connect(paths["sqlite"])
        try:
            self.assertEqual("ok", database.execute("PRAGMA quick_check").fetchone()[0])
            self.assertIsNone(database.execute("PRAGMA foreign_key_check").fetchone())
            self.assertEqual(10, database.execute("PRAGMA user_version").fetchone()[0])
            question = database.execute(
                "SELECT source_key, revision_hash, text FROM questions"
            ).fetchone()
            self.assertIsNotNone(question)
            self.assertEqual(
                question_uuid("icosion-legacy-test_pack", "question-001"),
                question[0],
            )
            self.assertRegex(question[1], r"^[0-9a-f]{64}$")
            self.assertIn("d'aujourd'hui", question[2])
            self.assertEqual(
                1,
                database.execute(
                    "SELECT count(*) FROM questions_fts "
                    "WHERE questions_fts MATCH 'diagnostic'"
                ).fetchone()[0],
            )
            metadata = dict(database.execute("SELECT key, value FROM api_metadata"))
            self.assertEqual("test_pack", metadata["pack_id"])
            self.assertEqual("10", metadata["content_schema_version"])
            self.assertEqual("1", metadata["api_schema_version"])
            self.assertEqual("1", metadata["question_count"])
            self.assertEqual("1970-01-01T00:00:00Z", metadata["generated_at"])
            self.assertEqual(
                metadata["database_sha256"],
                metadata["source_content_database_sha256"],
            )
        finally:
            database.close()

        statements = list(_iter_sql_statements(paths["sql"]))
        self.assertTrue(statements)
        self.assertLessEqual(
            max(len(statement.strip().encode("utf-8")) for statement in statements),
            MAX_D1_STATEMENT_BYTES,
        )
        sql_text = paths["sql"].read_text(encoding="utf-8")
        self.assertNotIn("BEGIN TRANSACTION", sql_text)
        self.assertNotIn("PRAGMA user_version", sql_text)
        self.assertIn("PRAGMA optimize;", sql_text)
        self.assertNotIn("CREATE TABLE 'questions_fts_data'", sql_text)
        self.assertIn("CREATE VIRTUAL TABLE questions_fts USING fts5", sql_text)
        self.assertIn("L''explication générale; reste lisible.", sql_text)

        manifest = json.loads(paths["manifest"].read_text(encoding="utf-8"))
        self.assertEqual("hono-d1", manifest["target"])
        self.assertEqual("QUESTIONS_DB", manifest["d1"]["binding"])
        self.assertEqual(1, manifest["counts"]["questions"])
        self.assertEqual(
            sqlite_hash_path.read_text(encoding="utf-8").strip(),
            manifest["artifacts"]["sqlite"]["sha256"],
        )
        self.assertNotEqual(
            manifest["artifacts"]["sqlite"]["sha256"],
            manifest["artifacts"]["sqlite"]["contentDatabaseSha256"],
        )

    def test_fixed_epoch_builds_have_identical_database_and_seed(self) -> None:
        first = self._paths(self.root / "first")
        second = self._paths(self.root / "second")

        first_result = self._run(first)
        second_result = self._run(second)

        self.assertEqual(0, first_result.returncode, first_result.stderr)
        self.assertEqual(0, second_result.returncode, second_result.stderr)
        self.assertEqual(first["sqlite"].read_bytes(), second["sqlite"].read_bytes())
        self.assertEqual(first["sql"].read_bytes(), second["sql"].read_bytes())

    def test_failed_overwrite_preserves_every_published_artifact(self) -> None:
        paths = self._paths(self.root / "preserved")
        first_result = self._run(paths)
        self.assertEqual(0, first_result.returncode, first_result.stderr)
        watched = [
            *paths.values(),
            paths["sqlite"].with_name("questions.db.sha256"),
            paths["sql"].with_name("questions.d1.sql.sha256"),
        ]
        before = {path: path.read_bytes() for path in watched}
        self.input_path.write_text("[]\n", encoding="utf-8")

        failed = self._run(paths, overwrite=True)

        self.assertEqual(2, failed.returncode)
        self.assertIn("No questions found", failed.stderr)
        self.assertEqual(before, {path: path.read_bytes() for path in watched})

    def test_existing_output_requires_explicit_overwrite(self) -> None:
        paths = self._paths(self.root / "existing")
        first_result = self._run(paths)
        self.assertEqual(0, first_result.returncode, first_result.stderr)

        rejected = self._run(paths)

        self.assertEqual(2, rejected.returncode)
        self.assertIn("Pass --overwrite", rejected.stderr)


class D1SqlWriterTests(unittest.TestCase):
    def test_literals_escape_text_blob_and_null(self) -> None:
        self.assertEqual("'d''aujourd''hui'", _sql_literal("d'aujourd'hui"))
        self.assertEqual("X'00FF'", _sql_literal(b"\x00\xff"))
        self.assertEqual("NULL", _sql_literal(None))

    def test_float_literal_roundtrips_exactly(self) -> None:
        value = 0.929878913808245
        target = sqlite3.connect(":memory:")
        try:
            actual = target.execute(f"SELECT {_sql_literal(value)}").fetchone()[0]
        finally:
            target.close()
        self.assertEqual(value.hex(), actual.hex())

    def test_statement_reader_preserves_embedded_carriage_returns(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "seed.sql"
            expected = "line one\rline two\r\nline three\nline four"
            path.write_text(
                "CREATE TABLE sample (value TEXT);\r\n"
                + "INSERT INTO sample VALUES ("
                + _sql_literal(expected)
                + ");\r\n",
                encoding="utf-8",
                newline="",
            )
            target = sqlite3.connect(":memory:")
            try:
                for statement in _iter_sql_statements(path):
                    target.execute(statement)
                actual = target.execute("SELECT value FROM sample").fetchone()[0]
                self.assertEqual(expected, actual)
            finally:
                target.close()
    def test_non_finite_float_is_rejected(self) -> None:
        with self.assertRaises(HonoSnapshotImportError):
            _sql_literal(float("nan"))

    def test_statement_over_d1_limit_is_rejected(self) -> None:
        writer = _D1SqlWriter(StringIO())
        with self.assertRaises(HonoSnapshotImportError):
            writer.statement("SELECT '" + "x" * MAX_D1_STATEMENT_BYTES + "'")

    def test_quarantine_requires_explicit_not_ready_override(self) -> None:
        manifest = {"quality": {"quarantinedQuestions": 3}}
        with self.assertRaisesRegex(
            HonoSnapshotImportError,
            "--allow-quarantined-questions",
        ):
            _enforce_quarantine_policy(
                manifest,
                allow_quarantined_questions=False,
            )
        self.assertEqual(
            3,
            _enforce_quarantine_policy(
                manifest,
                allow_quarantined_questions=True,
            ),
        )

    def test_large_text_row_is_reassembled_with_bounded_updates(self) -> None:
        source = sqlite3.connect(":memory:")
        source.execute(
            "CREATE TABLE explanations (id INTEGER PRIMARY KEY, text TEXT NOT NULL)"
        )
        expected = ("Longue explication d'aujourd'hui;\n" * 6_000).strip()
        source.execute(
            "INSERT INTO explanations (id, text) VALUES (?, ?)",
            (1, expected),
        )
        output = StringIO()
        writer = _D1SqlWriter(output)

        row_count = _write_table_data(writer, source, "explanations")

        self.assertEqual(1, row_count)
        sql = output.getvalue()
        self.assertIn("UPDATE \"explanations\"", sql)
        statements = []
        buffer = ""
        for line in sql.splitlines(keepends=True):
            buffer += line
            if sqlite3.complete_statement(buffer):
                statements.append(buffer)
                buffer = ""
        self.assertTrue(statements)
        self.assertLessEqual(
            max(len(statement.strip().encode("utf-8")) for statement in statements),
            MAX_D1_STATEMENT_BYTES,
        )
        target = sqlite3.connect(":memory:")
        try:
            target.execute(
                "CREATE TABLE explanations (id INTEGER PRIMARY KEY, text TEXT NOT NULL)"
            )
            for statement in statements:
                target.execute(statement)
            self.assertEqual(
                expected,
                target.execute(
                    "SELECT text FROM explanations WHERE id = 1"
                ).fetchone()[0],
            )
        finally:
            source.close()
            target.close()


class AtomicPublicationTests(unittest.TestCase):
    def test_commit_failure_restores_all_previous_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            staged_root = root / "staged"
            output_root = root / "published"
            staged_root.mkdir()
            output_root.mkdir()
            names = ("one", "two", "three")
            staged: dict[str, Path] = {}
            outputs: dict[str, Path] = {}
            for name in names:
                staged[name] = staged_root / f"{name}.txt"
                outputs[name] = output_root / f"{name}.txt"
                staged[name].write_text(f"new-{name}", encoding="utf-8")
                outputs[name].write_text(f"old-{name}", encoding="utf-8")

            real_replace = os.replace
            failed = False

            def fail_second_prepared(source: object, destination: object) -> None:
                nonlocal failed
                source_path = Path(source)
                destination_path = Path(destination)
                if (
                    not failed
                    and ".publish-" in source_path.name
                    and destination_path == outputs["two"]
                ):
                    failed = True
                    raise OSError("simulated publication failure")
                real_replace(source_path, destination_path)

            with mock.patch(
                "import_questions_db_to_hono.os.replace",
                side_effect=fail_second_prepared,
            ):
                with self.assertRaisesRegex(
                    HonoSnapshotImportError,
                    "all prior outputs were restored",
                ):
                    _publish(staged, outputs)

            self.assertTrue(failed)
            for name in names:
                self.assertEqual(
                    f"old-{name}", outputs[name].read_text(encoding="utf-8")
                )
            self.assertEqual([], list(output_root.glob(".*.publish-*")))
            self.assertEqual([], list(output_root.glob(".*.backup-*")))


if __name__ == "__main__":
    unittest.main()
