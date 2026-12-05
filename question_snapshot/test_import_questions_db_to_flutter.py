<<<<<<< HEAD
=======
import sqlite3
>>>>>>> origin/main
import hashlib
import json
import os
import re
<<<<<<< HEAD
import sqlite3
=======
>>>>>>> origin/main
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

<<<<<<< HEAD
from content_identity import (
    ContentIdentityRegistry,
    category_uuid,
    clinical_case_uuid,
    question_uuid,
    subcategory_uuid,
)
from import_questions_db_to_flutter import (
    APP_SCHEMA_VERSION,
    COMPILER_VERSION,
=======
from import_questions_db_to_flutter import (
    APP_SCHEMA_VERSION,
    COMPILER_VERSION,
    CurriculumTaxonomy,
    CurriculumModule,
>>>>>>> origin/main
    EXAM_OCCURRENCE_PARSER_VERSION,
    EXPLANATION_PROFILE_FULL,
    EXPLANATION_PROFILE_WITHOUT_ALL,
    EXPLANATION_PROFILE_WITHOUT_OPTION,
    EXPLANATION_PROFILE_WITHOUT_QUESTION,
<<<<<<< HEAD
    MANIFEST_VERSION,
    SCHEMA_FINGERPRINT_ALGORITHM,
    CurriculumModule,
    CurriculumTaxonomy,
    ExamOccurrence,
=======
    ExamOccurrence,
    MANIFEST_VERSION,
    SCHEMA_FINGERPRINT_ALGORITHM,
>>>>>>> origin/main
    _aggregate_input_hash,
    _analyze_source_quality,
    _audit_database,
    _auto_curriculum_taxonomy,
    _build_quarantine_plan,
    _configure_sqlite,
    _create_schema,
    _deterministic_content_timestamp,
    _exam_source_for_occurrence,
<<<<<<< HEAD
    _import_rows,
    _infer_exam_source,
    _load_curriculum_taxonomy,
    _load_input_files,
=======
    _infer_exam_source,
    _import_rows,
    _load_input_files,
    _load_curriculum_taxonomy,
>>>>>>> origin/main
    _normalize_tag,
    _occurrence_fingerprint,
    _parse_exam_occurrence,
    _resolve_curriculum_placement,
    _schema_fingerprint,
<<<<<<< HEAD
    _seed_exam_dimensions,
    _seed_exam_sources,
    _sha256_file,
    _source_code_from_text,
=======
    _sha256_file,
    _source_code_from_text,
    _seed_exam_dimensions,
    _seed_exam_sources,
>>>>>>> origin/main
    _stabilize_subcategory_order,
    validate_rows,
)
from question_helpers import (
    clean_to_markdown,
    clean_to_pure_text,
    contains_html_markup,
    normalize_response_type,
)
<<<<<<< HEAD
=======
from content_identity import (
    ContentIdentityRegistry,
    category_uuid,
    clinical_case_uuid,
    question_uuid,
    subcategory_uuid,
)

>>>>>>> origin/main

_IDENTITY_REGISTRY = ContentIdentityRegistry()


def _expected_question_key(external_id: str) -> str:
    return question_uuid(_IDENTITY_REGISTRY.source_authority, external_id)


def _expected_category_key(external_id: str) -> str:
    return category_uuid(_IDENTITY_REGISTRY.taxonomy_authority, external_id)


def _expected_subcategory_key(
    category_source_key: str,
    external_id: str,
) -> str:
    return subcategory_uuid(category_source_key, external_id)


def _expected_case_key(external_id: str) -> str:
    return clinical_case_uuid(_IDENTITY_REGISTRY.source_authority, external_id)


def _test_revision(*components: object) -> str:
    payload = json.dumps(components, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _test_taxonomy() -> CurriculumTaxonomy:
    module = CurriculumModule(
        source_key="cat-medicine",
        name="Medicine",
        study_level=1,
        order_index=0,
        aliases=("Medical sciences",),
    )
    return CurriculumTaxonomy(
        {module.source_key: module},
        {"medicine": module, "medical sciences": module},
    )


def _question_row(
    source_key: str,
    *,
    response_type: str = "QCS",
    case_key: str | None = None,
    case_vignette: str | None = None,
) -> dict[str, object]:
    row: dict[str, object] = {
        "id": source_key,
        "text": "Choose the correct answer.",
        "type": response_type,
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
    if case_key is not None:
        row["masterId"] = case_key
    if case_vignette is not None:
        row["casContent"] = case_vignette
    return row


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _dart_int_const(path: Path, name: str) -> int:
    source = path.read_text(encoding="utf-8")
    match = re.search(
        rf"\b(?:static\s+)?const\s+{re.escape(name)}\s*=\s*(\d+)\s*;",
        source,
    )
    if match is None:
        raise AssertionError(f"Could not find Dart const {name} in {path}")
    return int(match.group(1))


def _dart_string_const(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    match = re.search(
        rf"\b(?:static\s+)?const\s+{re.escape(name)}\s*=\s*'([^']*)'\s*;",
        source,
    )
    if match is None:
        raise AssertionError(f"Could not find Dart const {name} in {path}")
    return match.group(1)


class TextCleaningTest(unittest.TestCase):
    def test_preserves_blocks_lists_and_table_cell_boundaries(self) -> None:
        source = (
            "<p><strong>Prompt</strong></p>"
            "<ul><li>First</li><li>Second</li></ul>"
            "<table><tr><th>Name</th><th>Value</th></tr>"
            "<tr><td>Na</td><td>140</td></tr></table>"
        )

        markdown = clean_to_markdown(source)
        pure_text = clean_to_pure_text(source)

        self.assertIn("**Prompt**", markdown)
        self.assertIn("- First", markdown)
        self.assertIn("Name | Value", markdown)
        self.assertIn("Na | 140", markdown)
        self.assertNotIn("<", markdown)
        self.assertIn("Prompt", pure_text)
        self.assertNotIn("**", pure_text)

    def test_ignores_script_and_preserves_medical_comparisons(self) -> None:
        source = "<p>Age &lt; 2 ans</p><script>bad()</script><p>PAL > 125</p>"

        cleaned = clean_to_pure_text(source)

        self.assertEqual("Age < 2 ans\n\nPAL > 125", cleaned)

    def test_plain_text_fast_path_keeps_comparisons_and_normalizes_spacing(self) -> None:
        source = "  Créatinine   <  15 mg/L\n\n\nRéponse  "

        cleaned = clean_to_pure_text(source)

        self.assertEqual("Créatinine < 15 mg/L\n\nRéponse", cleaned)
        self.assertFalse(contains_html_markup(source))

    def test_escaped_markup_is_detected_and_cleaned(self) -> None:
        source = "&lt;p&gt;Prompt&lt;/p&gt;"

        self.assertTrue(contains_html_markup(source))
        self.assertEqual("Prompt", clean_to_pure_text(source))


class ResponseTypeNormalizationTest(unittest.TestCase):
    def test_maps_only_the_four_canonical_response_types(self) -> None:
        self.assertEqual("mcq", normalize_response_type("QCM"))
        self.assertEqual("mcq", normalize_response_type("multiple"))
        self.assertEqual("scq", normalize_response_type("QCS"))
        self.assertEqual("scq", normalize_response_type("single"))
        self.assertEqual("saq", normalize_response_type("QROC"))
        self.assertEqual("saq", normalize_response_type("SAQ"))
        self.assertEqual("saq", normalize_response_type("short"))
        self.assertEqual("combination", normalize_response_type("Combinaison"))

    def test_rejects_missing_unknown_and_clinical_case_types(self) -> None:
        self.assertIsNone(normalize_response_type(None))
        self.assertIsNone(normalize_response_type("essay"))
        self.assertIsNone(normalize_response_type("clinical_case"))


class SourceQualityTest(unittest.TestCase):
    def test_classifies_observations_transformations_and_quarantines(self) -> None:
        rows = [
            {
                "id": "saq-with-answer",
                "text": "<p>Explain the diagnosis.</p>",
                "type": "QROC",
                "Correct": "Iron deficiency",
                "categoryId": "cat-medicine",
                "categoryName": "Medicine",
                "subcategoryId": "general",
                "subcategoryName": "General",
                "Tag": ["Externat Alger"],
            },
            {
                "id": "saq-with-answer",
                "text": "<p>Explain the diagnosis.</p>",
                "type": "QROC",
            },
            {
                "id": "unsafe-qcm",
                "text": "Choose the correct answer.",
                "type": "QCM",
                "categoryId": "cat-medicine",
                "categoryName": "Medicine",
                "subcategoryId": "general",
                "subcategoryName": "General",
                "Tag": ["Externat Alger"],
                "suggestionsLocal": [
                    {"id": "A", "text": "First"},
                    {"id": "B", "text": "Second"},
                ],
            },
        ]

        quality = _analyze_source_quality(rows, _test_taxonomy())
        errors, warnings = validate_rows(rows)

        self.assertEqual([], errors)
        self.assertEqual([], warnings)
        self.assertEqual(
            1,
            quality.observations["Duplicate source memberships deduplicated"],
        )
        self.assertEqual(
            1,
            quality.transformations["Question HTML converted to structured text"],
        )
        self.assertEqual(
            1,
            quality.quarantines[
                "MCQ without any correct option"
            ],
        )
        self.assertEqual(
            ["Row 2 (ID: unsafe-qcm)"],
            quality.quarantine_records[
                "MCQ without any correct option"
            ],
        )


class BuildAuditTest(unittest.TestCase):
    def setUp(self) -> None:
        self.conn = sqlite3.connect(":memory:")
        _configure_sqlite(self.conn)
        _create_schema(self.conn)
        _seed_exam_sources(self.conn)
        _seed_exam_dimensions(self.conn)
        self.category_id, self.subcategory_id = self._insert_category(
            "Medicine",
            "General",
        )

    def tearDown(self) -> None:
        self.conn.close()

    def test_clean_question_database_passes_audit(self) -> None:
        question_id = self._insert_question("qcm-1", "Choose the correct answer.", "mcq")
        self._insert_option(question_id, "A", "Correct", is_correct=True)
        self._insert_option(question_id, "B", "Incorrect")
        self._index_question(question_id, "Choose the correct answer.")

        audit = _audit_database(self.conn)

        self.assertEqual([], audit.errors)
        self.assertEqual([], audit.warnings)

    def test_critical_content_defects_fail_audit(self) -> None:
        question_id = self._insert_question("qcm-blank", "", "mcq")
        self._insert_option(question_id, "A", "Not marked correct")
        self._index_question(question_id, "")

        audit = _audit_database(self.conn)

        self.assertIn("Empty question text: 1", audit.errors)
        self.assertIn(
            "MCQ questions without any correct option: 1",
            audit.errors,
        )

    def test_missing_critical_index_fails_audit(self) -> None:
        question_id = self._insert_question("qcm-1", "Choose the correct answer.", "mcq")
        self._insert_option(question_id, "A", "Correct", is_correct=True)
        self._index_question(question_id, "Choose the correct answer.")
        self.conn.execute("DROP INDEX idx_saq_answers_question")

        audit = _audit_database(self.conn)

        self.assertIn("Missing critical index: idx_saq_answers_question", audit.errors)

    def test_saq_without_expected_answer_passes_audit_as_self_graded(self) -> None:
        question_id = self._insert_question("saq-1", "Explain the diagnosis.", "saq")
        self._index_question(question_id, "Explain the diagnosis.")

        audit = _audit_database(self.conn)

        self.assertEqual([], audit.errors)

    def test_saq_accepted_answer_rows_fail_audit(self) -> None:
        question_id = self._insert_question("saq-1", "Explain the diagnosis.", "saq")
        self._index_question(question_id, "Explain the diagnosis.")
        self.conn.execute(
            """
            INSERT INTO saq_answers (
              question_id, expected_answer, grading_mode
            ) VALUES (?, 'Stale accepted answer', 'accepted_answer')
            """,
            (question_id,),
        )

        audit = _audit_database(self.conn)

        self.assertIn("SAQ accepted-answer rows present: 1", audit.errors)

    def test_saq_answer_owned_by_non_saq_question_fails_audit(self) -> None:
        question_id = self._insert_question(
            "scq-with-stale-qroc-answer",
            "Choose one answer.",
            "scq",
        )
        self._insert_option(question_id, "A", "Correct", is_correct=True)
        self._insert_option(question_id, "B", "Incorrect")
        self._index_question(question_id, "Choose one answer.")
        self.conn.execute(
            """
            INSERT INTO saq_answers (
              question_id, expected_answer, grading_mode
            ) VALUES (?, 'Stale answer', 'accepted_answer')
            """,
            (question_id,),
        )

        audit = _audit_database(self.conn)

        self.assertIn(
            "SAQ answers attached to non-SAQ questions: 1",
            audit.errors,
        )

    def test_declared_clinical_case_count_mismatch_fails_audit(self) -> None:
        case_id = self.conn.execute(
            """
            INSERT INTO clinical_cases (
              source_key, revision_hash, title, vignette_text,
              declared_questions_count
            ) VALUES (?, ?, 'Case', 'Vignette', 2)
            """,
            (
                _expected_case_key("case-incomplete"),
                _test_revision("case-incomplete", "Case", "Vignette"),
            ),
        ).lastrowid
        question_id = self._insert_question(
            "case-only-child",
            "Choose one answer.",
            "scq",
        )
        self._insert_option(question_id, "A", "Correct", is_correct=True)
        self._insert_option(question_id, "B", "Incorrect")
        self._index_question(question_id, "Choose one answer.")
        self.conn.execute(
            """
            UPDATE questions
            SET clinical_case_id = ?, case_position = 0
            WHERE id = ?
            """,
            (case_id, question_id),
        )

        audit = _audit_database(self.conn)

        self.assertIn(
            "Clinical case declared question counts differ from actual children: 1",
            audit.errors,
        )

    def test_residual_html_in_compiled_content_fails_audit(self) -> None:
        question_id = self._insert_question(
            "html-question",
            "<p>Unclean prompt</p>",
            "mcq",
        )
        self._insert_option(question_id, "A", "Correct", is_correct=True)
        self._index_question(question_id, "Unclean prompt")

        audit = _audit_database(self.conn)

        self.assertIn(
            "Question text contains residual HTML: 1",
            audit.errors,
        )

    def test_qcs_requires_exactly_one_correct_option(self) -> None:
        question_id = self._insert_question(
            "qcs-multiple-correct",
            "Choose one answer.",
            "scq",
        )
        self._insert_option(question_id, "A", "First", is_correct=True)
        self._insert_option(question_id, "B", "Second", is_correct=True)
        self._index_question(question_id, "Choose one answer.")

        audit = _audit_database(self.conn)

        self.assertIn(
            "SCQ questions without exactly one correct option: 1",
            audit.errors,
        )

    def test_schema_uses_occurrence_owned_sources_and_canonical_columns(self) -> None:
        exam_sources_exists = self.conn.execute(
            """
            SELECT count(*)
            FROM sqlite_master
            WHERE type = 'table'
              AND name = 'exam_sources'
            """
        ).fetchone()[0]
        question_columns = {
            row[1] for row in self.conn.execute("PRAGMA table_info(questions)")
        }

        self.assertEqual(1, exam_sources_exists)
        self.assertIn("response_type", question_columns)
        self.assertIn("latest_exam_year", question_columns)
        self.assertNotIn("type", question_columns)
        self.assertNotIn("year", question_columns)
        self.assertNotIn("kind", question_columns)
        self.assertNotIn("exam_source_code", question_columns)
        removed_tables = {
            row[0]
            for row in self.conn.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name IN (
                  'clinical_case_questions', 'question_categories',
                  'question_subcategories', 'years', 'question_years'
                )
                """
            )
        }
        self.assertEqual(set(), removed_tables)

    def test_exam_source_inference_uses_bundle_and_is_conservative(self) -> None:
        self.assertEqual(
            ("externat_alger", "Externat Alger"),
            _infer_exam_source({"sourceBundleName": "Externat Alger P1 2025"}),
        )
        self.assertEqual(
            ("residanat_alger", "Résidanat Alger"),
            _infer_exam_source({"Tag": ["Residanat Alger"]}),
        )
        self.assertEqual(
            (None, None),
            _infer_exam_source(
                {
                    "Tag": ["Externat Alger"],
                    "sourceBundleName": "Residanat Alger",
                }
            ),
        )

    def test_pack_exam_source_rejects_explicit_foreign_university(self) -> None:
        foreign_row = {"Tag": ["Externat Tlemcen", "EMD1 2024"]}

        self.assertIsNone(
            _source_code_from_text("Externat Tlemcen", "oran"),
        )
        self.assertEqual(
            (None, None),
            _infer_exam_source(foreign_row, pack_id="oran"),
        )
        self.assertIsNone(
            _exam_source_for_occurrence(
                foreign_row,
                _parse_exam_occurrence("EMD1 2024"),
                "oran",
            ),
        )

        self.assertEqual(
            "externat_oran",
            _source_code_from_text("Externat", "oran"),
        )
        self.assertEqual(
            "externat_oran",
            _source_code_from_text("Externat Oran", "oran"),
        )

    def test_import_assigns_exam_source_to_occurrence(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _create_schema(conn)
            summary, _, _, exam_source_counts, _ = _import_rows(
                conn,
                [
                    {
                        "id": "externat-qcm-1",
                        "text": "Choose the correct answer.",
                        "type": "QCM",
                        "categoryId": "cat-medicine",
                        "categoryName": "Medicine",
                        "subcategoryId": "topic-general",
                        "subcategoryName": "General",
                        "Tag": ["Externat Alger", "P1 2024"],
                        "suggestionsLocal": [
                            {"id": "A", "text": "Correct", "isCorrect": True},
                            {"id": "B", "text": "Incorrect", "isCorrect": False},
                        ],
                    }
                ],
                imported_at="2026-07-15T00:00:00Z",
                taxonomy=_test_taxonomy(),
            )

            row = conn.execute(
                """
                SELECT o.source_code
                FROM question_exam_occurrences o
                JOIN questions q ON q.id = o.question_id
                WHERE q.source_key = ?
                """,
                (_expected_question_key("externat-qcm-1"),),
            ).fetchone()

            self.assertEqual(1, summary.questions)
            self.assertEqual(("externat_alger",), row)
            self.assertEqual({"Externat Alger": 1}, exam_source_counts)
        finally:
            conn.close()

    def test_parses_exam_occurrence_variants(self) -> None:
        p3 = _parse_exam_occurrence("p3 2024")
        emd = _parse_exam_occurrence("EMD2 2éme session 2023")
        uei = _parse_exam_occurrence(" UEI-3_ENSM 2020")
        malformed = _parse_exam_occurrence("P1 200")

        self.assertEqual(("p", 3, 2024), (p3.family, p3.exam_number, p3.year))
        self.assertEqual("rattrapage", emd.session_kind)
        self.assertEqual(("uei", 3, "ensm", 2020), (
            uei.family,
            uei.exam_number,
            uei.institution,
            uei.year,
        ))
        self.assertEqual("manual_review", malformed.normalization_status)
        self.assertIsNone(malformed.year)

    def test_generic_rattrapage_is_a_session_without_invented_family(self) -> None:
        occurrence = _parse_exam_occurrence("Rattrapage 2024")

        self.assertIsNotNone(occurrence)
        self.assertIsNone(occurrence.family)
        self.assertEqual("rattrapage", occurrence.session_kind)
        self.assertEqual(2024, occurrence.year)

    def test_parser_v3_covers_canonical_families_sessions_and_aliases(self) -> None:
        fixtures = {
            "S2 2024": ("s", 2, "regular", "parsed"),
            "3 EMD 2023": ("emd", 3, "regular", "parsed"),
            "EUI-4 2022": ("uei", 4, "regular", "parsed"),
            "UET2 2021": ("uet", 2, "regular", "parsed"),
            "P 2020": ("p", None, "regular", "parsed"),
            "P8": ("p", 8, "regular", "partial"),
            "Biologie 2019": ("biologie", None, "regular", "parsed"),
            "Clinique 2018": ("clinique", None, "regular", "parsed"),
            "Dossiers Cliniques 2017": (
                "dossiers_cliniques",
                None,
                "regular",
                "parsed",
            ),
            "Synthèse 2016": (None, None, "synthese", "parsed"),
            "Rattrapage 2015": (None, None, "rattrapage", "parsed"),
        }
        for raw, expected in fixtures.items():
            with self.subTest(raw=raw):
                occurrence = _parse_exam_occurrence(raw)
                self.assertIsNotNone(occurrence)
                self.assertEqual(
                    expected,
                    (
                        occurrence.family,
                        occurrence.exam_number,
                        occurrence.session_kind,
                        occurrence.normalization_status,
                    ),
                )

        ambiguous = _parse_exam_occurrence("2eme session 2024")
        self.assertIsNotNone(ambiguous)
        self.assertEqual("manual_review", ambiguous.normalization_status)

    def test_occurrence_source_is_derived_from_its_own_family(self) -> None:
        row = {"Tag": ["Externat Alger", "Résidanat Alger"]}
        externat = _parse_exam_occurrence("P3 2024")
        residanat = _parse_exam_occurrence("Clinique 2024")

        self.assertEqual(
            "externat_alger",
            _exam_source_for_occurrence(row, externat),
        )
        self.assertEqual(
            "residanat_alger",
            _exam_source_for_occurrence(row, residanat),
        )

    def test_occurrence_fingerprint_is_stable_and_source_sensitive(self) -> None:
        occurrence = _parse_exam_occurrence("P3 2024")
        first = _occurrence_fingerprint(
            question_source_key="q-1",
            source_code="externat_alger",
            occurrence=occurrence,
        )
        second = _occurrence_fingerprint(
            question_source_key="q-1",
            source_code="externat_alger",
            occurrence=occurrence,
        )
        other_source = _occurrence_fingerprint(
            question_source_key="q-1",
            source_code="residanat_alger",
            occurrence=occurrence,
        )

        self.assertEqual(first, second)
        self.assertNotEqual(first, other_source)

    def test_import_seeds_exam_filter_reference_dimensions(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _create_schema(conn)
            _import_rows(
                conn,
                [
                    {
                        "id": "emd2-ensm-2024",
                        "text": "Choose one answer.",
                        "type": "QCS",
                        "categoryId": "cat-medicine",
                        "categoryName": "Medicine",
                        "subcategoryId": "topic-general",
                        "subcategoryName": "General",
                        "Tag": ["EMD2 ENSM 2024"],
                        "suggestionsLocal": [
                            {"id": "A", "text": "Correct", "isCorrect": True},
                            {"id": "B", "text": "Incorrect", "isCorrect": False},
                        ],
                    }
                ],
                imported_at="2026-07-15T00:00:00Z",
                taxonomy=_test_taxonomy(),
            )

            family = conn.execute(
                "SELECT label, numbered FROM exam_families WHERE code = 'emd'"
            ).fetchone()
            institution = conn.execute(
                "SELECT label FROM exam_institutions WHERE code = 'ensm'"
            ).fetchone()
            occurrence = conn.execute(
                """
                SELECT family_code, exam_number, session_kind_code,
                       institution_code, exam_year, parser_version
                FROM question_exam_occurrences
                """
            ).fetchone()

            self.assertEqual(("EMD", 1), family)
            self.assertEqual(
                ("École Nationale de Santé Militaire (ENSM)",),
                institution,
            )
            self.assertEqual(("emd", 2, "regular", "ensm", 2024, 3), occurrence)
        finally:
            conn.close()

    def test_normalizes_exam_tags_as_sessions(self) -> None:
        self.assertEqual("session", _normalize_tag("EMD1 2025")["type"])
        self.assertEqual("session", _normalize_tag("Dossiers Cliniques 2016")["type"])
        self.assertEqual("correction", _normalize_tag("Réponse Fausse")["type"])
        self.assertEqual("question_type", _normalize_tag("QCM")["type"])

    def test_import_preserves_all_occurrence_years_and_latest_year(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _create_schema(conn)
            summary, _, _, source_counts, _ = _import_rows(
                conn,
                [
                    {
                        "id": "multi-year-qcs",
                        "text": "Choose one answer.",
                        "type": "QCS",
                        "year": 2024,
                        "categoryId": "cat-medicine",
                        "categoryName": "Medicine",
                        "subcategoryId": "topic-general",
                        "subcategoryName": "General",
                        "Tag": ["P3 2023", "P4 2024"],
                        "suggestionsLocal": [
                            {"id": "A", "text": "Correct", "isCorrect": True},
                            {"id": "B", "text": "Incorrect", "isCorrect": False},
                        ],
                    }
                ],
                imported_at="2026-07-15T00:00:00Z",
                taxonomy=_test_taxonomy(),
            )

            question_year = conn.execute(
                """
                SELECT latest_exam_year FROM questions
                WHERE source_key = ?
                """,
                (_expected_question_key("multi-year-qcs"),),
            ).fetchone()[0]
            occurrence_years = [
                row[0]
                for row in conn.execute(
                    """
                    SELECT exam_year
                    FROM question_exam_occurrences
                    ORDER BY exam_year
                    """
                )
            ]

            self.assertEqual(2024, question_year)
            self.assertEqual([2023, 2024], occurrence_years)
            self.assertEqual(2, summary.exam_occurrences)
            self.assertEqual({"Externat Alger": 1}, source_counts)
        finally:
            conn.close()

    def test_normalized_occurrence_year_overrides_stale_declared_year(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _create_schema(conn)
            _, _, _, _, notes = _import_rows(
                conn,
                [
                    {
                        "id": "stale-year-qcs",
                        "text": "Choose one answer.",
                        "type": "QCS",
                        "year": 2026,
                        "categoryId": "cat-medicine",
                        "categoryName": "Medicine",
                        "subcategoryId": "topic-general",
                        "subcategoryName": "General",
                        "Tag": ["P4 2025"],
                        "suggestionsLocal": [
                            {"id": "A", "text": "Correct", "isCorrect": True},
                            {"id": "B", "text": "Incorrect", "isCorrect": False},
                        ],
                    }
                ],
                imported_at="2026-07-15T00:00:00Z",
                taxonomy=_test_taxonomy(),
            )

            question_year = conn.execute(
                """
                SELECT latest_exam_year FROM questions
                WHERE source_key = ?
                """,
                (_expected_question_key("stale-year-qcs"),),
            ).fetchone()[0]

            self.assertEqual(2025, question_year)
            self.assertTrue(
                any(
                    note.startswith(
                        "Exam year: declared year replaced by newest normalized occurrence"
                    )
                    for note in notes
                )
            )
        finally:
            conn.close()

    def test_multi_source_question_keeps_each_occurrence_domain(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            row = _question_row("multi-source")
            row["Tag"] = [
                "Externat Alger",
                "Résidanat Alger",
                "P3 2012",
                "Clinique 2014",
            ]
            summary, _, _, source_counts, _ = _import_rows(
                conn,
                [row],
                imported_at=None,
                taxonomy=_test_taxonomy(),
            )

            occurrences = conn.execute(
                """
                SELECT source_code, family_code, exam_year
                FROM question_exam_occurrences
                ORDER BY source_code, family_code
                """
            ).fetchall()

            self.assertEqual(1, summary.questions)
            self.assertEqual(
                [
                    ("externat_alger", "p", 2012),
                    ("residanat_alger", "clinique", 2014),
                ],
                occurrences,
            )
            self.assertEqual(
                {"Externat Alger": 1, "Résidanat Alger": 1},
                source_counts,
            )
            self.assertEqual([], _audit_database(conn).errors)
        finally:
            conn.close()

    def test_untagged_revision_question_is_quarantined_without_guessing(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            row = _question_row("revision-only")
            row["Tag"] = []
            row["year"] = 2024
            row["sourceBundleId"] = "revision-bundle"
            row["sourceBundleName"] = "Medicine revision"
            row["sourceBundleType"] = "revision"
            row["sourceBundleOrdinal"] = 0
            plan = _build_quarantine_plan([row], _test_taxonomy())
            summary, _, _, source_counts, _ = _import_rows(
                conn,
                [row],
                imported_at=None,
                taxonomy=_test_taxonomy(),
                quarantine_plan=plan,
            )

            self.assertEqual(
                "missing canonical exam source occurrence",
                plan[_expected_question_key("revision-only")],
            )
            self.assertEqual(0, summary.questions)
            self.assertEqual(1, summary.quarantined_rows)
            self.assertEqual({}, source_counts)
        finally:
            conn.close()

    def test_source_only_tag_becomes_a_partial_occurrence(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            row = _question_row("source-only")
            row["Tag"] = ["Externat Alger", "Réponse Fausse"]
            row["sourceBundleId"] = "revision-bundle"
            row["sourceBundleName"] = "Medicine revision"
            row["sourceBundleType"] = "revision"
            row["sourceBundleOrdinal"] = 0
            _import_rows(
                conn,
                [row],
                imported_at=None,
                taxonomy=_test_taxonomy(),
            )

            occurrence = conn.execute(
                """
                SELECT source_code, family_code, normalization_status, raw_tag
                FROM question_exam_occurrences
                """
            ).fetchone()

            self.assertEqual(
                ("externat_alger", None, "partial", "Externat Alger"),
                occurrence,
            )
            self.assertEqual([], _audit_database(conn).errors)

            conn.execute("DELETE FROM question_exam_occurrences")
            audit = _audit_database(conn)
            self.assertIn(
                "Questions without a canonical exam-source occurrence: 1",
                audit.errors,
            )
        finally:
            conn.close()

    def _insert_category(self, category: str, subcategory: str) -> tuple[int, int]:
        category_source_key = _expected_category_key("cat-1")
        cursor = self.conn.execute(
            """
            INSERT INTO categories (name, source_key, order_index, study_level)
            VALUES (?, ?, 0, 1)
            """,
            (category, category_source_key),
        )
        category_id = int(cursor.lastrowid)
        cursor = self.conn.execute(
            """
            INSERT INTO subcategories (
              category_id, name, source_key, order_index, study_level
            ) VALUES (?, ?, ?, 0, 1)
            """,
            (
                category_id,
                subcategory,
                _expected_subcategory_key(category_source_key, "subcat-1"),
            ),
        )
        return category_id, int(cursor.lastrowid)

    def _insert_question(self, source_key: str, text: str, question_type: str) -> int:
        question_source_key = _expected_question_key(source_key)
        cursor = self.conn.execute(
            """
            INSERT INTO questions (
              source_key, revision_hash, text, subcategory_id, response_type
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                question_source_key,
                _test_revision(source_key, text, question_type),
                text,
                self.subcategory_id,
                question_type,
            ),
        )
        question_id = int(cursor.lastrowid)
        occurrence = ExamOccurrence(
            raw_tag="EMD1 2024",
            family="emd",
            exam_number=1,
            session_kind="regular",
            institution=None,
            year=None,
            normalization_status="partial",
        )
        self.conn.execute(
            """
            INSERT INTO question_exam_occurrences (
              fingerprint, question_id, source_code, family_code,
              exam_number, session_kind_code, institution_code, exam_year,
              raw_tag, normalization_status, parser_version
            ) VALUES (?, ?, 'externat_alger', 'emd', 1, 'regular', NULL,
                      NULL, ?, 'partial', 3)
            """,
            (
                _occurrence_fingerprint(
                    question_source_key=question_source_key,
                    source_code="externat_alger",
                    occurrence=occurrence,
                ),
                question_id,
                occurrence.raw_tag,
            ),
        )
        self.conn.execute(
            "UPDATE subcategories SET questions_count = COALESCE(questions_count, 0) + 1 WHERE id = ?",
            (self.subcategory_id,),
        )
        self.conn.execute(
            "UPDATE categories SET questions_count = COALESCE(questions_count, 0) + 1 WHERE id = ?",
            (self.category_id,),
        )
        return question_id

    def _insert_option(
        self,
        question_id: int,
        label: str,
        text: str,
        *,
        is_correct: bool = False,
    ) -> None:
        self.conn.execute(
            """
            INSERT INTO question_options (question_id, label, text, is_correct)
            VALUES (?, ?, ?, ?)
            """,
            (question_id, label, text, 1 if is_correct else 0),
        )

    def _index_question(self, question_id: int, text: str) -> None:
        self.conn.execute(
            "INSERT INTO questions_fts (question_id, text) VALUES (?, ?)",
            (question_id, text),
        )


class ExplanationProfileImportTest(unittest.TestCase):
    def test_explanation_profiles_seed_expected_tables(self) -> None:
        expectations = {
            EXPLANATION_PROFILE_FULL: {
                "explanations": 3,
                "question_explanations": 1,
                "option_explanations": 2,
                "explanation_citations": 1,
                "explanation_media": 1,
                "media": 1,
                "media_attachments": 1,
            },
            EXPLANATION_PROFILE_WITHOUT_OPTION: {
                "explanations": 1,
                "question_explanations": 1,
                "option_explanations": 0,
                "explanation_citations": 1,
                "explanation_media": 1,
                "media": 1,
                "media_attachments": 1,
            },
            EXPLANATION_PROFILE_WITHOUT_QUESTION: {
                "explanations": 2,
                "question_explanations": 0,
                "option_explanations": 2,
                "explanation_citations": 0,
                "explanation_media": 0,
                "media": 0,
                "media_attachments": 0,
            },
            EXPLANATION_PROFILE_WITHOUT_ALL: {
                "explanations": 0,
                "question_explanations": 0,
                "option_explanations": 0,
                "explanation_citations": 0,
                "explanation_media": 0,
                "media": 0,
                "media_attachments": 0,
            },
        }

        for profile, expected_counts in expectations.items():
            with self.subTest(profile=profile):
                counts = self._build_counts(profile)
                self.assertEqual(1, counts["questions"])
                self.assertEqual(2, counts["question_options"])
                for table, expected_count in expected_counts.items():
                    self.assertEqual(expected_count, counts[table], table)

    def test_invalid_explanation_profile_is_rejected(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            with self.assertRaises(ValueError):
                _import_rows(
                    conn,
                    [_profiled_question_row()],
                    imported_at=None,
                    taxonomy=_test_taxonomy(),
                    explanation_profile="tiny-explanation",
                )
        finally:
            conn.close()

    def _build_counts(self, explanation_profile: str) -> dict[str, int]:
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            _import_rows(
                conn,
                [_profiled_question_row()],
                imported_at=None,
                taxonomy=_test_taxonomy(),
                explanation_profile=explanation_profile,
            )
            return {
                table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in (
                    "questions",
                    "question_options",
                    "explanations",
                    "question_explanations",
                    "option_explanations",
                    "explanation_citations",
                    "explanation_media",
                    "media",
                    "media_attachments",
                )
            }
        finally:
            conn.close()


def _profiled_question_row() -> dict[str, object]:
    row = _question_row("profiled-explanations")
    row["explanation"] = "Question explanation"
    row["explanationCitations"] = [
        {
            "title": "Reference",
            "snippet": "Evidence citation",
        }
    ]
    row["explanationImage"] = ["question-explanation.png"]
    options = row["suggestionsLocal"]
    assert isinstance(options, list)
    for option in options:
        assert isinstance(option, dict)
        option["explanation"] = f"Option {option['id']} explanation"
    return row


class QuarantineAndCaseContractTest(unittest.TestCase):
    def test_reviewed_temporary_case_alias_joins_the_stable_master(self) -> None:
        stable_id = "624702"
        temporary_id = "temp-master-1785541341566-oqif7kbgi"
        vignette = "A patient is evaluated for a persistent anaemia."
        master = _question_row(
            "624702",
            case_key=stable_id,
            case_vignette=vignette,
        )
        child = _question_row("624695", case_key=temporary_id)
        master["casClinik"] = "1/2"
        child["casClinik"] = "2/2"
        registry = ContentIdentityRegistry(
            temporary_clinical_case_id_aliases=((temporary_id, stable_id),),
        )
        rows = [master, child]

        plan = _build_quarantine_plan(
            rows,
            _test_taxonomy(),
            registry,
        )

        self.assertEqual({}, plan)
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                rows,
                imported_at=None,
                taxonomy=_test_taxonomy(),
                identity_registry=registry,
                quarantine_plan=plan,
            )

            self.assertEqual(2, summary.questions)
            self.assertEqual(1, summary.clinical_cases)
            self.assertEqual(
                [(_expected_case_key(stable_id), 0), (_expected_case_key(stable_id), 1)],
                conn.execute(
                    """
                    SELECT cc.source_key, q.case_position
                    FROM questions q
                    JOIN clinical_cases cc ON cc.id = q.clinical_case_id
                    ORDER BY q.case_position
                    """
                ).fetchall(),
            )
        finally:
            conn.close()

    def test_unreviewed_temporary_case_id_still_fails_closed(self) -> None:
        row = _question_row(
            "temporary-child",
            case_key="temp-master-unreviewed",
        )

        with self.assertRaisesRegex(ValueError, "not registry-approved"):
            _build_quarantine_plan([row], _test_taxonomy())

    def test_content_shaped_case_id_merges_with_exact_vignette_siblings(self) -> None:
        vignette = "A 30-year-old patient presents with recurrent haemoptysis."
        first = _question_row(
            "case-child-1",
            case_key="6800",
            case_vignette=vignette,
        )
        second = _question_row(
            "case-child-2",
            case_key="6800",
            case_vignette=vignette,
        )
        malformed_key = (
            "<p>A 30-year-old patient presents with recurrent haemoptysis.</p>"
            "<p>This vignette was incorrectly stored as the case identifier.</p>"
        )
        third = _question_row(
            "case-child-3",
            case_key=malformed_key,
            case_vignette=vignette,
        )
        first["casClinik"] = "1/3"
        second["casClinik"] = "2/3"
        third["casClinik"] = "3/3"
        rows = [first, second, third]

        plan = _build_quarantine_plan(rows, _test_taxonomy())

        self.assertEqual({}, plan)
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                rows,
                imported_at=None,
                taxonomy=_test_taxonomy(),
                quarantine_plan=plan,
            )

            self.assertEqual(3, summary.questions)
            self.assertEqual(1, summary.clinical_cases)
            self.assertEqual(
                (_expected_case_key("6800"), 3),
                conn.execute(
                    """
                    SELECT source_key, declared_questions_count
                    FROM clinical_cases
                    """
                ).fetchone(),
            )
            self.assertEqual(
                [(0, "1/3"), (1, "2/3"), (2, "3/3")],
                conn.execute(
                    """
                    SELECT case_position, source_order_label
                    FROM questions
                    ORDER BY case_position
                    """
                ).fetchall(),
            )
            self.assertEqual([], _audit_database(conn).errors)
        finally:
            conn.close()

    def test_repeated_vignette_does_not_merge_distinct_durable_case_ids(self) -> None:
        vignette = "A deliberately repeated teaching vignette."
        first = _question_row(
            "durable-a-child",
            case_key="durable-case-a",
            case_vignette=vignette,
        )
        second = _question_row(
            "durable-b-child",
            case_key="durable-case-b",
            case_vignette=vignette,
        )
        first["casClinik"] = "1/1"
        second["casClinik"] = "1/1"

        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                [first, second],
                imported_at=None,
                taxonomy=_test_taxonomy(),
            )

            self.assertEqual(2, summary.questions)
            self.assertEqual(2, summary.clinical_cases)
            self.assertEqual(
                sorted(
                    [
                        (_expected_case_key("durable-case-a"),),
                        (_expected_case_key("durable-case-b"),),
                    ]
                ),
                conn.execute(
                    "SELECT source_key FROM clinical_cases ORDER BY source_key"
                ).fetchall(),
            )
        finally:
            conn.close()

    def test_incomplete_declared_case_quarantines_every_raw_child(self) -> None:
        first = _question_row(
            "incomplete-child-1",
            case_key="case-incomplete",
            case_vignette="A coherent but incomplete clinical vignette.",
        )
        third = _question_row(
            "incomplete-child-3",
            case_key="case-incomplete",
            case_vignette="A coherent but incomplete clinical vignette.",
        )
        first["casClinik"] = "1/5"
        third["casClinik"] = "3/5"
        rows = [first, third]

        plan = _build_quarantine_plan(rows, _test_taxonomy())

        expected_reason = (
            "clinical case declared question count mismatch "
            "(declared 5, found 2)"
        )
        self.assertEqual(
            expected_reason,
            plan[_expected_question_key("incomplete-child-1")],
        )
        self.assertEqual(
            expected_reason,
            plan[_expected_question_key("incomplete-child-3")],
        )

        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                rows,
                imported_at=None,
                taxonomy=_test_taxonomy(),
                quarantine_plan=plan,
            )
            self.assertEqual(2, summary.quarantined_rows)
            self.assertEqual(0, summary.questions)
            self.assertEqual(0, summary.clinical_cases)
        finally:
            conn.close()

    def test_non_saq_qroc_metadata_is_ignored_without_losing_valid_scq(self) -> None:
        row = _question_row("scq-with-stale-qroc")
        row["qrocModelAnswer"] = (
            "A stale model answer copied from a different question."
        )

        quality = _analyze_source_quality([row], _test_taxonomy())
        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                [row],
                imported_at=None,
                taxonomy=_test_taxonomy(),
            )

            self.assertEqual(1, summary.questions)
            self.assertEqual(0, summary.saq_answers)
            self.assertEqual(
                0,
                conn.execute("SELECT count(*) FROM saq_answers").fetchone()[0],
            )
            self.assertEqual(
                1,
                quality.transformations[
                    "Non-SAQ accepted-answer metadata ignored"
                ],
            )
            self.assertEqual([], _audit_database(conn).errors)
        finally:
            conn.close()

    def test_answerless_saq_does_not_cascade_to_case_siblings(self) -> None:
        valid_child = _question_row(
            "case-scq",
            case_key="case-1",
            case_vignette="A coherent clinical vignette.",
        )
        invalid_saq = _question_row(
            "case-saq",
            response_type="QROC",
            case_key="case-1",
        )
        invalid_saq["suggestionsLocal"] = []

        plan = _build_quarantine_plan(
            [valid_child, invalid_saq],
            _test_taxonomy(),
        )

        self.assertNotIn("case-saq", plan)
        self.assertNotIn("case-scq", plan)

        conn = sqlite3.connect(":memory:")
        try:
            _configure_sqlite(conn)
            _create_schema(conn)
            summary, *_ = _import_rows(
                conn,
                [valid_child, invalid_saq],
                imported_at=None,
                taxonomy=_test_taxonomy(),
            )
            self.assertEqual(0, summary.quarantined_rows)
            self.assertEqual(2, summary.questions)
            self.assertEqual(1, summary.clinical_cases)
            self.assertEqual(0, summary.saq_answers)
            self.assertEqual(
                2,
                conn.execute("SELECT count(*) FROM questions_fts").fetchone()[0],
            )
            self.assertEqual([], _audit_database(conn).errors)
        finally:
            conn.close()

    def test_duplicate_option_labels_and_invalid_combination_are_quarantined(self) -> None:
        duplicate = _question_row("duplicate-labels")
        duplicate["suggestionsLocal"] = [
            {"id": "A", "text": "First", "isCorrect": True},
            {"id": "A", "text": "Second", "isCorrect": False},
        ]
        combination = _question_row(
            "invalid-combination",
            response_type="Combinaison",
        )
        combination["Hint"] = ["AB"]
        combination["suggestionsLocal"] = [
            {"id": "A", "text": "First", "isCorrect": True},
            {"id": "B", "text": "Second", "isCorrect": True},
        ]

        plan = _build_quarantine_plan(
            [duplicate, combination],
            _test_taxonomy(),
        )

        self.assertEqual(
            "duplicate option labels",
            plan[_expected_question_key("duplicate-labels")],
        )
        self.assertEqual(
            "combination question with fewer than two choices",
            plan[_expected_question_key("invalid-combination")],
        )

    def test_missing_source_occurrence_cascades_across_clinical_case(self) -> None:
        missing_source = _question_row(
            "case-missing-source",
            case_key="case-source",
            case_vignette="A coherent clinical vignette.",
        )
        missing_source["Tag"] = []
        sourced_sibling = _question_row(
            "case-sourced-sibling",
            case_key="case-source",
        )

        plan = _build_quarantine_plan(
            [missing_source, sourced_sibling],
            _test_taxonomy(),
        )

        self.assertEqual(
            "missing canonical exam source occurrence",
            plan[_expected_question_key("case-missing-source")],
        )
        self.assertIn(
            "clinical case cascade",
            plan[_expected_question_key("case-sourced-sibling")],
        )

    def test_explicit_foreign_university_is_quarantined_but_generic_is_kept(self) -> None:
        foreign_tag = _question_row("foreign-tag")
        foreign_tag["Tag"] = ["Externat Tlemcen", "EMD1 2024"]
        foreign_field = _question_row("foreign-field")
        foreign_field["Tag"] = ["EMD1 2024"]
        foreign_field["examSource"] = "Externat Sidi Bel Abbès"
        generic = _question_row("generic-source")
        generic["Tag"] = ["Externat", "EMD1 2024"]
        matching = _question_row("matching-source")
        matching["Tag"] = ["Résidanat Oran", "Biologie 2024"]
        rows = [foreign_tag, foreign_field, generic, matching]

        plan = _build_quarantine_plan(
            rows,
            _test_taxonomy(),
            pack_id="oran",
            allow_missing_exam_occurrences=True,
        )

        tlemcen_reason = plan[_expected_question_key("foreign-tag")]
        self.assertIn("explicit university provenance mismatch", tlemcen_reason)
        self.assertIn("pack oran", tlemcen_reason)
        self.assertIn("tlemcen", tlemcen_reason)
        sidi_reason = plan[_expected_question_key("foreign-field")]
        self.assertIn("sidi_bel_abbes", sidi_reason)
        self.assertNotIn(_expected_question_key("generic-source"), plan)
        self.assertNotIn(_expected_question_key("matching-source"), plan)

        quality = _analyze_source_quality(
            rows,
            _test_taxonomy(),
            quarantine_plan=plan,
            pack_id="oran",
            allow_missing_exam_occurrences=True,
        )
        self.assertEqual(1, quality.quarantines[tlemcen_reason])
        self.assertEqual(1, quality.quarantines[sidi_reason])


class CurriculumTaxonomyTest(unittest.TestCase):
    def test_enforces_category_qualified_subcategories_and_general_fallback(self) -> None:
        taxonomy = _test_taxonomy()
        row = _question_row("qualified")
        placement, reason = _resolve_curriculum_placement(row, taxonomy)

        self.assertIsNone(reason)
        expected_category = _expected_category_key("cat-medicine")
        self.assertEqual(
            _expected_subcategory_key(expected_category, "topic-general"),
            placement.subcategory_source_key,
        )

        general_row = _question_row("general")
        general_row.pop("subcategoryId")
        general_row.pop("subcategoryName")
        placement, reason = _resolve_curriculum_placement(general_row, taxonomy)

        self.assertIsNone(reason)
        self.assertTrue(placement.general_fallback)
        self.assertEqual(
            _expected_subcategory_key(expected_category, "general"),
            placement.subcategory_source_key,
        )

    def test_rejects_incomplete_or_unknown_taxonomy(self) -> None:
        missing_key = _question_row("missing-topic-key")
        missing_key.pop("subcategoryId")
        placement, reason = _resolve_curriculum_placement(
            missing_key,
            _test_taxonomy(),
        )
        self.assertIsNone(placement)
        self.assertEqual(
            "missing required curriculum subcategory source key",
            reason,
        )

        unknown = _question_row("unknown-category")
        unknown["categoryId"] = "unknown"
        unknown["categoryName"] = "Unknown"
        placement, reason = _resolve_curriculum_placement(
            unknown,
            _test_taxonomy(),
        )
        self.assertIsNone(placement)
        self.assertEqual("missing or unknown curriculum category", reason)

    def test_resolves_by_source_key_and_normalized_alias(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "taxonomy.json"
            path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "Alg1",
                                "name": "Anatomie (2ème année)",
                                "studyLevel": 2,
                                "orderIndex": 3,
                                "aliases": ["Anatomie 2eme"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            taxonomy = _load_curriculum_taxonomy(path)

        exact, exact_inferred = taxonomy.resolve(
            source_key="Alg1",
            source_name="ignored",
        )
        alias, alias_inferred = taxonomy.resolve(
            source_key="unknown",
            source_name="ANATOMIE 2ÈME",
        )
        self.assertEqual("Alg1", exact.source_key if exact else None)
        self.assertFalse(exact_inferred)
        self.assertEqual("Alg1", alias.source_key if alias else None)
        self.assertTrue(alias_inferred)

    def test_subcategory_order_is_stable_and_accent_insensitive(self) -> None:
        conn = sqlite3.connect(":memory:")
        try:
            _create_schema(conn)
            category_id = int(
                conn.execute(
                    """
                    INSERT INTO categories (
                      name, source_key, order_index, study_level
                    ) VALUES ('Medicine', 'cat', 0, 1)
                    """
                ).lastrowid
            )
            for name, source_key in (
                ("Zoologie", "z"),
                ("Épidémiologie", "e"),
                ("Anatomie", "a"),
            ):
                conn.execute(
                    """
                    INSERT INTO subcategories (
                      category_id, name, source_key, order_index, study_level
                    ) VALUES (?, ?, ?, 99, 1)
                    """,
                    (category_id, name, source_key),
                )

            _stabilize_subcategory_order(conn)
            ordered = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM subcategories ORDER BY order_index"
                )
            ]
        finally:
            conn.close()

        self.assertEqual(["Anatomie", "Épidémiologie", "Zoologie"], ordered)


class CompilerRuntimeContractTest(unittest.TestCase):
    def _default_published_pack(
        self,
    ) -> tuple[dict[str, object], Path, Path, Path]:
        root = _repo_root()
        app_root = root / "icosionapp"
        catalog_path = app_root / "assets" / "database" / "packs" / "catalog.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        default_pack_id = catalog["defaultPackId"]
        default_pack = next(
            pack for pack in catalog["packs"] if pack["id"] == default_pack_id
        )

        def resolve_asset(key: str) -> Path:
            asset_path = (app_root / str(default_pack[key])).resolve()
            asset_path.relative_to(app_root.resolve())
            return asset_path

        database_path = resolve_asset("databaseAsset")
        manifest_path = resolve_asset("manifestAsset")
        hash_path = resolve_asset("sha256Asset")
        self.assertTrue(database_path.is_file())
        self.assertTrue(manifest_path.is_file())
        self.assertTrue(hash_path.is_file())
        return default_pack, database_path, manifest_path, hash_path

    def test_shared_quiz_grading_policy_vectors_match_compiler_contract(self) -> None:
        root = _repo_root()
        vectors_path = (
            root
            / "icosionapp"
            / "test"
            / "data"
            / "quiz_grading_policy_vectors.json"
        )
        policy_path = (
            root
            / "icosionapp"
            / "lib"
            / "core"
            / "quiz"
            / "quiz_grading_policy.dart"
        )

        vectors = json.loads(vectors_path.read_text(encoding="utf-8"))
        policy = vectors["policy"]

        self.assertEqual(1, vectors["schemaVersion"])
        self.assertEqual(
            _dart_string_const(policy_path, "quizScoringPolicyVersion"),
            policy["scoringVersion"],
        )
        self.assertEqual(
            _dart_string_const(policy_path, "quizGradingPolicyVersion"),
            policy["gradingVersion"],
        )
        self.assertEqual(
            _dart_string_const(policy_path, "quizGradingNormalizationVersion"),
            policy["normalizationVersion"],
        )

        for vector in vectors["responseTypeVectors"]:
            with self.subTest(vector=vector["label"]):
                self.assertEqual(
                    vector["compilerResponseType"],
                    normalize_response_type(vector["input"]),
                )

    def test_compiler_manifest_and_flutter_schema_contract_match(self) -> None:
        root = _repo_root()
        content_database_path = (
            root / "icosionapp" / "lib" / "data" / "content" / "content_database.dart"
        )
        database_seed_path = (
            root / "icosionapp" / "lib" / "storage" / "database_seed_io.dart"
        )
        (
            default_pack,
            database_path,
            manifest_path,
            hash_path,
        ) = self._default_published_pack()

        self.assertEqual(
            APP_SCHEMA_VERSION,
            _dart_int_const(content_database_path, "contentDatabaseSchemaVersion"),
        )
        self.assertEqual(
            APP_SCHEMA_VERSION,
            _dart_int_const(database_seed_path, "expectedContentSchemaVersion"),
        )

        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        database_hash = _sha256_file(database_path)
        with sqlite3.connect(database_path) as conn:
            installed_schema_version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(MANIFEST_VERSION, manifest["manifestVersion"])
        self.assertEqual(APP_SCHEMA_VERSION, manifest["contentSchemaVersion"])
        # Runtime compatibility is scoped to the compiler major; publication
        # tests below still assert the exact current version on fresh outputs.
        self.assertEqual(
            COMPILER_VERSION.split(".", 1)[0],
            str(manifest["compilerVersion"]).split(".", 1)[0],
        )
        self.assertEqual(
            EXAM_OCCURRENCE_PARSER_VERSION,
            manifest["examParserVersion"],
        )
        self.assertEqual(APP_SCHEMA_VERSION, installed_schema_version)
        self.assertEqual(default_pack["id"], manifest["pack"]["id"])
        self.assertEqual(default_pack["databaseAsset"], manifest["database"]["path"])
        self.assertEqual(database_hash, manifest["database"]["sha256"])
        self.assertEqual(database_hash, default_pack["sha256"])
        self.assertEqual(database_hash, hash_path.read_text(encoding="utf-8").strip())
        self.assertEqual(database_path.stat().st_size, manifest["database"]["bytes"])
        self.assertEqual(database_path.stat().st_size, default_pack["bytes"])
        self.assertEqual(
            SCHEMA_FINGERPRINT_ALGORITHM,
            manifest["schema"]["algorithm"],
        )
        self.assertEqual(
            _schema_fingerprint(database_path),
            manifest["schema"]["fingerprint"],
        )

    def test_fresh_compiler_schema_matches_bundled_schema_fingerprint(self) -> None:
        _, bundled_database_path, _, _ = self._default_published_pack()
        with tempfile.TemporaryDirectory() as directory:
            fresh_database_path = Path(directory) / "fresh.db"
            conn = sqlite3.connect(fresh_database_path)
            try:
                _configure_sqlite(conn)
                _create_schema(conn)
                conn.commit()
                conn.execute(f"PRAGMA user_version = {APP_SCHEMA_VERSION}")
                conn.execute("ANALYZE")
                conn.execute("VACUUM")
            finally:
                conn.close()

            self.assertEqual(
                _schema_fingerprint(bundled_database_path),
                _schema_fingerprint(fresh_database_path),
            )


class DeterministicBuildTest(unittest.TestCase):
    def test_repeated_database_builds_have_identical_sha256(self) -> None:
        rows = [_question_row("deterministic-q1")]
        with tempfile.TemporaryDirectory() as directory:
            first = Path(directory) / "first.db"
            second = Path(directory) / "second.db"
            for path in (first, second):
                conn = sqlite3.connect(path)
                try:
                    _configure_sqlite(conn)
                    _create_schema(conn)
                    conn.execute("BEGIN")
                    _import_rows(
                        conn,
                        rows,
                        imported_at=None,
                        taxonomy=_test_taxonomy(),
                    )
                    audit = _audit_database(conn)
                    self.assertEqual([], audit.errors)
                    conn.commit()
                    conn.execute(f"PRAGMA user_version = {APP_SCHEMA_VERSION}")
                    conn.execute("ANALYZE")
                    conn.execute("VACUUM")
                finally:
                    conn.close()

            first_hash = hashlib.sha256(first.read_bytes()).hexdigest()
            second_hash = hashlib.sha256(second.read_bytes()).hexdigest()

        self.assertEqual(first_hash, second_hash)

    def test_content_timestamp_is_null_or_source_date_epoch(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            self.assertIsNone(_deterministic_content_timestamp(None))
        with mock.patch.dict("os.environ", {"SOURCE_DATE_EPOCH": "0"}, clear=True):
            self.assertEqual(
                "1970-01-01T00:00:00Z",
                _deterministic_content_timestamp(None),
            )

    def test_explicit_content_timestamp_is_validated_and_normalized(self) -> None:
        self.assertEqual(
            "2026-08-09T11:30:00Z",
            _deterministic_content_timestamp("2026-08-09T12:30:00+01:00"),
        )
        for value in ("", "not-a-timestamp", "2026-08-09T12:30:00"):
            with self.subTest(value=value):
                with self.assertRaisesRegex(SystemExit, "--imported-at"):
                    _deterministic_content_timestamp(value)

    def test_source_date_epoch_build_reproduces_published_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "questions.json"
            taxonomy_path = root / "taxonomy.json"
            input_path.write_text(
                json.dumps([_question_row("reproducible-cli-output")]),
                encoding="utf-8",
            )
            taxonomy_path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-medicine",
                                "name": "Medicine",
                                "studyLevel": 1,
                                "orderIndex": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            outputs = []
            for label in ("first", "second"):
                app_root = root / label / "icosionapp"
                app_root.mkdir(parents=True)
                output_path = app_root / "assets" / "database" / "questions.db"
                result = subprocess.run(
                    [
                        sys.executable,
                        str(
                            Path(__file__).resolve().parent
                            / "import_questions_db_to_flutter.py"
                        ),
                        "--input",
                        str(input_path),
                        "--taxonomy",
                        str(taxonomy_path),
                        "--sqlite-out",
                        str(output_path),
                    ],
                    cwd=app_root,
                    env={**os.environ, "SOURCE_DATE_EPOCH": "0"},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(0, result.returncode, result.stderr)
                outputs.append(
                    {
                        "db": output_path.read_bytes(),
                        "hash": output_path.with_suffix(".db.sha256").read_text(
                            encoding="utf-8"
                        ),
                        "manifest": output_path.with_suffix(
                            ".db.manifest.json"
                        ).read_text(encoding="utf-8"),
                        "summary": (app_root / "build_summary.md").read_text(
                            encoding="utf-8"
                        ),
                        "quality": json.loads(
                            (app_root / "data_quality_report.json").read_text(
                                encoding="utf-8"
                            )
                        ),
                    }
                )

            self.assertEqual(outputs[0]["db"], outputs[1]["db"])
            self.assertEqual(outputs[0]["hash"], outputs[1]["hash"])
            self.assertEqual(outputs[0]["manifest"], outputs[1]["manifest"])
            self.assertEqual(outputs[0]["summary"], outputs[1]["summary"])
            for output in outputs:
                output["quality"].pop("inputFile", None)
                output["quality"].pop("outputDatabase", None)
            self.assertEqual(outputs[0]["quality"], outputs[1]["quality"])

    def test_failed_staged_build_preserves_published_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "invalid.json"
            taxonomy_path = root / "taxonomy.json"
            output_path = root / "questions.db"
            hash_path = root / "questions.db.sha256"
            manifest_path = root / "questions.db.manifest.json"
            build_summary_path = root / "build_summary.md"
            quality_report_path = root / "data_quality_report.json"
            input_path.write_text(
                json.dumps(
                    [
                        {
                            "id": "invalid-choice",
                            "text": "Explain.",
                            "type": "QCM",
                            "categoryId": "cat-medicine",
                            "categoryName": "Medicine",
                            "subcategoryId": "topic",
                            "subcategoryName": "General",
                        }
                    ]
                ),
                encoding="utf-8",
            )
            taxonomy_path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-medicine",
                                "name": "Medicine",
                                "studyLevel": 1,
                                "orderIndex": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            output_path.write_bytes(b"published-database")
            hash_path.write_text("published-hash", encoding="utf-8")
            manifest_path.write_text("published-manifest", encoding="utf-8")
            build_summary_path.write_text("published-summary", encoding="utf-8")
            quality_report_path.write_text("published-quality", encoding="utf-8")

            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parent
                        / "import_questions_db_to_flutter.py"
                    ),
                    "--input",
                    str(input_path),
                    "--taxonomy",
                    str(taxonomy_path),
                    "--sqlite-out",
                    str(output_path),
                    "--overwrite",
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertNotEqual(0, result.returncode)
            self.assertEqual(b"published-database", output_path.read_bytes())
            self.assertEqual("published-hash", hash_path.read_text(encoding="utf-8"))
            self.assertEqual(
                "published-manifest",
                manifest_path.read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "published-summary",
                build_summary_path.read_text(encoding="utf-8"),
            )
            self.assertEqual(
                "published-quality",
                quality_report_path.read_text(encoding="utf-8"),
            )
            self.assertFalse((root / ".questions.db.building").exists())
            self.assertFalse((root / ".questions.db.staging").exists())

    def test_successful_build_publishes_all_outputs_after_staging(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "questions.json"
            taxonomy_path = root / "taxonomy.json"
            output_path = root / "questions.db"
            hash_path = root / "questions.db.sha256"
            manifest_path = root / "questions.db.manifest.json"
            build_summary_path = root / "build_summary.md"
            quality_report_path = root / "data_quality_report.json"
            input_path.write_text(
                json.dumps([_question_row("staged-success")]),
                encoding="utf-8",
            )
            taxonomy_path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-medicine",
                                "name": "Medicine",
                                "studyLevel": 1,
                                "orderIndex": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parent
                        / "import_questions_db_to_flutter.py"
                    ),
                    "--input",
                    str(input_path),
                    "--taxonomy",
                    str(taxonomy_path),
                    "--explanation-profile",
                    EXPLANATION_PROFILE_WITHOUT_ALL,
                    "--sqlite-out",
                    str(output_path),
                ],
                cwd=root,
                env={**os.environ, "SOURCE_DATE_EPOCH": "0"},
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(output_path.exists())
            self.assertTrue(hash_path.exists())
            self.assertTrue(manifest_path.exists())
            self.assertTrue(build_summary_path.exists())
            self.assertTrue(quality_report_path.exists())
            self.assertFalse((root / ".questions.db.staging").exists())

            db_hash = hashlib.sha256(output_path.read_bytes()).hexdigest()
            self.assertEqual(db_hash, hash_path.read_text(encoding="utf-8").strip())
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(db_hash, manifest["database"]["sha256"])
            self.assertEqual("questions.db", manifest["database"]["path"])
            self.assertEqual("questions.json", manifest["input"]["path"])
            self.assertEqual(
                hashlib.sha256(input_path.read_bytes()).hexdigest(),
                manifest["input"]["sha256"],
            )
            self.assertEqual("loaded", manifest["inputs"][0]["status"])
            self.assertEqual(
                EXPLANATION_PROFILE_WITHOUT_ALL,
                manifest["explanationProfile"],
            )
            self.assertEqual(
                _schema_fingerprint(output_path),
                manifest["schema"]["fingerprint"],
            )
            self.assertEqual(
                "passed",
                json.loads(
                    quality_report_path.read_text(encoding="utf-8")
                )["buildStatus"],
            )
            self.assertEqual(
                EXPLANATION_PROFILE_WITHOUT_ALL,
                json.loads(
                    quality_report_path.read_text(encoding="utf-8")
                )["explanationProfile"],
            )
            self.assertIn(
                "**Build Status:** PASSED",
                build_summary_path.read_text(encoding="utf-8"),
            )
            self.assertIn(
                f"**Explanation Profile:** `{EXPLANATION_PROFILE_WITHOUT_ALL}`",
                build_summary_path.read_text(encoding="utf-8"),
            )

    def test_compiler_does_not_delete_unowned_deterministic_staging_sibling(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            input_path = root / "questions.json"
            taxonomy_path = root / "taxonomy.json"
            output_path = root / "questions.db"
            unowned_staging = root / ".questions.db.staging"
            unowned_evidence = unowned_staging / "keep.txt"
            input_path.write_text(
                json.dumps([_question_row("owned-staging")]),
                encoding="utf-8",
            )
            taxonomy_path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-medicine",
                                "name": "Medicine",
                                "studyLevel": 1,
                                "orderIndex": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            unowned_staging.mkdir()
            unowned_evidence.write_text("not compiler-owned", encoding="utf-8")

            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parent
                        / "import_questions_db_to_flutter.py"
                    ),
                    "--input",
                    str(input_path),
                    "--taxonomy",
                    str(taxonomy_path),
                    "--sqlite-out",
                    str(output_path),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertEqual(
                "not compiler-owned",
                unowned_evidence.read_text(encoding="utf-8"),
            )
            self.assertEqual(
                [],
                list(root.glob(".questions.db.staging-*-*")),
            )


class UniversityPackCompilerTest(unittest.TestCase):
    def _write_bundle(
        self,
        path: Path,
        bundle_id: str,
        rows: list[dict[str, object]],
    ) -> None:
        path.write_text(
            json.dumps(
                [
                    {
                        "id": bundle_id,
                        "name": f"Quiz {bundle_id}",
                        "type": "quiz",
                        "savedAt": 1,
                        "questionsCount": len(rows),
                        "data": {"questions": rows},
                    }
                ]
            ),
            encoding="utf-8",
        )

    def _run_duplicate_revision_build(
        self,
        root: Path,
        input_paths: list[Path],
        *,
        policy: str | None = None,
        explanation_profile: str | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        output_path = root / "batna_questions.db"
        command = [
            sys.executable,
            str(Path(__file__).resolve().parent / "import_questions_db_to_flutter.py"),
        ]
        for input_path in input_paths:
            command.extend(("--input", str(input_path)))
        command.extend(
            (
                "--taxonomy",
                "auto",
                "--pack-id",
                "batna",
                "--pack-label",
                "Batna",
                "--allow-missing-exam-occurrences",
                "--sqlite-out",
                str(output_path),
            )
        )
        if policy is not None:
            command.extend(("--duplicate-revision-policy", policy))
        if explanation_profile is not None:
            command.extend(("--explanation-profile", explanation_profile))
        return (
            subprocess.run(
                command,
                cwd=root,
                env={**os.environ, "SOURCE_DATE_EPOCH": "0"},
                capture_output=True,
                text=True,
                check=False,
            ),
            output_path,
        )

    def test_duplicate_revision_default_policy_fails_across_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            earlier = _question_row("overlay-question")
            later = _question_row("overlay-question")
            earlier["Tag"] = ["Externat Batna", "EMD1 2024"]
            later["Tag"] = ["Externat Batna", "EMD1 2024"]
            earlier["categoryId"] = "cat-superseded"
            earlier["categoryName"] = "Superseded category"
            earlier["text"] = "Earlier authoritative candidate."
            later["text"] = "Later authoritative candidate."
            self._write_bundle(first, "bundle-1", [earlier])
            self._write_bundle(second, "bundle-2", [later])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
            )

            self.assertNotEqual(0, result.returncode)
            self.assertIn("Question UUID has multiple revisions", result.stderr)
            self.assertFalse(output_path.exists())

    def test_later_input_wins_and_preserves_all_source_quiz_memberships(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            earlier = _question_row("overlay-question")
            later = _question_row("overlay-question")
            earlier["Tag"] = ["Externat Batna", "EMD1 2024"]
            later["Tag"] = ["Externat Batna", "EMD1 2024"]
            earlier["categoryId"] = "cat-superseded"
            earlier["categoryName"] = "Superseded category"
            earlier["text"] = "Earlier authoritative candidate."
            later["text"] = "Later authoritative candidate."
            self._write_bundle(first, "bundle-1", [earlier])
            self._write_bundle(second, "bundle-2", [later])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
                policy="later-input-wins",
            )

            self.assertEqual(0, result.returncode, result.stderr)
            connection = sqlite3.connect(output_path)
            try:
                self.assertEqual(
                    "Later authoritative candidate.",
                    connection.execute("SELECT text FROM questions").fetchone()[0],
                )
                self.assertEqual(
                    2,
                    connection.execute(
                        "SELECT count(*) FROM source_quiz_questions"
                    ).fetchone()[0],
                )
            finally:
                connection.close()

            manifest = json.loads(
                output_path.with_suffix(".db.manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            resolution = manifest["duplicateRevisionResolution"]
            self.assertEqual("later-input-wins", resolution["policy"])
            self.assertEqual(1, resolution["crossInputOverrideCount"])
            self.assertEqual(1, len(resolution["crossInputOverrideSamples"]))
            self.assertEqual(1, manifest["taxonomy"]["modules"])
            quality = json.loads(
                (root / "data_quality_report.json").read_text(encoding="utf-8")
            )
            quality_resolution = quality["duplicateRevisionResolution"]
            self.assertEqual(1, len(quality_resolution["crossInputOverrides"]))
            record = quality_resolution["crossInputOverrides"][0]
            self.assertEqual("batna_quizzes2.json", record["winningInput"])
            self.assertEqual(["batna_quizzes1.json"], record["losingInputs"])
            self.assertIsNotNone(record["winningRevisionHash"])
            self.assertTrue(all(record["losingRevisionHashes"]))
            self.assertEqual(1, record["winner"]["rowIndex"])
            self.assertEqual(0, record["losers"][0]["rowIndex"])
            self.assertEqual(
                ["taxonomyPlacement"],
                quality_resolution["crossInputMetadataChanges"][0][
                    "changedFields"
                ],
            )

    def test_later_input_policy_resolves_same_file_revision_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "batna_quizzes1.json"
            first_row = _question_row("same-file-conflict")
            second_row = _question_row("same-file-conflict")
            first_row["Tag"] = ["Externat Batna", "EMD1 2024"]
            second_row["Tag"] = ["Externat Batna", "EMD1 2024"]
            first_row["text"] = "First same-file payload."
            second_row["text"] = "Second same-file payload."
            self._write_bundle(source, "bundle-1", [first_row, second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [source],
                policy="later-input-wins",
            )

            self.assertEqual(0, result.returncode, result.stderr)
            connection = sqlite3.connect(output_path)
            try:
                self.assertEqual(
                    "Second same-file payload.",
                    connection.execute("SELECT text FROM questions").fetchone()[0],
                )
                self.assertEqual(
                    2,
                    connection.execute(
                        "SELECT count(*) FROM source_quiz_questions"
                    ).fetchone()[0],
                )
            finally:
                connection.close()

            manifest = json.loads(
                output_path.with_suffix(".db.manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            resolution = manifest["duplicateRevisionResolution"]
            self.assertEqual("later-input-wins", resolution["policy"])
            self.assertEqual(1, resolution["crossInputOverrideCount"])
            sample = resolution["crossInputOverrideSamples"][0]
            self.assertEqual("batna_quizzes1.json", sample["winningInput"])
            self.assertEqual(["batna_quizzes1.json"], sample["losingInputs"])
            self.assertEqual(1, sample["winner"]["rowIndex"])
            self.assertEqual(0, sample["losers"][0]["rowIndex"])

    def test_duplicate_revision_ignores_stats_and_timestamps(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            first_row = _question_row("nonsemantic-noise")
            second_row = _question_row("nonsemantic-noise")
            for row in (first_row, second_row):
                row["Tag"] = ["Externat Batna", "EMD1 2024"]
            first_row["updatedAt"] = {
                "_seconds": 1_700_000_000,
                "_nanoseconds": 0,
            }
            second_row["updatedAt"] = "2024-01-01T00:00:00Z"
            first_row["stats"] = {"answers": 12, "correct": 3}
            second_row["stats"] = {"answers": 100, "correct": 99}
            self._write_bundle(first, "bundle-1", [first_row])
            self._write_bundle(second, "bundle-2", [second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
            )

            self.assertEqual(0, result.returncode, result.stderr)
            manifest = json.loads(
                output_path.with_suffix(".db.manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(
                0,
                manifest["duplicateRevisionResolution"][
                    "crossInputOverrideCount"
                ],
            )

    def test_default_policy_fails_normalized_occurrence_or_tag_disagreement(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            first_row = _question_row("occurrence-conflict")
            second_row = _question_row("occurrence-conflict")
            first_row["Tag"] = ["Externat Batna", "EMD1 2024"]
            second_row["Tag"] = ["Externat Batna", "EMD2 2025"]
            self._write_bundle(first, "bundle-1", [first_row])
            self._write_bundle(second, "bundle-2", [second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
            )

            self.assertNotEqual(0, result.returncode)
            self.assertIn("multiple revisions across inputs", result.stderr)
            self.assertFalse(output_path.exists())

    def test_omitted_explanations_do_not_trigger_selected_profile_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            first_row = _question_row("profile-aware-conflict")
            second_row = _question_row("profile-aware-conflict")
            for row in (first_row, second_row):
                row["Tag"] = ["Externat Batna", "EMD1 2024"]
            first_row["explanation"] = "First question explanation."
            second_row["explanation"] = "Second question explanation."
            first_row["suggestionsLocal"][0]["explanation"] = "First option detail."
            second_row["suggestionsLocal"][0]["explanation"] = "Second option detail."
            self._write_bundle(first, "bundle-1", [first_row])
            self._write_bundle(second, "bundle-2", [second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
                explanation_profile=EXPLANATION_PROFILE_WITHOUT_ALL,
            )
            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(output_path.exists())

            full_root = root / "full"
            full_root.mkdir()
            full_result, _ = self._run_duplicate_revision_build(
                full_root,
                [first, second],
                explanation_profile=EXPLANATION_PROFILE_FULL,
            )
            self.assertNotEqual(0, full_result.returncode)
            self.assertIn("multiple revisions across inputs", full_result.stderr)

    def test_same_input_case_identity_disagreement_fails(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "batna_quizzes1.json"
            first_row = _question_row("same-file-case")
            second_row = _question_row(
                "same-file-case",
                case_key="case-b",
                case_vignette="A meaningful clinical vignette.",
            )
            for row in (first_row, second_row):
                row["Tag"] = ["Externat Batna", "EMD1 2024"]
            self._write_bundle(source, "bundle-1", [first_row, second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [source],
                policy="later-input-wins",
            )

            self.assertNotEqual(0, result.returncode)
            self.assertIn("multiple revisions within one input", result.stderr)
            self.assertFalse(output_path.exists())

    def test_later_input_with_older_timestamp_does_not_veto(self) -> None:

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            first_row = _question_row("older-winner")
            second_row = _question_row("older-winner")
            for row in (first_row, second_row):
                row["Tag"] = ["Externat Batna", "EMD1 2024"]
            first_row["updatedAt"] = "2025-01-01T00:00:00Z"
            second_row["updatedAt"] = "2024-01-01T00:00:00Z"
            self._write_bundle(first, "bundle-1", [first_row])
            self._write_bundle(second, "bundle-2", [second_row])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
                policy="later-input-wins",
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertTrue(output_path.exists())

    def test_quarantined_later_winner_is_reported_explicitly(self) -> None:

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "batna_quizzes1.json"
            second = root / "batna_quizzes2.json"
            earlier = _question_row("quarantined-winner")
            stable = _question_row("stable-question")
            invalid_later = _question_row("quarantined-winner")
            invalid_later["suggestionsLocal"] = []
            for row in (earlier, stable, invalid_later):
                row["Tag"] = ["Externat Batna", "EMD1 2024"]
            self._write_bundle(first, "bundle-1", [earlier, stable])
            self._write_bundle(second, "bundle-2", [invalid_later])

            result, output_path = self._run_duplicate_revision_build(
                root,
                [first, second],
                policy="later-input-wins",
            )

            self.assertEqual(0, result.returncode, result.stderr)
            quality = json.loads(
                (root / "data_quality_report.json").read_text(encoding="utf-8")
            )
            resolution = quality["duplicateRevisionResolution"]
            self.assertEqual(0, resolution["crossInputOverrideCount"])
            self.assertEqual(1, resolution["supersededByQuarantinedWinnerCount"])
            self.assertEqual(
                "supersededByQuarantinedWinner",
                resolution["supersededByQuarantinedWinner"][0]["resolution"],
            )
            connection = sqlite3.connect(output_path)
            try:
                self.assertEqual(
                    [("Choose the correct answer.",)],
                    connection.execute("SELECT text FROM questions").fetchall(),
                )
            finally:
                connection.close()

    def test_multi_input_pack_build_auto_taxonomy_and_isolated_reports(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first_path = root / "batna_quizzes1.json"
            empty_path = root / "batna_quizzes2.json"
            structural_empty_path = root / "batna_quizzes3.json"
            second_path = root / "batna_quizzes4.json"
            output_path = root / "published" / "batna_questions.db"
            summary_path = root / "reports" / "batna_summary.md"
            quality_path = root / "reports" / "batna_quality.json"
            generated_taxonomy_path = root / "reports" / "batna_taxonomy.json"

            with_occurrence = _question_row("pack-q1")
            with_occurrence["Tag"] = ["Externat Batna", "EMD1 2024"]
            without_occurrence = _question_row("pack-q2")
            without_occurrence.pop("Tag")
            first_path.write_text(
                json.dumps([with_occurrence]),
                encoding="utf-8",
            )
            empty_path.write_bytes(b"")
            structural_empty_path.write_text("[]", encoding="utf-8")
            second_path.write_text(
                json.dumps([without_occurrence]),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parent
                        / "import_questions_db_to_flutter.py"
                    ),
                    "--input",
                    str(first_path),
                    "--input",
                    str(empty_path),
                    "--input",
                    str(structural_empty_path),
                    "--input",
                    str(second_path),
                    "--taxonomy",
                    "auto",
                    "--generated-taxonomy-out",
                    str(generated_taxonomy_path),
                    "--pack-id",
                    "batna",
                    "--pack-label",
                    "Batna",
                    "--allow-missing-exam-occurrences",
                    "--build-summary-out",
                    str(summary_path),
                    "--quality-report-out",
                    str(quality_path),
                    "--sqlite-out",
                    str(output_path),
                ],
                cwd=root,
                env={**os.environ, "SOURCE_DATE_EPOCH": "0"},
                capture_output=True,
                text=True,
                check=False,
            )

            self.assertEqual(0, result.returncode, result.stderr)
            self.assertIn("Skipping empty input file", result.stderr)
            self.assertIn("Skipping structurally empty input file", result.stderr)
            self.assertTrue(summary_path.exists())
            self.assertTrue(quality_path.exists())
            self.assertTrue(generated_taxonomy_path.exists())
            self.assertFalse((root / "build_summary.md").exists())
            self.assertFalse((root / "data_quality_report.json").exists())

            manifest = json.loads(
                output_path.with_suffix(".db.manifest.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertEqual(COMPILER_VERSION, manifest["compilerVersion"])
            self.assertEqual({"id": "batna", "label": "Batna"}, manifest["pack"])
            self.assertTrue(manifest["allowMissingExamOccurrences"])
            self.assertEqual(
                [
                    "loaded",
                    "skipped_empty",
                    "skipped_no_questions",
                    "loaded",
                ],
                [item["status"] for item in manifest["inputs"]],
            )
            self.assertEqual([1, 0, 0, 1], [item["rows"] for item in manifest["inputs"]])
            self.assertEqual("<multiple>", manifest["input"]["path"])
            self.assertEqual(2, manifest["input"]["rows"])
            self.assertEqual(4, manifest["input"]["fileCount"])
            self.assertEqual(
                manifest["input"]["aggregateSha256"],
                manifest["input"]["sha256"],
            )
            self.assertEqual(
                ["externat_batna", "residanat_batna"],
                [item["code"] for item in manifest["examSources"]],
            )
            self.assertEqual("auto", manifest["taxonomy"]["mode"])
            self.assertEqual(1, manifest["taxonomy"]["modules"])
            self.assertEqual(
                "icosion-legacy-batna",
                manifest["identity"]["sourceAuthority"],
            )
            self.assertEqual(1, manifest["quality"]["questionsWithoutExamOccurrences"])
            self.assertEqual("batna_summary.md", manifest["reports"]["buildSummary"])
            self.assertEqual("batna_quality.json", manifest["reports"]["dataQuality"])

            taxonomy = json.loads(generated_taxonomy_path.read_text(encoding="utf-8"))
            self.assertEqual(1, len(taxonomy["modules"]))
            self.assertIsNone(taxonomy["modules"][0]["studyLevel"])

            quality = json.loads(quality_path.read_text(encoding="utf-8"))
            self.assertEqual({"id": "batna", "label": "Batna"}, quality["pack"])
            self.assertEqual(2, quality["summary"]["questions"])
            self.assertTrue(
                any(
                    "allowed by policy: 1" in warning
                    for warning in quality["audit"]["warnings"]
                )
            )
            self.assertIn("**Pack:** `batna` (Batna)", summary_path.read_text(encoding="utf-8"))

            conn = sqlite3.connect(output_path)
            try:
                self.assertEqual(
                    [
                        ("externat_batna", "Externat Batna"),
                        ("residanat_batna", "Résidanat Batna"),
                    ],
                    conn.execute(
                        "SELECT code, label FROM exam_sources ORDER BY order_index"
                    ).fetchall(),
                )
                self.assertEqual(
                    [(None,)],
                    conn.execute("SELECT study_level FROM categories").fetchall(),
                )
                self.assertEqual(1, conn.execute(
                    "SELECT count(*) FROM question_exam_occurrences"
                ).fetchone()[0])
            finally:
                conn.close()

    def test_input_loader_reports_empty_files_and_malformed_json_precisely(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            blank = root / "blank.json"
            structural = root / "structural.json"
            malformed = root / "malformed.json"
            blank.write_text(" \n\t", encoding="utf-8")
            structural.write_text('{"questions": []}', encoding="utf-8")
            malformed.write_text("{]", encoding="utf-8")

            rows, results, row_input_indexes = _load_input_files([blank, structural])
            self.assertEqual([], rows)
            self.assertEqual([], row_input_indexes)
            self.assertEqual(
                ["skipped_empty", "skipped_no_questions"],
                [result.status for result in results],
            )
            self.assertEqual(_aggregate_input_hash(results), _aggregate_input_hash(results))
            with self.assertRaisesRegex(
                SystemExit,
                r"Malformed JSON in .*malformed\.json: .*\(line 1, column 2\)",
            ):
                _load_input_files([malformed])

    def test_cli_fails_when_all_inputs_are_empty(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            blank = root / "blank.json"
            structural = root / "structural.json"
            blank.write_bytes(b"")
            structural.write_text("[]", encoding="utf-8")
            output = root / "questions.db"
            result = subprocess.run(
                [
                    sys.executable,
                    str(
                        Path(__file__).resolve().parent
                        / "import_questions_db_to_flutter.py"
                    ),
                    "--input",
                    str(blank),
                    "--input",
                    str(structural),
                    "--taxonomy",
                    "auto",
                    "--pack-id",
                    "batna",
                    "--sqlite-out",
                    str(output),
                ],
                cwd=root,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(0, result.returncode)
            self.assertIn("No questions found across 2 input file(s)", result.stderr)
            self.assertFalse(output.exists())

    def test_auto_taxonomy_retains_label_variants_for_one_id(self) -> None:
        first = _question_row("auto-conflict-1")
        second = _question_row("auto-conflict-2")
        third = _question_row("auto-conflict-3")
        second["categoryName"] = "Different Medicine"

        taxonomy, decoded, _ = _auto_curriculum_taxonomy(
            [first, second, third],
            pack_id="batna",
        )

        module = taxonomy.modules_by_source_key["cat-medicine"]
        self.assertEqual("Medicine", module.name)
        self.assertEqual((), module.aliases)
        self.assertEqual(
            [
                {
                    "sourceKey": "cat-medicine",
                    "canonicalName": "Medicine",
                    "aliases": ["Different Medicine"],
                }
            ],
            decoded["sourceLabelVariants"],
        )
        alias, inferred = taxonomy.resolve(
            source_key="unknown",
            source_name="Different Medicine",
        )
        self.assertIsNone(alias)
        self.assertFalse(inferred)

    def test_auto_taxonomy_allows_ambiguous_names_when_ids_are_exact(self) -> None:
        first = _question_row("auto-shared-name-1")
        second = _question_row("auto-shared-name-2")
        second["categoryId"] = "cat-medicine-2"
        second["categoryName"] = "Médicine"
        first["categoryName"] = "Medicine"

        taxonomy, decoded, _ = _auto_curriculum_taxonomy(
            [first, second],
            pack_id="batna",
        )

        self.assertEqual(2, len(decoded["modules"]))
        self.assertEqual(2, len(taxonomy.modules_by_source_key))
        self.assertNotIn("medicine", taxonomy.modules_by_normalized_name)
        exact, inferred = taxonomy.resolve(
            source_key="cat-medicine-2",
            source_name="Medicine",
        )
        self.assertEqual("cat-medicine-2", exact.source_key if exact else None)
        self.assertFalse(inferred)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "generated-taxonomy.json"
            path.write_text(json.dumps(decoded), encoding="utf-8")
            reloaded = _load_curriculum_taxonomy(path)
        self.assertNotIn("medicine", reloaded.modules_by_normalized_name)
        exact, inferred = reloaded.resolve(
            source_key="cat-medicine-2",
            source_name="Medicine",
        )
        self.assertEqual("cat-medicine-2", exact.source_key if exact else None)
        self.assertFalse(inferred)

    def test_nullable_study_level_and_pack_specific_source_codes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "taxonomy.json"
            path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-other",
                                "name": "Other",
                                "studyLevel": None,
                                "orderIndex": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            taxonomy = _load_curriculum_taxonomy(path)
            self.assertIsNone(taxonomy.modules_by_source_key["cat-other"].study_level)

            path.write_text(
                json.dumps(
                    {
                        "modules": [
                            {
                                "sourceKey": "cat-invalid",
                                "name": "Invalid",
                                "studyLevel": 0,
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            with self.assertRaisesRegex(SystemExit, "positive integer or null"):
                _load_curriculum_taxonomy(path)

        self.assertEqual(
            "externat_alger",
            _source_code_from_text("Externat Batna"),
        )
        self.assertEqual(
            "externat_batna",
            _source_code_from_text("Externat Batna", "batna"),
        )


if __name__ == "__main__":
    unittest.main()
