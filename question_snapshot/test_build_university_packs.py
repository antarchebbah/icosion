from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from build_university_packs import (
    BuildConfig,
    PackBuildError,
    _argument_parser,
    _parse_args,
    build_university_packs,
)


_STUB_COMPILER = r'''
import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path


def row_count(decoded):
    def envelope_count(value):
        data = value.get("data")
        if isinstance(data, dict) and isinstance(data.get("questions"), list):
            return sum(isinstance(row, dict) for row in data["questions"])
        if isinstance(value.get("questions"), list):
            return sum(isinstance(row, dict) for row in value["questions"])
        return None

    if isinstance(decoded, list):
        count = 0
        for item in decoded:
            if not isinstance(item, dict):
                continue
            nested = envelope_count(item)
            count += 1 if nested is None else nested
        return count
    if isinstance(decoded, dict):
        return envelope_count(decoded) or 0
    return 0


parser = argparse.ArgumentParser()
parser.add_argument("--input", action="append", required=True)
parser.add_argument("--taxonomy", required=True)
parser.add_argument("--generated-taxonomy-out")
parser.add_argument("--identity-registry", required=True)
parser.add_argument("--pack-id", required=True)
parser.add_argument("--pack-label", required=True)
parser.add_argument("--allow-missing-exam-occurrences", action="store_true")
parser.add_argument("--explanation-profile", required=True)
parser.add_argument("--duplicate-revision-policy", required=True)
parser.add_argument("--build-summary-out", required=True)
parser.add_argument("--quality-report-out", required=True)
parser.add_argument("--sqlite-out", required=True)
parser.add_argument("--overwrite", action="store_true")
args = parser.parse_args()

log_path = os.environ.get("STUB_COMPILER_LOG")
if log_path:
    with Path(log_path).open("a", encoding="utf-8") as log:
        log.write(json.dumps({
            "packId": args.pack_id,
            "label": args.pack_label,
            "inputs": [Path(value).name for value in args.input],
            "explanationProfile": args.explanation_profile,
            "allowMissingExamOccurrences": args.allow_missing_exam_occurrences,
            "duplicateRevisionPolicy": args.duplicate_revision_policy,
        }) + "\n")
if os.environ.get("FAIL_PACK_ID") == args.pack_id:
    raise SystemExit(23)

if args.taxonomy == "auto":
    taxonomy_path = Path(args.generated_taxonomy_out)
    taxonomy_path.parent.mkdir(parents=True, exist_ok=True)
    taxonomy_path.write_text(
        json.dumps({"version": 2, "modules": [{
            "sourceKey": f"{args.pack_id}_module",
            "name": "Module",
            "studyLevel": 1,
            "orderIndex": 0,
        }]}) + "\n",
        encoding="utf-8",
    )
else:
    taxonomy_path = Path(args.taxonomy)

questions = 0
for input_value in args.input:
    questions += row_count(json.loads(Path(input_value).read_text(encoding="utf-8-sig")))

database_path = Path(args.sqlite_out)
database_path.parent.mkdir(parents=True, exist_ok=True)
connection = sqlite3.connect(database_path)
connection.execute("PRAGMA user_version = 10")
connection.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY)")
connection.execute("CREATE TABLE questions_fts (id INTEGER PRIMARY KEY)")
for index in range(questions):
    connection.execute("INSERT INTO questions(id) VALUES (?)", (index + 1,))
    connection.execute("INSERT INTO questions_fts(id) VALUES (?)", (index + 1,))
connection.commit()
connection.close()

database_bytes = database_path.read_bytes()
database_hash = hashlib.sha256(database_bytes).hexdigest()
hash_path = database_path.parent / f"{database_path.name}.sha256"
manifest_path = database_path.parent / f"{database_path.name}.manifest.json"
hash_path.write_text(database_hash, encoding="utf-8")
identity_path = Path(args.identity_registry)
identity_hash = hashlib.sha256(identity_path.read_bytes()).hexdigest()
taxonomy_hash = hashlib.sha256(taxonomy_path.read_bytes()).hexdigest()
pack = {"id": args.pack_id, "label": args.pack_label}
manifest = {
    "manifestVersion": 3,
    "contentSchemaVersion": 10,
    "compilerVersion": "10.1.0",
    "pack": pack,
    "taxonomy": {"path": str(taxonomy_path), "sha256": taxonomy_hash},
    "identity": {
        "identityEpoch": 2,
        "registry": {"path": str(identity_path), "sha256": identity_hash},
    },
    "database": {
        "path": str(database_path),
        "sha256": database_hash,
        "bytes": len(database_bytes),
    },
    "reports": {
        "buildSummary": str(Path(args.build_summary_out)),
        "dataQuality": str(Path(args.quality_report_out)),
    },
    "quality": {"importedQuestions": questions},
    "duplicateRevisionResolution": {
        "policy": args.duplicate_revision_policy,
        "crossInputOverrideCount": 0,
        "crossInputOverrideSamples": [],
        "crossInputMetadataChangeCount": 0,
        "crossInputMetadataChangeSamples": [],
        "supersededByQuarantinedWinnerCount": 0,
        "supersededByQuarantinedWinnerSamples": [],
        "duplicateQuarantinedCandidatesCount": 0,
        "duplicateQuarantinedCandidatesSamples": [],
    },
}
if os.environ.get("MISMATCH_OVERRIDE_SAMPLES"):
    manifest["duplicateRevisionResolution"]["crossInputOverrideCount"] = 1
    manifest["duplicateRevisionResolution"]["crossInputOverrideSamples"] = [
        {"record": "manifest"}
    ]
manifest_path.write_text(json.dumps(manifest) + "\n", encoding="utf-8")
summary_path = Path(args.build_summary_out)
summary_path.parent.mkdir(parents=True, exist_ok=True)
summary_path.write_text(f"# Stub build\n\nQuestions: {questions}\n", encoding="utf-8")
quality_path = Path(args.quality_report_out)
quality_path.parent.mkdir(parents=True, exist_ok=True)
quality_report = {
    "buildStatus": "passed",
    "pack": pack,
    "summary": {"questions": questions},
    "duplicateRevisionResolution": {
        "policy": args.duplicate_revision_policy,
        "crossInputOverrideCount": 0,
        "crossInputOverrideSamples": [],
        "crossInputOverrides": [],
        "crossInputMetadataChangeCount": 0,
        "crossInputMetadataChangeSamples": [],
        "crossInputMetadataChanges": [],
        "supersededByQuarantinedWinnerCount": 0,
        "supersededByQuarantinedWinnerSamples": [],
        "supersededByQuarantinedWinner": [],
        "duplicateQuarantinedCandidatesCount": 0,
        "duplicateQuarantinedCandidatesSamples": [],
        "duplicateQuarantinedCandidates": [],
    },
}
if os.environ.get("MISMATCH_OVERRIDE_SAMPLES"):
    quality_report["duplicateRevisionResolution"]["crossInputOverrideCount"] = 1
    quality_report["duplicateRevisionResolution"]["crossInputOverrideSamples"] = [
        {"record": "quality"}
    ]
    quality_report["duplicateRevisionResolution"]["crossInputOverrides"] = [
        {"record": "quality"}
    ]
quality_path.write_text(json.dumps(quality_report) + "\n", encoding="utf-8")
'''


def _identity(pack_id: str) -> dict[str, str]:
    return {
        "sourceAuthority": f"icosion-legacy-{pack_id}",
        "taxonomyAuthority": f"icosion-curriculum-{pack_id}",
        "collectionAuthority": f"icosion-legacy-{pack_id}",
    }


class UniversityPackBuilderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.data_root = self.root / "data"
        self.assets_database = self.root / "icosionapp" /"assets" / "database"
        self.compiler = self.root / "stub_compiler.py"
        self.registry = self.data_root / "packs.json"
        self.log = self.root / "compiler_invocations.jsonl"
        self.data_root.mkdir(parents=True)
        self.assets_database.mkdir(parents=True)
        self.compiler.write_text(
            textwrap.dedent(_STUB_COMPILER),
            encoding="utf-8",
            newline="\n",
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def _write_registry(self, default_pack_id: str, packs: list[dict]) -> None:
        self.registry.write_text(
            json.dumps(
                {
                    "formatVersion": 1,
                    "defaultPackId": default_pack_id,
                    "packs": packs,
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    def _pack(
        self,
        pack_id: str,
        source_directory: str,
        *,
        label: str | None = None,
        duplicate_revision_policy: str | None = None,
    ) -> dict:
        result = {
            "id": pack_id,
            "label": label or pack_id.title(),
            "sourceDirectory": source_directory,
            "taxonomy": "auto",
            "identity": _identity(pack_id),
            "allowMissingExamOccurrences": True,
        }
        if duplicate_revision_policy is not None:
            result["duplicateRevisionPolicy"] = duplicate_revision_policy
        return result

    def _source(self, directory: str, name: str, content: str) -> Path:
        path = self.data_root / directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def _config(
        self,
        *,
        remove_legacy_seed: bool = False,
        include_full_pack: bool = False,
        selected_pack_ids: tuple[str, ...] | None = None,
    ) -> BuildConfig:
        return BuildConfig(
            registry_path=self.registry,
            data_root=self.data_root,
            compiler_path=self.compiler,
            assets_database_directory=self.assets_database,
            python_executable=sys.executable,
            remove_legacy_seed=remove_legacy_seed,
            include_full_pack=include_full_pack,
            selected_pack_ids=selected_pack_ids,
        )

    def _environment(self, **updates: str) -> dict[str, str]:
        return {
            **os.environ,
            "SOURCE_DATE_EPOCH": "0",
            "STUB_COMPILER_LOG": str(self.log),
            **updates,
        }

    def test_natural_sort_empty_skip_alias_and_stale_cleanup(self) -> None:
        self._write_registry(
            "constantine",
            [
                self._pack("constantine", "constatatine", label="Constantine"),
                self._pack("annaba", "annaba", label="Annaba"),
            ],
        )
        self._source(
            "constatatine",
            "constantine_quizzes10.json",
            json.dumps([{"id": "q10"}]),
        )
        self._source(
            "constatatine",
            "constantine_quizzes2.json",
            json.dumps([{"id": "q2"}]),
        )
        self._source("constatatine", "constantine_quizzes0.json", "  \n\t")
        self._source("constatatine", "constantine_quizzes3.json", "[]")
        self._source("constatatine", "ignored.json", "{malformed")
        self._source("annaba", "annaba_quizzes1.json", "\n\t")
        old_packs = self.assets_database / "packs"
        old_packs.mkdir()
        (old_packs / "stale_questions.db").write_text("stale", encoding="utf-8")
        warnings: list[str] = []

        result = build_university_packs(
            self._config(),
            environment=self._environment(),
            warn=warnings.append,
        )

        self.assertEqual([pack.pack_id for pack in result.built_packs], ["constantine"])
        self.assertEqual(result.skipped_pack_ids, ("annaba",))
        self.assertFalse((result.destination / "stale_questions.db").exists())
        invocations = [
            json.loads(line)
            for line in self.log.read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(invocations), 1)
        self.assertEqual(invocations[0]["packId"], "constantine")
        self.assertEqual(
            invocations[0]["inputs"],
            ["constantine_quizzes2.json", "constantine_quizzes10.json"],
        )
        self.assertEqual(
            invocations[0]["explanationProfile"],
            "full-explanation",
        )
        self.assertEqual(invocations[0]["duplicateRevisionPolicy"], "fail")
        catalog = json.loads(
            (result.destination / "catalog.json").read_text(encoding="utf-8")
        )
        self.assertEqual(catalog["formatVersion"], 1)
        self.assertEqual(catalog["defaultPackId"], "constantine")
        self.assertEqual(catalog["generatedAt"], "1970-01-01T00:00:00Z")
        self.assertEqual(len(catalog["packs"]), 1)
        entry = catalog["packs"][0]
        self.assertEqual(
            list(entry),
            [
                "id",
                "label",
                "questionCount",
                "databaseAsset",
                "manifestAsset",
                "sha256Asset",
                "sha256",
                "bytes",
            ],
        )
        self.assertEqual(entry["id"], "constantine")
        self.assertEqual(entry["label"], "Constantine")
        self.assertEqual(entry["questionCount"], 2)
        self.assertEqual(
            entry["databaseAsset"],
            "assets/database/packs/constantine_questions.db",
        )
        self.assertNotIn("hashAsset", entry)
        self.assertTrue(any("empty source JSON" in warning for warning in warnings))
        self.assertTrue(any("structurally empty" in warning for warning in warnings))
        self.assertTrue(any("zero source rows" in warning for warning in warnings))

    def test_registry_threads_explicit_duplicate_revision_policy(self) -> None:
        self._write_registry(
            "algiers",
            [
                self._pack(
                    "algiers",
                    "algiers",
                    duplicate_revision_policy="later-input-wins",
                )
            ],
        )
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')

        build_university_packs(
            self._config(),
            environment=self._environment(),
        )

        invocation = json.loads(self.log.read_text(encoding="utf-8").splitlines()[0])
        self.assertEqual(
            "later-input-wins",
            invocation["duplicateRevisionPolicy"],
        )

    def test_registry_rejects_unknown_duplicate_revision_policy(self) -> None:
        self._write_registry(
            "algiers",
            [
                self._pack(
                    "algiers",
                    "algiers",
                    duplicate_revision_policy="newest-timestamp-wins",
                )
            ],
        )
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')

        with self.assertRaisesRegex(
            PackBuildError,
            "duplicateRevisionPolicy must be one of",
        ):
            build_university_packs(
                self._config(),
                environment=self._environment(),
            )

    def test_builder_rejects_manifest_samples_that_do_not_match_quality(self) -> None:
        self._write_registry(
            "algiers",
            [self._pack("algiers", "algiers")],
        )
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')

        with self.assertRaisesRegex(
            PackBuildError,
            "Duplicate revision policy/report mismatch",
        ):
            build_university_packs(
                self._config(),
                environment=self._environment(MISMATCH_OVERRIDE_SAMPLES="1"),
            )

    def test_failed_nonempty_pack_preserves_previous_publication(self) -> None:
        self._write_registry(
            "algiers",
            [self._pack("algiers", "algiers"), self._pack("oran", "oran")],
        )
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')
        self._source("oran", "oran_quizzes1.json", '[{"id":"o"}]')
        old_packs = self.assets_database / "packs"
        old_packs.mkdir()
        old_catalog = b'{"old":true}\n'
        (old_packs / "catalog.json").write_bytes(old_catalog)
        (old_packs / "old_questions.db").write_bytes(b"old-pack")

        with self.assertRaisesRegex(PackBuildError, "Compiler failed.*oran"):
            build_university_packs(
                self._config(),
                environment=self._environment(FAIL_PACK_ID="oran"),
            )

        self.assertEqual((old_packs / "catalog.json").read_bytes(), old_catalog)
        self.assertEqual((old_packs / "old_questions.db").read_bytes(), b"old-pack")
        self.assertFalse((self.assets_database / ".packs.staging").exists())
        self.assertFalse((self.assets_database / ".packs.previous").exists())

    def test_malformed_nonempty_source_fails_before_publication(self) -> None:
        self._write_registry("algiers", [self._pack("algiers", "algiers")])
        self._source("algiers", "algiers_quizzes1.json", "[{broken")
        old_packs = self.assets_database / "packs"
        old_packs.mkdir()
        (old_packs / "catalog.json").write_text("old", encoding="utf-8")

        with self.assertRaisesRegex(PackBuildError, "Malformed nonempty source JSON"):
            build_university_packs(
                self._config(),
                environment=self._environment(),
            )

        self.assertEqual(
            (old_packs / "catalog.json").read_text(encoding="utf-8"),
            "old",
        )
        self.assertFalse(self.log.exists())

    def test_unregistered_quiz_source_folder_fails_before_publication(self) -> None:
        self._write_registry("algiers", [self._pack("algiers", "algiers")])
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')
        self._source("university_x", "university_x_quizzes1.json", '[{"id":"x"}]')
        old_packs = self.assets_database / "packs"
        old_packs.mkdir()
        (old_packs / "catalog.json").write_text("old", encoding="utf-8")

        with self.assertRaisesRegex(
            PackBuildError,
            r"Unregistered immediate data folder.*university_x.*quizzes1\.json",
        ):
            build_university_packs(
                self._config(),
                environment=self._environment(),
            )

        self.assertEqual(
            (old_packs / "catalog.json").read_text(encoding="utf-8"),
            "old",
        )
        self.assertFalse(self.log.exists())

    def test_unregistered_non_source_directory_is_ignored(self) -> None:
        self._write_registry("algiers", [self._pack("algiers", "algiers")])
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')
        self._source("editorial_notes", "notes.json", "{malformed but irrelevant")

        result = build_university_packs(
            self._config(),
            environment=self._environment(),
        )

        self.assertEqual([pack.pack_id for pack in result.built_packs], ["algiers"])
        self.assertTrue((result.destination / "catalog.json").is_file())

    def test_preserves_explicit_algiers_registry_and_removes_only_legacy_seed(self) -> None:
        registry_bytes = b'{\n  "sourceAuthority": "exact-algiers"\n}\n'
        identity_path = self.data_root / "algiers" / "identity.json"
        identity_path.parent.mkdir(parents=True)
        identity_path.write_bytes(registry_bytes)
        taxonomy_path = self.data_root / "algiers" / "taxonomy.json"
        taxonomy_path.write_text(
            '{"version":2,"modules":[{"sourceKey":"Alg1","name":"One","studyLevel":1,"orderIndex":0}]}\n',
            encoding="utf-8",
        )
        self._write_registry(
            "algiers",
            [
                {
                    "id": "algiers",
                    "label": "Algiers",
                    "sourceDirectory": "algiers",
                    "taxonomy": "algiers/taxonomy.json",
                    "identityRegistry": "algiers/identity.json",
                    "allowMissingExamOccurrences": False,
                }
            ],
        )
        self._source("algiers", "algiers_quizzes1.json", '[{"id":"a"}]')
        for name in (
            "questions.db",
            "questions.db.sha256",
            "questions.db.manifest.json",
        ):
            (self.assets_database / name).write_text("legacy", encoding="utf-8")
        unrelated = self.assets_database / "keep.txt"
        unrelated.write_text("keep", encoding="utf-8")

        result = build_university_packs(
            self._config(remove_legacy_seed=True),
            environment=self._environment(),
        )

        published_identity = (
            result.destination
            / "metadata"
            / "algiers_content_identity_registry.json"
        )
        self.assertEqual(published_identity.read_bytes(), registry_bytes)
        self.assertFalse((self.assets_database / "questions.db").exists())
        self.assertFalse((self.assets_database / "questions.db.sha256").exists())
        self.assertFalse(
            (self.assets_database / "questions.db.manifest.json").exists()
        )
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep")

    def test_real_compiler_smoke_matches_catalog_and_manifest_contract(self) -> None:
        self._write_registry("algiers", [self._pack("algiers", "algiers")])
        question = {
            "id": "question-1",
            "text": "Choose the correct answer.",
            "type": "QCS",
            "categoryId": "cat-medicine",
            "categoryName": "Medicine",
            "subcategoryId": "topic-general",
            "subcategoryName": "General",
            "Tag": ["Externat Alger", "EMD1 2024"],
            "suggestionsLocal": [
                {"id": "A", "text": "Correct", "isCorrect": True},
                {"id": "B", "text": "Incorrect", "isCorrect": False},
            ],
        }
        self._source(
            "algiers",
            "algiers_quizzes1.json",
            json.dumps([question]),
        )
        real_compiler = Path(__file__).resolve().parent / "import_questions_db_to_flutter.py"
        config = BuildConfig(
            registry_path=self.registry,
            data_root=self.data_root,
            compiler_path=real_compiler,
            assets_database_directory=self.assets_database,
            python_executable=sys.executable,
        )

        result = build_university_packs(
            config,
            environment={**os.environ, "SOURCE_DATE_EPOCH": "0"},
        )

        catalog = json.loads(
            (result.destination / "catalog.json").read_text(encoding="utf-8")
        )
        self.assertEqual(catalog["packs"][0]["questionCount"], 1)
        manifest = json.loads(
            (
                result.destination
                / "algiers_questions.db.manifest.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(manifest["pack"], {"id": "algiers", "label": "Algiers"})
        self.assertEqual(
            manifest["database"]["path"],
            "assets/database/packs/algiers_questions.db",
        )
        self.assertEqual(
            manifest["reports"],
            {
                "buildSummary": "assets/database/packs/reports/algiers_build_summary.md",
                "dataQuality": "assets/database/packs/reports/algiers_data_quality_report.json",
            },
        )

    def test_cli_accepts_pack_only_and_explanation_shortcuts(self) -> None:
        parser = _argument_parser(Path(__file__).resolve().parent)

        args = _parse_args(
            parser,
            ["--packs-constantine-only", "--without-options-explanation"],
        )
        self.assertEqual(args.selected_pack_ids, ("constantine",))
        self.assertEqual(args.explanation_profile, "without-option-explanation")

        args = _parse_args(
            parser,
            ["--pack-constatine-only", "--without-all-explaiantions"],
        )
        self.assertEqual(args.selected_pack_ids, ("constantine",))
        self.assertEqual(args.explanation_profile, "without-all-explanation")

        args = _parse_args(parser, ["--packs", "oran,full", "-without-question-explanation"])
        self.assertEqual(args.selected_pack_ids, ("oran", "full"))
        self.assertEqual(args.explanation_profile, "without-question-explanation")

    def test_real_compiler_full_pack_merges_universities_and_tags_institute(self) -> None:
        self._write_registry(
            "algiers",
            [
                self._pack("algiers", "algiers", label="Algiers"),
                self._pack("oran", "oran", label="Oran"),
            ],
        )
        question = {
            "id": "shared-question",
            "text": "Choose the correct answer.",
            "type": "QCS",
            "categoryId": "cat-medicine",
            "categoryName": "Medicine",
            "subcategoryId": "topic-general",
            "subcategoryName": "General",
            "suggestionsLocal": [
                {"id": "A", "text": "Correct", "isCorrect": True},
                {"id": "B", "text": "Incorrect", "isCorrect": False},
            ],
        }
        self._source("algiers", "algiers_quizzes1.json", json.dumps([question]))
        self._source("oran", "oran_quizzes1.json", json.dumps([question]))
        real_compiler = Path(__file__).resolve().parent / "import_questions_db_to_flutter.py"
        config = BuildConfig(
            registry_path=self.registry,
            data_root=self.data_root,
            compiler_path=real_compiler,
            assets_database_directory=self.assets_database,
            python_executable=sys.executable,
            selected_pack_ids=("full",),
            explanation_profile="without-all-explanation",
        )

        result = build_university_packs(
            config,
            environment={**os.environ, "SOURCE_DATE_EPOCH": "0"},
        )

        self.assertEqual([pack.pack_id for pack in result.built_packs], ["full"])
        self.assertEqual(result.default_pack_id, "full")
        self.assertTrue((result.destination / "full_questions.db").is_file())
        self.assertFalse((result.destination / "algiers_questions.db").exists())
        catalog = json.loads(
            (result.destination / "catalog.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            catalog["packs"][0]["databaseAsset"],
            "assets/database/packs/full_questions.db",
        )
        manifest = json.loads(
            (result.destination / "full_questions.db.manifest.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(manifest["pack"], {"id": "full", "label": "Full Pack"})
        self.assertEqual(manifest["quality"]["importedQuestions"], 2)

        conn = sqlite3.connect(result.destination / "full_questions.db")
        try:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0],
                2,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(DISTINCT source_key) FROM questions").fetchone()[0],
                2,
            )
            institute_tags = conn.execute(
                """
                SELECT slug, COUNT(question_tags.question_id)
                FROM tags
                JOIN question_tags ON question_tags.tag_id = tags.id
                WHERE tags.type = 'institution'
                GROUP BY slug
                ORDER BY slug
                """
            ).fetchall()
            self.assertEqual(
                institute_tags,
                [("university-pack-algiers", 1), ("university-pack-oran", 1)],
            )
            self.assertEqual(
                conn.execute("PRAGMA quick_check").fetchone()[0],
                "ok",
            )
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
