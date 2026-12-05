#!/usr/bin/env python3
"""
Build a Flutter-compatible SQLite question seed database (offline-only build).

Generates a clean, CRDT-free SQLite pack that matches the offline
ContentDatabase schema in icosionapp. Release publication is orchestrated by
build_university_packs.py; invoking this file directly is for one-pack builds.

No HLC timestamps, no node IDs, no delta-sync markers, no content_versions
table. Just plain content data.

Usage:
    python import_questions_db_to_flutter.py \\
        --input  data/algiers/algiers_quizzes1.json \\
        --sqlite-out ../../icosionapp/assets/database/questions.db \\
        --overwrite

The release builder publishes validated pack artifacts under
assets/database/packs/ for installation into app support on demand.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass, field
<<<<<<< HEAD
from datetime import UTC, datetime
=======
from datetime import datetime, timezone
>>>>>>> origin/main
from pathlib import Path
from typing import Any

from content_identity import (
    CLINICAL_CASE_REVISION_ALGORITHM,
<<<<<<< HEAD
    QUESTION_REVISION_ALGORITHM,
    ContentIdentityRegistry,
    canonical_component,
    category_uuid,
=======
    ContentIdentityRegistry,
    IDENTITY_EPOCH,
    QUESTION_REVISION_ALGORITHM,
    category_uuid,
    canonical_component,
>>>>>>> origin/main
    clinical_case_uuid,
    is_sha256,
    is_uuid,
    question_uuid,
    source_quiz_uuid,
    subcategory_uuid,
)
from question_helpers import (
    Summary,
    clean_to_markdown,
    clean_to_pure_text,
<<<<<<< HEAD
    combination_list,
    contains_html_markup,
=======
    contains_html_markup,
    combination_list,
>>>>>>> origin/main
    correct_letter_set,
    extract_options,
    extract_question_rows,
    first_string,
    infer_correct,
    int_value,
    normalize_combination,
    normalize_question_type,
    stable_id,
    string_list,
)

# Bump this to match ContentDatabase.schemaVersion.
APP_SCHEMA_VERSION = 10
COMPILER_VERSION = "10.1.0"
MANIFEST_VERSION = 3
EXAM_OCCURRENCE_PARSER_VERSION = 3
SCHEMA_FINGERPRINT_ALGORITHM = "sqlite-master-v1"
EXPLANATION_PROFILE_FULL = "full-explanation"
EXPLANATION_PROFILE_WITHOUT_OPTION = "without-option-explanation"
EXPLANATION_PROFILE_WITHOUT_QUESTION = "without-question-explanation"
EXPLANATION_PROFILE_WITHOUT_ALL = "without-all-explanation"
EXPLANATION_PROFILE_CHOICES = (
    EXPLANATION_PROFILE_FULL,
    EXPLANATION_PROFILE_WITHOUT_OPTION,
    EXPLANATION_PROFILE_WITHOUT_QUESTION,
    EXPLANATION_PROFILE_WITHOUT_ALL,
)

EXAM_SOURCE_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("externat_alger", "Externat Alger"),
    ("residanat_alger", "Résidanat Alger"),
)

EXAM_FAMILY_DEFINITIONS: tuple[tuple[str, str, int], ...] = (
    ("p", "P", 1),
    ("emd", "EMD", 1),
    ("uei", "UEI", 1),
    ("uet", "UET", 1),
    ("s", "S", 1),
    ("biologie", "Biologie", 0),
    ("clinique", "Clinique", 0),
    ("dossiers_cliniques", "Dossiers cliniques", 0),
)

EXAM_SESSION_KIND_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("regular", "Regular"),
    ("synthese", "Synthèse"),
    ("rattrapage", "Rattrapage"),
)

EXAM_INSTITUTION_DEFINITIONS: tuple[tuple[str, str], ...] = (
    ("ensm", "École Nationale de Santé Militaire (ENSM)"),
)

EXTERNAT_OCCURRENCE_FAMILIES = frozenset({"emd", "p", "s", "uei", "uet"})
RESIDANAT_OCCURRENCE_FAMILIES = frozenset(
    {"biologie", "clinique", "dossiers_cliniques"}
)
NORMALIZATION_STATUSES = frozenset({"parsed", "partial", "manual_review"})
PACK_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
DUPLICATE_REVISION_POLICIES = ("fail", "later-input-wins")
DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT = 20
UNIVERSITY_PACK_ALIASES: dict[str, tuple[str, ...]] = {
    "algiers": ("alger", "algiers"),
    "annaba": ("annaba",),
    "batna": ("batna",),
    "bejaia": ("bejaia",),
    "blida": ("blida",),
    "constantine": ("constantine",),
    "mostaganem": ("mostaganem",),
    "oran": ("oran",),
    "setif": ("setif",),
    "sidi_bel_abbes": ("sidi bel abbes",),
    "tizi_ouzou": ("tizi ouzou",),
    "tlemcen": ("tlemcen",),
}
EXAM_SOURCE_VALUE_KEYS = (
    "examSource",
    "exam_source",
    "examSourceCode",
    "exam_source_code",
    "source",
    "Source",
    "sourceName",
    "source_name",
    "sourceLabel",
    "source_label",
    "quizName",
    "sourceBundleName",
    "sourceBundleType",
)


@dataclass(frozen=True)
class InputFileResult:
    path: Path
    sha256: str
    rows: int
    status: str
    bytes: int

    def to_manifest(self) -> dict[str, Any]:
        return {
            "path": _manifest_path(self.path),
            "sha256": self.sha256,
            "rows": self.rows,
            "status": self.status,
        }


@dataclass
class BuildAuditResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class IdentityPreflightResult:
    duplicate_memberships: int = 0
    duplicate_revision_candidates: int = 0
    clinical_case_duplicate_memberships: int = 0
    canonical_row_indexes: dict[str, int] = field(default_factory=dict)
    cross_input_override_count: int = 0
    cross_input_override_samples: tuple[dict[str, Any], ...] = ()
    cross_input_overrides: tuple[dict[str, Any], ...] = ()
    cross_input_metadata_changes: tuple[dict[str, Any], ...] = ()
    superseded_by_quarantined_winner: tuple[dict[str, Any], ...] = ()
    duplicate_quarantined_candidates: tuple[dict[str, Any], ...] = ()

    def duplicate_revision_resolution_json(
        self,
        policy: str,
        *,
        include_all_overrides: bool = False,
    ) -> dict[str, Any]:
        result = {
            "policy": policy,
            "crossInputOverrideCount": self.cross_input_override_count,
            "crossInputOverrideSamples": list(self.cross_input_override_samples),
            "crossInputMetadataChangeCount": len(self.cross_input_metadata_changes),
            "crossInputMetadataChangeSamples": list(
                self.cross_input_metadata_changes[
                    :DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT
                ]
            ),
            "supersededByQuarantinedWinnerCount": len(
                self.superseded_by_quarantined_winner
            ),
            "supersededByQuarantinedWinnerSamples": list(
                self.superseded_by_quarantined_winner[
                    :DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT
                ]
            ),
            "duplicateQuarantinedCandidatesCount": len(
                self.duplicate_quarantined_candidates
            ),
            "duplicateQuarantinedCandidatesSamples": list(
                self.duplicate_quarantined_candidates[
                    :DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT
                ]
            ),
        }
        if include_all_overrides:
            result["crossInputOverrides"] = list(self.cross_input_overrides)
            result["crossInputMetadataChanges"] = list(
                self.cross_input_metadata_changes
            )
            result["supersededByQuarantinedWinner"] = list(
                self.superseded_by_quarantined_winner
            )
            result["duplicateQuarantinedCandidates"] = list(
                self.duplicate_quarantined_candidates
            )
        return result


@dataclass(frozen=True)
class ClinicalCaseRevisionPayload:
    source_key: str
    revision_hash: str
    title: str
    vignette_text: str | None
    language: str | None
    declared_questions_count: int | None
    media_url: str | None = None


@dataclass
class SourceQualityReport:
    observations: Counter[str] = field(default_factory=Counter)
    quarantines: Counter[str] = field(default_factory=Counter)
    transformations: Counter[str] = field(default_factory=Counter)
    samples: dict[str, list[str]] = field(default_factory=dict)
    quarantine_records: dict[str, list[str]] = field(default_factory=dict)

    def record(
        self,
        bucket: str,
        category: str,
        sample: str | None = None,
    ) -> None:
        counter = getattr(self, bucket)
        counter[category] += 1
        if sample:
            if bucket == "quarantines":
                self.quarantine_records.setdefault(category, []).append(sample)
            values = self.samples.setdefault(f"{bucket}:{category}", [])
            if len(values) < 5:
                values.append(sample)

    def to_json(self) -> dict[str, Any]:
        return {
            "observations": dict(self.observations),
            "quarantines": dict(self.quarantines),
            "transformations": dict(self.transformations),
        }


@dataclass(frozen=True)
class SourceQuizSnapshot:
    source_key: str
    name: str
    type: str | None
    saved_at_ms: int | None
    declared_questions_count: int | None
    payload_size: int | None
    payload_hash: str
    duplicate_of_source_key: str | None
    order_index: int


@dataclass(frozen=True)
class ExamOccurrence:
    raw_tag: str
    family: str | None
    exam_number: int | None
    session_kind: str
    institution: str | None
    year: int | None
    normalization_status: str
    parser_version: int = EXAM_OCCURRENCE_PARSER_VERSION


@dataclass(frozen=True)
class CurriculumModule:
    source_key: str
    name: str
    study_level: int | None
    order_index: int
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class CurriculumTaxonomy:
    modules_by_source_key: dict[str, CurriculumModule]
    modules_by_normalized_name: dict[str, CurriculumModule]

    @classmethod
<<<<<<< HEAD
    def empty(cls) -> CurriculumTaxonomy:
=======
    def empty(cls) -> "CurriculumTaxonomy":
>>>>>>> origin/main
        return cls({}, {})

    def resolve(
        self,
        *,
        source_key: str,
        source_name: str,
    ) -> tuple[CurriculumModule | None, bool]:
        exact = self.modules_by_source_key.get(source_key)
        if exact is not None:
            return exact, False
        inferred = self.modules_by_normalized_name.get(_normalized_lookup(source_name))
        return inferred, inferred is not None


@dataclass(frozen=True)
class CurriculumPlacement:
    module: CurriculumModule
    category_source_key: str
    category_name: str
    subcategory_source_key: str
    subcategory_name: str
    raw_category_source_key: str
    raw_subcategory_source_key: str | None
    matched_by_alias: bool
    general_fallback: bool


def _resolve_curriculum_placement(
    row: dict[str, Any],
    taxonomy: CurriculumTaxonomy,
    registry: ContentIdentityRegistry | None = None,
) -> tuple[CurriculumPlacement | None, str | None]:
    registry = registry or ContentIdentityRegistry()
    raw_category_name = _text(first_string(row, "categoryName", "category")) or ""
    raw_category_key = _text(
        first_string(
            row,
            "categorySourceKey",
            "category_source_key",
            "categoryId",
            "category_id",
        )
    ) or ""
    module, matched_by_alias = taxonomy.resolve(
        source_key=raw_category_key,
        source_name=raw_category_name,
    )
    if module is None:
        return None, "missing or unknown curriculum category"
    category_source_key = category_uuid(
        registry.taxonomy_authority,
        module.source_key,
    )

    raw_subcategory_name = _text(
        first_string(row, "subcategoryName", "subcategory")
    )
    raw_subcategory_key = _text(
        first_string(
            row,
            "subcategorySourceKey",
            "subcategory_source_key",
            "subcategoryId",
            "subcategory_id",
        )
    )
    general_fallback = raw_subcategory_name is None and raw_subcategory_key is None
    if general_fallback:
        subcategory_name = "General"
        raw_subcategory_external_id = "general"
    elif raw_subcategory_key is None:
        return None, "missing required curriculum subcategory source key"
    elif raw_subcategory_name is None:
        return None, "missing required curriculum subcategory name"
    else:
        subcategory_name = raw_subcategory_name
        raw_prefix = f"{module.source_key}:"
        raw_subcategory_external_id = (
<<<<<<< HEAD
            raw_subcategory_key.removeprefix(raw_prefix)
=======
            raw_subcategory_key[len(raw_prefix):]
            if raw_subcategory_key.startswith(raw_prefix)
            else raw_subcategory_key
>>>>>>> origin/main
        )
    subcategory_source_key = subcategory_uuid(
        category_source_key,
        raw_subcategory_external_id,
    )

    return (
        CurriculumPlacement(
            module=module,
            category_source_key=category_source_key,
            category_name=module.name,
            subcategory_source_key=subcategory_source_key,
            subcategory_name=subcategory_name,
            raw_category_source_key=raw_category_key,
            raw_subcategory_source_key=raw_subcategory_external_id,
            matched_by_alias=matched_by_alias,
            general_fallback=general_fallback,
        ),
        None,
    )


def _normalized_lookup(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value or "")
    without_marks = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return re.sub(r"[^a-z0-9]+", " ", without_marks.casefold()).strip()


def _validate_pack_id(value: str | None) -> str | None:
    if value is None:
        return None
    pack_id = value.strip()
    if not PACK_ID_PATTERN.fullmatch(pack_id):
        raise SystemExit(
            "--pack-id must be canonical snake_case starting with a letter "
            "and containing only lowercase letters, digits, and single underscores"
        )
    return pack_id


def _resolved_pack_label(pack_id: str | None, value: str | None) -> str | None:
    if value is not None:
        label = value.strip()
        if not label:
            raise SystemExit("--pack-label cannot be blank")
        if pack_id is None:
            raise SystemExit("--pack-label requires --pack-id")
        return label
    if pack_id is None:
        return None
    return " ".join(part.capitalize() for part in pack_id.split("_"))


def _exam_source_definitions(
    pack_id: str | None = None,
    pack_label: str | None = None,
) -> tuple[tuple[str, str], ...]:
    if pack_id in (None, "algiers"):
        return EXAM_SOURCE_DEFINITIONS
    label = pack_label or _resolved_pack_label(pack_id, None) or pack_id
    return (
        (f"externat_{pack_id}", f"Externat {label}"),
        (f"residanat_{pack_id}", f"Résidanat {label}"),
    )


def _exam_source_code(kind: str, pack_id: str | None = None) -> str:
    definitions = _exam_source_definitions(pack_id)
    index = 0 if kind == "externat" else 1
    return definitions[index][0]


def _derived_content_identity_registry(pack_id: str) -> ContentIdentityRegistry:
    return ContentIdentityRegistry(
        source_authority=f"icosion-legacy-{pack_id}",
        taxonomy_authority=f"icosion-curriculum-{pack_id}",
        collection_authority=f"icosion-legacy-{pack_id}",
    )


def _load_input_files(
    paths: list[Path],
) -> tuple[list[dict[str, Any]], list[InputFileResult], list[int]]:
    aggregate_rows: list[dict[str, Any]] = []
    results: list[InputFileResult] = []
    row_input_indexes: list[int] = []
    for input_index, path in enumerate(paths):
        if not path.exists():
            raise SystemExit(f"Input file not found: {path}")
        if not path.is_file():
            raise SystemExit(f"Input path is not a file: {path}")
        try:
            raw_bytes = path.read_bytes()
            decoded_text = raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise SystemExit(
                f"Input JSON is not valid UTF-8: {path} "
                f"(byte {error.start})"
            ) from error

        digest = hashlib.sha256(raw_bytes).hexdigest()
        if not decoded_text.strip():
            result = InputFileResult(
                path=path,
                sha256=digest,
                rows=0,
                status="skipped_empty",
                bytes=len(raw_bytes),
            )
            results.append(result)
            print(f"Skipping empty input file: {path}", file=sys.stderr)
            del raw_bytes, decoded_text
            continue

        try:
            decoded = json.loads(decoded_text)
        except json.JSONDecodeError as error:
            raise SystemExit(
                f"Malformed JSON in {path}: {error.msg} "
                f"(line {error.lineno}, column {error.colno})"
            ) from error

        rows = extract_question_rows(decoded)
        del decoded
        if not rows:
            result = InputFileResult(
                path=path,
                sha256=digest,
                rows=0,
                status="skipped_no_questions",
                bytes=len(raw_bytes),
            )
            results.append(result)
            print(
                f"Skipping structurally empty input file: {path}",
                file=sys.stderr,
            )
            del raw_bytes, decoded_text, rows
            continue

        aggregate_rows.extend(rows)
        row_input_indexes.extend([input_index] * len(rows))
        results.append(
            InputFileResult(
                path=path,
                sha256=digest,
                rows=len(rows),
                status="loaded",
                bytes=len(raw_bytes),
            )
        )
        del raw_bytes, decoded_text, rows
    return aggregate_rows, results, row_input_indexes


def _aggregate_input_hash(results: list[InputFileResult]) -> str:
    payload = [
        {
            "sha256": result.sha256,
            "rows": result.rows,
            "status": result.status,
        }
        for result in results
    ]
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _auto_curriculum_taxonomy(
    rows: list[dict[str, Any]],
    *,
    pack_id: str,
) -> tuple[CurriculumTaxonomy, dict[str, Any], bytes]:
    name_counts_by_source_key: dict[str, Counter[str]] = {}
    for index, row in enumerate(rows):
        raw_source_key = _text(
            first_string(
                row,
                "categorySourceKey",
                "category_source_key",
                "categoryId",
                "category_id",
            )
        )
        raw_name = _text(first_string(row, "categoryName", "category"))
        if raw_source_key is None or raw_name is None:
            continue
        source_key = canonical_component(raw_source_key)
        name = unicodedata.normalize("NFC", raw_name)
        name_counts_by_source_key.setdefault(source_key, Counter())[name] += 1

    if not name_counts_by_source_key:
        raise SystemExit(
            "Cannot auto-generate taxonomy: no rows contain both a category "
            "source ID and category name"
        )

    canonical_names: dict[str, str] = {}
    aliases_by_source_key: dict[str, tuple[str, ...]] = {}
    for source_key, counts in name_counts_by_source_key.items():
        ranked = sorted(
            counts.items(),
            key=lambda item: (
                -item[1],
                _normalized_lookup(item[0]),
                item[0].casefold(),
                item[0],
            ),
        )
        canonical_names[source_key] = ranked[0][0]
        aliases_by_source_key[source_key] = tuple(
            name for name, _ in ranked[1:]
        )

    ordered_pairs = sorted(
        canonical_names.items(),
        key=lambda item: (_normalized_lookup(item[1]), item[0]),
    )
    modules = {
        source_key: CurriculumModule(
            source_key=source_key,
            name=name,
            study_level=None,
            order_index=order_index,
        )
        for order_index, (source_key, name) in enumerate(ordered_pairs)
    }
    modules_by_name: dict[str, CurriculumModule] = {}
    normalized_owners: dict[str, list[CurriculumModule]] = {}
    for module in modules.values():
        owners = normalized_owners.setdefault(_normalized_lookup(module.name), [])
        if module not in owners:
            owners.append(module)
    for normalized_name, owners in normalized_owners.items():
        if len(owners) == 1:
            modules_by_name[normalized_name] = owners[0]

    decoded = {
        "version": 1,
        "description": f"Auto-generated curriculum taxonomy for pack {pack_id}.",
        "generalSubcategory": {
            "sourceKeySuffix": "general",
            "name": "General",
        },
        "modules": [
            {
                "sourceKey": module.source_key,
                "name": module.name,
                "studyLevel": None,
                "orderIndex": module.order_index,
            }
            for module in modules.values()
        ],
        "sourceLabelVariants": [
            {
                "sourceKey": module.source_key,
                "canonicalName": module.name,
                "aliases": list(aliases_by_source_key[module.source_key]),
            }
            for module in modules.values()
            if aliases_by_source_key[module.source_key]
        ],
    }
    variant_count = len(decoded["sourceLabelVariants"])
    if variant_count:
        print(
            f"Auto taxonomy retained source-label variants for "
            f"{variant_count} categor{'y' if variant_count == 1 else 'ies'} "
            f"in pack {pack_id}.",
            file=sys.stderr,
        )
    encoded = (
        json.dumps(decoded, ensure_ascii=False, indent=2) + "\n"
    ).encode("utf-8")
    return CurriculumTaxonomy(modules, modules_by_name), decoded, encoded


def _load_curriculum_taxonomy(path: Path) -> CurriculumTaxonomy:
    if not path.exists():
        raise SystemExit(f"Curriculum taxonomy not found: {path}")

    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    modules = raw.get("modules") if isinstance(raw, dict) else None
    if not isinstance(modules, list) or not modules:
        raise SystemExit(f"Curriculum taxonomy has no modules: {path}")

    by_source_key: dict[str, CurriculumModule] = {}
    normalized_owners: dict[str, list[CurriculumModule]] = {}
    for index, item in enumerate(modules):
        if not isinstance(item, dict):
            raise SystemExit(f"Invalid taxonomy module at index {index}")
        source_key = str(item.get("sourceKey") or "").strip()
        name = str(item.get("name") or "").strip()
        raw_study_level = item.get("studyLevel")
<<<<<<< HEAD
        if raw_study_level is None or isinstance(raw_study_level, bool):
=======
        if raw_study_level is None:
            study_level = None
        elif isinstance(raw_study_level, bool):
>>>>>>> origin/main
            study_level = None
        elif isinstance(raw_study_level, int):
            study_level = raw_study_level
        elif isinstance(raw_study_level, str) and re.fullmatch(
            r"[+-]?\d+",
            raw_study_level.strip(),
        ):
            study_level = int(raw_study_level)
        else:
            study_level = None
        order_index = int_value(item.get("orderIndex"))
        aliases = tuple(
            str(alias).strip()
            for alias in item.get("aliases", [])
            if str(alias).strip()
        )
        if (
            not source_key
            or not name
            or (raw_study_level is not None and study_level is None)
            or (study_level is not None and study_level < 1)
        ):
            raise SystemExit(
                f"Invalid taxonomy module at index {index}: "
                "sourceKey and name are required; studyLevel must be a "
                "positive integer or null when supplied"
            )
        if source_key in by_source_key:
            raise SystemExit(f"Duplicate taxonomy sourceKey: {source_key}")
        module = CurriculumModule(
            source_key=source_key,
            name=name,
            study_level=study_level,
            order_index=order_index if order_index is not None else index,
            aliases=aliases,
        )
        by_source_key[source_key] = module
        for candidate in (name, *aliases):
            normalized = _normalized_lookup(candidate)
            owners = normalized_owners.setdefault(normalized, [])
            if module not in owners:
                owners.append(module)

    by_name = {
        normalized: owners[0]
        for normalized, owners in normalized_owners.items()
        if len(owners) == 1
    }

    return CurriculumTaxonomy(by_source_key, by_name)


def _load_content_identity_registry(path: Path | None) -> ContentIdentityRegistry:
    if path is None:
        return ContentIdentityRegistry()
    if not path.exists():
        raise SystemExit(f"Content identity registry not found: {path}")
    try:
        decoded = json.loads(path.read_text(encoding="utf-8-sig"))
        return ContentIdentityRegistry.from_json(decoded)
    except (json.JSONDecodeError, ValueError) as error:
        raise SystemExit(f"Invalid content identity registry {path}: {error}") from error


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build an offline Flutter question seed database.",
    )
    parser.add_argument(
        "--input",
        "-i",
        action="append",
        required=True,
        metavar="PATH",
        help="Path to a JSON question file. Repeat in the required import order.",
    )
    parser.add_argument("--sqlite-out", "-o", required=True, help="Output .db path")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing output")
    parser.add_argument(
        "--imported-at",
        help=(
            "Fixed content timestamp (ISO-8601 UTC). Defaults to null unless "
            "SOURCE_DATE_EPOCH is set; never defaults to wall-clock time."
        ),
    )
    parser.add_argument(
        "--taxonomy",
        help=(
            "Curriculum taxonomy JSON, or 'auto' with --pack-id. Defaults to "
            "data/algiers/algiers_curriculum_taxonomy.json beside this script."
        ),
    )
    parser.add_argument(
        "--generated-taxonomy-out",
        help="Optional output path for the deterministic taxonomy produced by --taxonomy auto.",
    )
    parser.add_argument(
        "--identity-registry",
        help=(
            "Content identity registry JSON. Defaults to "
            "data/algiers/algiers_content_identity_registry.json beside this script when present."
        ),
    )
    parser.add_argument(
        "--explanation-profile",
        choices=EXPLANATION_PROFILE_CHOICES,
        default=EXPLANATION_PROFILE_FULL,
        help=(
            "Controls which explanation rows are included in questions.db. "
            "Defaults to full-explanation."
        ),
    )
    parser.add_argument(
        "--pack-id",
        help="Canonical snake_case university pack identifier.",
    )
    parser.add_argument(
        "--pack-label",
        help="Human-readable university pack label. Requires --pack-id.",
    )
    parser.add_argument(
        "--allow-missing-exam-occurrences",
        action="store_true",
        help=(
            "Import otherwise valid questions without exam occurrences and "
            "report them as quality/audit warnings."
        ),
    )
    parser.add_argument(
        "--duplicate-revision-policy",
        choices=DUPLICATE_REVISION_POLICIES,
        default="fail",
        help=(
            "How differing revisions of one question ID are handled across "
            "source order. Defaults to fail; later-input-wins keeps the last "
            "row in input order while same-file metadata moves still fail closed."
        ),
    )
    parser.add_argument(
        "--build-summary-out",
        default="build_summary.md",
        help="Build summary output path. Defaults to build_summary.md in the current directory.",
    )
    parser.add_argument(
        "--quality-report-out",
        default="data_quality_report.json",
        help=(
            "Data quality report output path. Defaults to "
            "data_quality_report.json in the current directory."
        ),
    )
    args = parser.parse_args()

    pack_id = _validate_pack_id(args.pack_id)
    pack_label = _resolved_pack_label(pack_id, args.pack_label)
    taxonomy_is_auto = args.taxonomy == "auto"
    if taxonomy_is_auto and pack_id is None:
        raise SystemExit("--taxonomy auto requires --pack-id")
    if args.generated_taxonomy_out and not taxonomy_is_auto:
        raise SystemExit("--generated-taxonomy-out requires --taxonomy auto")

    input_paths = [Path(value).resolve() for value in args.input]
    input_path = input_paths[0]
    out = Path(args.sqlite_out).resolve()
    build_summary_path = Path(args.build_summary_out).resolve()
    quality_report_path = Path(args.quality_report_out).resolve()
    generated_taxonomy_path = (
        Path(args.generated_taxonomy_out).resolve()
        if args.generated_taxonomy_out
        else None
    )
    # A unique compiler-owned staging path prevents a build from recursively
    # deleting an unrelated deterministic sibling such as
    # `.questions.db.staging`. Release builds gain a second, directory-level
    # atomic publication boundary in build_university_packs.py.
    staging_dir = out.parent / (
        f".{out.name}.staging-{os.getpid()}-{uuid.uuid4().hex}"
    )
    staged_db = staging_dir / out.name
    hash_path = out.parent / f"{out.name}.sha256"
    staged_hash_path = staging_dir / hash_path.name
    manifest_path = out.parent / f"{out.name}.manifest.json"
    staged_manifest_path = staging_dir / manifest_path.name
    staged_build_summary_path = staging_dir / "build_summary.md"
    staged_quality_report_path = staging_dir / "data_quality_report.json"
    staged_generated_taxonomy_path = staging_dir / "generated_taxonomy.json"

    publication_targets = [
        out,
        hash_path,
        manifest_path,
        build_summary_path,
        quality_report_path,
        *([generated_taxonomy_path] if generated_taxonomy_path is not None else []),
    ]
    if len(set(publication_targets)) != len(publication_targets):
        raise SystemExit("Compiler output paths must be distinct")
    input_target_conflicts = set(input_paths).intersection(publication_targets)
    if input_target_conflicts:
        conflict = sorted(str(path) for path in input_target_conflicts)[0]
        raise SystemExit(f"Compiler output would overwrite input file: {conflict}")

    if out.exists() and not args.overwrite:
        raise SystemExit(f"{out} already exists. Pass --overwrite to replace it.")

    rows, input_results, row_input_indexes = _load_input_files(input_paths)
    if not rows:
        raise SystemExit(
            f"No questions found across {len(input_paths)} input file(s)."
        )
    aggregate_input_hash = _aggregate_input_hash(input_results)

    default_identity_registry_path = (
        Path(__file__).resolve().parent / "data" / "algiers" / "algiers_content_identity_registry.json"
    )
    if args.identity_registry:
        identity_registry_path = Path(args.identity_registry).resolve()
        identity_registry = _load_content_identity_registry(identity_registry_path)
    elif pack_id not in (None, "algiers"):
        identity_registry_path = None
        assert pack_id is not None
        identity_registry = _derived_content_identity_registry(pack_id)
    else:
        identity_registry_path = (
            default_identity_registry_path
            if default_identity_registry_path.exists()
            else None
        )
        identity_registry = _load_content_identity_registry(identity_registry_path)

    canonical_row_indexes = _select_canonical_row_indexes(
        rows,
        registry=identity_registry,
        row_input_indexes=row_input_indexes,
        duplicate_revision_policy=args.duplicate_revision_policy,
    )
    canonical_rows = [rows[index] for index in canonical_row_indexes.values()]

    generated_taxonomy_bytes: bytes | None = None
    if taxonomy_is_auto:
        assert pack_id is not None
        taxonomy, _, generated_taxonomy_bytes = _auto_curriculum_taxonomy(
            canonical_rows,
            pack_id=pack_id,
        )
        taxonomy_hash = hashlib.sha256(generated_taxonomy_bytes).hexdigest()
        taxonomy_manifest = {
            "path": _manifest_path(generated_taxonomy_path)
            if generated_taxonomy_path is not None
            else None,
            "sha256": taxonomy_hash,
            "mode": "auto",
            "modules": len(taxonomy.modules_by_source_key),
        }
    else:
        taxonomy_path = (
            Path(args.taxonomy).resolve()
            if args.taxonomy
            else Path(__file__).resolve().parent
            / "data"
            / "algiers"
            / "algiers_curriculum_taxonomy.json"
        )
        taxonomy = _load_curriculum_taxonomy(taxonomy_path)
        taxonomy_hash = hashlib.sha256(taxonomy_path.read_bytes()).hexdigest()
        taxonomy_manifest = {
            "path": _manifest_path(taxonomy_path),
            "sha256": taxonomy_hash,
            "mode": "file",
            "modules": len(taxonomy.modules_by_source_key),
        }

    # Only the selected canonical payloads define content. The complete row
    # stream is retained below for source-quiz provenance memberships.
    quarantine_plan = _build_quarantine_plan(
        canonical_rows,
        taxonomy,
        identity_registry,
        pack_id=pack_id,
        allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
    )
    quality = _analyze_source_quality(
        canonical_rows,
        taxonomy,
        identity_registry,
        quarantine_plan=quarantine_plan,
        pack_id=pack_id,
        allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
    )
    errors, warnings = validate_rows(canonical_rows, identity_registry)
    if errors:
        print("\n=== INGESTION ERRORS DETECTED (BUILD FAILED) ===")
        for error in errors[:20]:
            print(f"ERROR: {error}")
        if len(errors) > 20:
            print(f"... and {len(errors) - 20} more errors.")
        raise SystemExit(f"Build cancelled due to {len(errors)} validation errors.")

    if warnings:
        print(f"\n=== {len(warnings)} WARNINGS DETECTED ===")
        for warning in warnings[:10]:
            print(f"WARNING: {warning}")
        if len(warnings) > 10:
            print(f"... and {len(warnings) - 10} more warnings.")

    identity_preflight = _validate_identity_preflight(
        rows,
        taxonomy=taxonomy,
        registry=identity_registry,
        quarantine_plan=quarantine_plan,
        explanation_profile=args.explanation_profile,
        row_input_indexes=row_input_indexes,
        input_paths=input_paths,
        duplicate_revision_policy=args.duplicate_revision_policy,
        canonical_row_indexes=canonical_row_indexes,
        pack_id=pack_id,
        allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
    )
    duplicate_revision_resolution = (
        identity_preflight.duplicate_revision_resolution_json(
            args.duplicate_revision_policy
        )
    )
    duplicate_revision_quality = (
        identity_preflight.duplicate_revision_resolution_json(
            args.duplicate_revision_policy,
            include_all_overrides=True,
        )
    )

    content_timestamp = _deterministic_content_timestamp(args.imported_at)
<<<<<<< HEAD
    generated_at = content_timestamp or datetime.now(UTC).isoformat().replace(
=======
    generated_at = content_timestamp or datetime.now(timezone.utc).isoformat().replace(
>>>>>>> origin/main
        "+00:00", "Z"
    )

    out.parent.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=False)
    if generated_taxonomy_bytes is not None and generated_taxonomy_path is not None:
        staged_generated_taxonomy_path.write_bytes(generated_taxonomy_bytes)

    summary: Summary | None = None
    type_counts: dict[str, int] = {}
    category_counts: dict[str, int] = {}
    exam_source_counts: dict[str, int] = {}
    audit = BuildAuditResult()
    failed_message: str | None = None

    conn = sqlite3.connect(staged_db)
    try:
        _configure_sqlite(conn)
        _create_schema(conn, create_indexes=False)
        conn.execute("BEGIN")
        (
            summary,
            type_counts,
            category_counts,
            exam_source_counts,
            import_notes,
        ) = _import_rows(
            conn,
            rows,
            imported_at=content_timestamp,
            taxonomy=taxonomy,
            identity_registry=identity_registry,
            quarantine_plan=quarantine_plan,
            explanation_profile=args.explanation_profile,
            pack_id=pack_id,
            pack_label=pack_label,
            allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
            canonical_row_indexes=identity_preflight.canonical_row_indexes,
        )
        _create_indexes(conn)
        _classify_import_notes(import_notes, quality, warnings)
        audit = _audit_database(
            conn,
            pack_id=pack_id,
            allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
        )
        if audit.errors:
            conn.rollback()
            failed_message = (
                f"Build cancelled due to {len(audit.errors)} critical audit errors."
            )
        else:
            conn.commit()
            conn.execute(f"PRAGMA user_version = {APP_SCHEMA_VERSION}")
            conn.execute("ANALYZE")
            conn.execute("VACUUM")
    finally:
        conn.close()

    if failed_message is not None:
        _generate_build_report(
            input_path=input_path,
            output_db=out,
            metrics_db=staged_db,
            db_hash=None,
            imported_at=generated_at,
            summary=summary or Summary(source_rows=len(rows), content_version=0),
            quality=quality,
            warnings=warnings,
            type_counts=type_counts,
            category_counts=category_counts,
            exam_source_counts=exam_source_counts,
            audit=audit,
            report_path=staged_build_summary_path,
            quality_report_path=staged_quality_report_path,
            explanation_profile=args.explanation_profile,
            build_failed=True,
            input_files=input_results,
            pack_id=pack_id,
            pack_label=pack_label,
            taxonomy_manifest=taxonomy_manifest,
            allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
            duplicate_revision_resolution=duplicate_revision_quality,
        )
        _remove_staging_dir(staging_dir)
        print("\n=== BUILD AUDIT FAILED ===")
        for error in audit.errors[:20]:
            print(f"ERROR: {error}")
        if len(audit.errors) > 20:
            print(f"... and {len(audit.errors) - 20} more errors.")
        raise SystemExit(failed_message)

    # Pre-calculate SHA-256 of the created database
    db_hash = _sha256_file(staged_db)
    db_size = staged_db.stat().st_size
    schema_fingerprint = _schema_fingerprint(staged_db)
    _atomic_write_text(staged_hash_path, db_hash)
    identity_registry_hash = (
        hashlib.sha256(identity_registry_path.read_bytes()).hexdigest()
        if identity_registry_path is not None
        else None
    )
    occurrence_status_counts = _occurrence_status_counts(staged_db)
    input_summary = {
        "path": (
            _manifest_path(input_results[0].path)
            if len(input_results) == 1
            else "<multiple>"
        ),
        "sha256": (
            input_results[0].sha256
            if len(input_results) == 1
            else aggregate_input_hash
        ),
        "rows": len(rows),
        "fileCount": len(input_results),
        "aggregateSha256": aggregate_input_hash,
    }
    exam_source_definitions = _exam_source_definitions(pack_id, pack_label)
    manifest = {
        "manifestVersion": MANIFEST_VERSION,
        "contentSchemaVersion": APP_SCHEMA_VERSION,
        "compilerVersion": COMPILER_VERSION,
        "examParserVersion": EXAM_OCCURRENCE_PARSER_VERSION,
        "input": input_summary,
        "inputs": [result.to_manifest() for result in input_results],
        "duplicateRevisionResolution": duplicate_revision_resolution,
        "taxonomy": taxonomy_manifest,
        "identity": {
            **identity_registry.to_manifest(),
            "registry": {
                "path": _manifest_path(identity_registry_path)
                if identity_registry_path is not None
                else None,
                "sha256": identity_registry_hash,
            },
        },
        "database": {
            "path": _manifest_path(out),
            "sha256": db_hash,
            "bytes": db_size,
        },
        "schema": {
            "algorithm": SCHEMA_FINGERPRINT_ALGORITHM,
            "fingerprint": schema_fingerprint,
        },
        "explanationProfile": args.explanation_profile,
        "allowMissingExamOccurrences": args.allow_missing_exam_occurrences,
        "examSources": [
            {"code": code, "label": label}
            for code, label in exam_source_definitions
        ],
        "reports": {
            "buildSummary": _manifest_path(build_summary_path),
            "dataQuality": _manifest_path(quality_report_path),
        },
        "quality": {
            "importedQuestions": summary.questions,
            "quarantinedQuestions": summary.quarantined_rows,
            "duplicateQuestionMemberships": identity_preflight.duplicate_memberships,
            "duplicateRevisionCandidates": (
                identity_preflight.duplicate_revision_candidates
            ),
            "clinicalCaseDuplicateMemberships": (
                identity_preflight.clinical_case_duplicate_memberships
            ),
            "partialExamOccurrences": occurrence_status_counts.get("partial", 0),
            "manualReviewOccurrences": occurrence_status_counts.get(
                "manual_review", 0
            ),
            "multiSourceQuestions": occurrence_status_counts.get(
                "multi_source_questions", 0
            ),
            "questionsWithoutExamOccurrences": occurrence_status_counts.get(
                "questions_without_occurrences", 0
            ),
        },
        "generatedAt": generated_at,
    }
    if pack_id is not None:
        manifest["pack"] = {"id": pack_id, "label": pack_label}
    _atomic_write_text(
        staged_manifest_path,
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )

    # Generate the build summary report file
    _generate_build_report(
        input_path=input_path,
        output_db=out,
        metrics_db=staged_db,
        db_hash=db_hash,
        imported_at=generated_at,
        summary=summary,
        quality=quality,
        warnings=warnings,
        type_counts=type_counts,
        category_counts=category_counts,
        exam_source_counts=exam_source_counts,
        audit=audit,
        report_path=staged_build_summary_path,
        quality_report_path=staged_quality_report_path,
        explanation_profile=args.explanation_profile,
        build_failed=False,
        input_files=input_results,
        pack_id=pack_id,
        pack_label=pack_label,
        taxonomy_manifest=taxonomy_manifest,
        allow_missing_exam_occurrences=args.allow_missing_exam_occurrences,
        duplicate_revision_resolution=duplicate_revision_quality,
    )

    published_outputs = [
        (staged_db, out),
        (staged_hash_path, hash_path),
        (staged_manifest_path, manifest_path),
        (staged_build_summary_path, build_summary_path),
        (staged_quality_report_path, quality_report_path),
    ]
    if generated_taxonomy_path is not None:
        published_outputs.append(
            (staged_generated_taxonomy_path, generated_taxonomy_path)
        )
    _publish_staged_outputs(tuple(published_outputs))
    _remove_staging_dir(staging_dir)
    print(f"\nComputed SHA-256 hash: {db_hash} -> {hash_path.name}")
    print(f"Wrote seed manifest: {manifest_path.name}")

    result = {
        "input": (
            str(input_path)
            if len(input_paths) == 1
            else [str(path) for path in input_paths]
        ),
        "sqlite": str(out),
        "hash": db_hash,
        "generatedAt": generated_at,
        "explanationProfile": args.explanation_profile,
        **summary.to_json(),
    }
    if pack_id is not None:
        result["pack"] = {"id": pack_id, "label": pack_label}
    print(json.dumps(result, ensure_ascii=False, indent=2))


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(f"{path.name}.tmp")
    temp_path.write_text(content, encoding="utf-8")
    temp_path.replace(path)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _remove_staging_dir(path: Path) -> None:
    if path.exists():
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()


def _publish_staged_outputs(outputs: tuple[tuple[Path, Path], ...]) -> None:
    for staged, final in outputs:
        if not staged.exists():
            raise FileNotFoundError(f"Missing staged output: {staged}")
    for staged, final in outputs:
        final.parent.mkdir(parents=True, exist_ok=True)
        staged.replace(final)


def _deterministic_content_timestamp(explicit: str | None) -> str | None:
    if explicit is not None:
        value = explicit.strip()
        if not value:
            raise SystemExit("--imported-at cannot be empty")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise SystemExit(
                "--imported-at must be a valid ISO-8601 timestamp with a timezone"
            ) from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise SystemExit(
                "--imported-at must include a timezone (for example, Z or +01:00)"
            )
<<<<<<< HEAD
        return parsed.astimezone(UTC).isoformat().replace("+00:00", "Z")
=======
        return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
>>>>>>> origin/main
    epoch = os.environ.get("SOURCE_DATE_EPOCH")
    if epoch is None:
        return None
    try:
        seconds = int(epoch)
    except ValueError as error:
        raise SystemExit("SOURCE_DATE_EPOCH must be an integer Unix timestamp") from error
<<<<<<< HEAD
    return datetime.fromtimestamp(seconds, UTC).isoformat().replace(
=======
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace(
>>>>>>> origin/main
        "+00:00", "Z"
    )


def _manifest_path(path: Path) -> str:
    normalized = path.resolve()
    if "assets" in normalized.parts:
        assets_index = normalized.parts.index("assets")
        return Path(*normalized.parts[assets_index:]).as_posix()
    script_root = Path(__file__).resolve().parent
    workspace_root = script_root.parent.parent
    for root in (script_root, workspace_root):
        try:
            return normalized.relative_to(root).as_posix()
        except ValueError:
            continue
    return normalized.name


def _schema_fingerprint(path: Path) -> str:
    contract = _schema_contract(path)
    encoded = json.dumps(contract, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _include_option_explanations(explanation_profile: str) -> bool:
    _validate_explanation_profile(explanation_profile)
    return explanation_profile not in {
        EXPLANATION_PROFILE_WITHOUT_OPTION,
        EXPLANATION_PROFILE_WITHOUT_ALL,
    }


def _include_question_explanations(explanation_profile: str) -> bool:
    _validate_explanation_profile(explanation_profile)
    return explanation_profile not in {
        EXPLANATION_PROFILE_WITHOUT_QUESTION,
        EXPLANATION_PROFILE_WITHOUT_ALL,
    }


def _validate_explanation_profile(explanation_profile: str) -> None:
    if explanation_profile not in EXPLANATION_PROFILE_CHOICES:
        choices = ", ".join(EXPLANATION_PROFILE_CHOICES)
        raise ValueError(
            f"Invalid explanation profile {explanation_profile!r}; expected one of: {choices}"
        )


def _schema_contract(path: Path) -> list[dict[str, str]]:
    conn = sqlite3.connect(path)
    try:
        rows = conn.execute(
            """
            SELECT type, name, tbl_name, sql
            FROM sqlite_master
            WHERE type IN ('table', 'index', 'trigger', 'view')
              AND name NOT LIKE 'sqlite_%'
            ORDER BY type, name
            """
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            "name": str(name),
            "sql": _normalize_schema_sql(sql),
            "table": str(table_name),
            "type": str(entry_type),
        }
        for entry_type, name, table_name, sql in rows
    ]


def _normalize_schema_sql(sql: object) -> str:
    return re.sub(r"\s+", " ", str(sql or "")).strip()


def _occurrence_status_counts(path: Path) -> dict[str, int]:
    conn = sqlite3.connect(path)
    try:
        result = {
            str(status): int(count)
            for status, count in conn.execute(
                """
                SELECT normalization_status, count(*)
                FROM question_exam_occurrences
                GROUP BY normalization_status
                """
            )
        }
        result["multi_source_questions"] = _scalar_int(
            conn,
            """
            SELECT count(*)
            FROM (
              SELECT question_id
              FROM question_exam_occurrences
              GROUP BY question_id
              HAVING count(DISTINCT source_code) > 1
            )
            """,
        )
        result["questions_without_occurrences"] = _scalar_int(
            conn,
            """
            SELECT count(*)
            FROM questions q
            WHERE NOT EXISTS (
              SELECT 1 FROM question_exam_occurrences o
              WHERE o.question_id = q.id
            )
            """,
        )
        return result
    finally:
        conn.close()


def _generate_build_report(
    input_path: Path,
    output_db: Path,
    metrics_db: Path | None,
    db_hash: str | None,
    imported_at: str,
    summary: Summary,
    quality: SourceQualityReport,
    warnings: list[str],
    type_counts: dict[str, int],
    category_counts: dict[str, int],
    exam_source_counts: dict[str, int],
    audit: BuildAuditResult | None = None,
    report_path: Path = Path("build_summary.md"),
    quality_report_path: Path = Path("data_quality_report.json"),
    explanation_profile: str = EXPLANATION_PROFILE_FULL,
    build_failed: bool = False,
    input_files: list[InputFileResult] | None = None,
    pack_id: str | None = None,
    pack_label: str | None = None,
    taxonomy_manifest: dict[str, Any] | None = None,
    allow_missing_exam_occurrences: bool = False,
    duplicate_revision_resolution: dict[str, Any] | None = None,
) -> None:
    warning_counts = _group_warnings(warnings)
    audit = audit or BuildAuditResult()
    report_metrics = (
        {}
        if build_failed
        else _load_build_report_metrics(metrics_db or output_db)
    )
    input_files = input_files or []
    input_display = (
        ", ".join(result.path.name for result in input_files)
        if input_files
        else input_path.name
    )
    report_lines = [
        "# Ingestion Pipeline Build Summary",
        "",
        f"**Date:** {imported_at}",
        f"**Input File(s):** `{input_display}`",
        f"**Output Database:** `{output_db.name}`",
        f"**Database SHA-256:** `{db_hash or 'not generated'}`",
        f"**Explanation Profile:** `{explanation_profile}`",
        f"**Allow Missing Exam Occurrences:** `{str(allow_missing_exam_occurrences).lower()}`",
        f"**Duplicate Revision Policy:** `{(duplicate_revision_resolution or {}).get('policy', 'fail')}`",
        f"**Build Status:** {'FAILED' if build_failed else 'PASSED'}",
        "",
    ]
    if pack_id is not None:
        report_lines.extend(
            [f"**Pack:** `{pack_id}` ({pack_label})", ""]
        )
    if taxonomy_manifest is not None:
        report_lines.extend(
            [
                f"**Taxonomy Mode:** `{taxonomy_manifest.get('mode', 'file')}`",
                f"**Taxonomy SHA-256:** `{taxonomy_manifest.get('sha256')}`",
                "",
            ]
        )
    if input_files:
        report_lines.extend(
            [
                "## Input Files",
                "",
                "| File | Status | Rows | SHA-256 |",
                "| :--- | :--- | ---: | :--- |",
                *[
                    f"| `{result.path.name}` | {result.status} | {result.rows} | `{result.sha256}` |"
                    for result in input_files
                ],
                "",
            ]
        )
    report_lines.extend(
        [
            "## Ingestion Metrics",
            "",
            "| Metric | Count |",
            "| :--- | :--- |",
            f"| Source Rows | {summary.source_rows} |",
            f"| Duplicate Rows (Skipped) | {summary.duplicate_rows} |",
            f"| Quarantined Critical Rows (Skipped) | {summary.quarantined_rows} |",
            f"| Questions Imported | {summary.questions} |",
            f"| Categories Created | {summary.categories} |",
            f"| Subcategories Created | {summary.subcategories} |",
            f"| Options Created | {summary.options} |",
            f"| Clinical Cases | {summary.clinical_cases} |",
            f"| SAQ / QROC Accepted-Answer Rows | {summary.saq_answers} |",
            f"| Tags Linked | {summary.tags} |",
            f"| Exam Occurrences | {summary.exam_occurrences} |",
            f"| Media Rows | {summary.media} |",
            "",
            "## Audit Gate",
            "",
            "| Severity | Count |",
            "| :--- | :--- |",
            f"| Critical errors | {len(audit.errors)} |",
            f"| Audit warnings | {len(audit.warnings)} |",
            "",
        ]
    )

    _append_quality_section(report_lines, quality)

    report_lines.extend([
        "## Breakdown by Question Type",
        "",
        "| Type | Count |",
        "| :--- | :--- |",
    ])

    for q_type, count in sorted(type_counts.items()):
        report_lines.append(f"| {q_type} | {count} |")

    report_lines.extend([
        "",
        "## Breakdown by Exam Source",
        "",
        "| Source | Count |",
        "| :--- | :--- |",
    ])

    for source_label, count in sorted(
        exam_source_counts.items(),
        key=lambda x: (x[0] == "Unknown", x[0]),
    ):
        report_lines.append(f"| {source_label} | {count} |")

    report_lines.extend([
        "",
        "## Builder Filter Readiness",
        "",
        "| Metric | Count |",
        "| :--- | :--- |",
        f"| Missing exam source | {report_metrics.get('missing_source', 0)} |",
        f"| Missing year | {report_metrics.get('missing_year', 0)} |",
        f"| Standalone questions | {report_metrics.get('standalone', 0)} |",
        f"| Clinical case questions | {report_metrics.get('clinical_case', 0)} |",
        f"| Questions with multiple exam years | {report_metrics.get('multiple_exam_years', 0)} |",
        f"| Self-graded QROC questions | {report_metrics.get('self_graded_qroc', 0)} |",
        f"| Occurrences with invalid years | {report_metrics.get('invalid_occurrence_years', 0)} |",
        "",
        "## Breakdown by Year Range",
        "",
        "| Year range | Count |",
        "| :--- | :--- |",
    ])

    year_range_counts = report_metrics.get("year_ranges", {})
    if isinstance(year_range_counts, dict) and year_range_counts:
        for label, count in year_range_counts.items():
            report_lines.append(f"| {label} | {count} |")
    else:
        report_lines.append("| n/a | 0 |")

    report_lines.extend([
        "",
        "## Breakdown by Category",
        "",
        "| Category | Count |",
        "| :--- | :--- |",
    ])

    for cat_name, count in sorted(category_counts.items(), key=lambda x: x[1], reverse=True):
        report_lines.append(f"| {cat_name} | {count} |")

    report_lines.extend([
        "",
        "## Actionable Validation Warnings",
        "",
        f"Total warnings: **{len(warnings)}**",
        "",
    ])

    if warning_counts:
        report_lines.extend([
            "| Category | Count |",
            "| :--- | :--- |",
        ])
        for category, count in warning_counts.most_common():
            report_lines.append(f"| {category} | {count} |")
        report_lines.append("")

    if warnings:
        report_lines.append("<details>")
        report_lines.append("<summary>Click to view warning samples</summary>")
        report_lines.append("")
        for warning in warnings:
            report_lines.append(f"* {warning}")
        report_lines.append("")
        report_lines.append("</details>")
    else:
        report_lines.append("*No warnings detected.*")

    if audit.errors:
        report_lines.extend([
            "",
            "## Critical Audit Errors",
            "",
        ])
        for error in audit.errors:
            report_lines.append(f"* {error}")

    if audit.warnings:
        report_lines.extend([
            "",
            "## Audit Warnings",
            "",
        ])
        for warning in audit.warnings:
            report_lines.append(f"* {warning}")

    report_path.write_text("\n".join(report_lines), encoding="utf-8")
    print(f"Generated build summary report at {report_path.name}")
    _generate_quality_report(
        input_path=input_path,
        output_db=output_db,
        imported_at=imported_at,
        summary=summary,
        quality=quality,
        warnings=warnings,
        audit=audit,
        report_path=quality_report_path,
        explanation_profile=explanation_profile,
        build_failed=build_failed,
        input_files=input_files,
        pack_id=pack_id,
        pack_label=pack_label,
        taxonomy_manifest=taxonomy_manifest,
        allow_missing_exam_occurrences=allow_missing_exam_occurrences,
        duplicate_revision_resolution=duplicate_revision_resolution,
    )


def _generate_quality_report(
    *,
    input_path: Path,
    output_db: Path,
    imported_at: str,
    summary: Summary,
    quality: SourceQualityReport,
    warnings: list[str],
    audit: BuildAuditResult,
    report_path: Path,
    explanation_profile: str,
    build_failed: bool,
    input_files: list[InputFileResult],
    pack_id: str | None,
    pack_label: str | None,
    taxonomy_manifest: dict[str, Any] | None,
    allow_missing_exam_occurrences: bool,
    duplicate_revision_resolution: dict[str, Any] | None,
) -> None:
    report = {
        "formatVersion": 1,
        "generatedAt": imported_at,
        "buildStatus": "failed" if build_failed else "passed",
        "inputFile": input_path.name,
        "inputs": [result.to_manifest() for result in input_files],
        "outputDatabase": output_db.name,
        "explanationProfile": explanation_profile,
        "allowMissingExamOccurrences": allow_missing_exam_occurrences,
        "duplicateRevisionResolution": duplicate_revision_resolution
        or {
            "policy": "fail",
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
        "taxonomy": taxonomy_manifest,
        "summary": summary.to_json(),
        **quality.to_json(),
        "representativeSamples": quality.samples,
        "quarantineRecords": quality.quarantine_records,
        "actionableWarnings": warnings,
        "audit": {
            "errors": audit.errors,
            "warnings": audit.warnings,
        },
    }
    if pack_id is not None:
        report["pack"] = {"id": pack_id, "label": pack_label}
    _atomic_write_text(
        report_path,
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
    )
    print(f"Generated data quality report at {report_path.name}")


def _append_quality_section(
    report_lines: list[str],
    quality: SourceQualityReport,
) -> None:
    report_lines.extend([
        "## Source Data Handling",
        "",
        "Observations and deterministic transformations are not counted as "
        "warnings. Quarantined rows are excluded because they cannot be "
        "graded safely without inventing medical content.",
        "",
    ])
    for title, bucket_name, counter in (
        ("Informational Observations", "observations", quality.observations),
        ("Deterministic Transformations", "transformations", quality.transformations),
        ("Quarantined Defects", "quarantines", quality.quarantines),
    ):
        report_lines.extend([
            f"### {title}",
            "",
            "| Category | Count |",
            "| :--- | :--- |",
        ])
        if counter:
            for category, count in counter.most_common():
                report_lines.append(f"| {category} | {count} |")
        else:
            report_lines.append("| None | 0 |")
        report_lines.append("")

        sample_lines: list[str] = []
        for category in counter:
            samples = quality.samples.get(f"{bucket_name}:{category}", [])
            for sample in samples:
                sample_lines.append(f"* **{category}:** {sample}")
        if sample_lines:
            report_lines.extend([
                "<details>",
                "<summary>Representative samples</summary>",
                "",
                *sample_lines,
                "",
                "</details>",
                "",
            ])


def _load_build_report_metrics(output_db: Path) -> dict[str, Any]:
    if not output_db.exists():
        return {}

    conn = sqlite3.connect(output_db)
    try:
        rows = conn.execute(
            """
            SELECT
              CASE
                WHEN latest_exam_year IS NULL THEN 'Missing year'
                ELSE CAST((latest_exam_year / 10) * 10 AS INTEGER) || '-' ||
                     CAST(((latest_exam_year / 10) * 10) + 9 AS INTEGER)
              END AS year_range,
              count(*) AS question_count
            FROM questions
            GROUP BY year_range
            ORDER BY year_range = 'Missing year', year_range DESC
            """
        ).fetchall()
        return {
            "missing_source": _scalar_int(
                conn,
                """
                SELECT count(*) FROM questions q
                WHERE NOT EXISTS (
                  SELECT 1 FROM question_exam_occurrences o
                  WHERE o.question_id = q.id
                )
                """,
            ),
            "missing_year": _scalar_int(
                conn,
                "SELECT count(*) FROM questions WHERE latest_exam_year IS NULL",
            ),
            "standalone": _scalar_int(
                conn,
                "SELECT count(*) FROM questions WHERE clinical_case_id IS NULL",
            ),
            "clinical_case": _scalar_int(
                conn,
                "SELECT count(*) FROM questions WHERE clinical_case_id IS NOT NULL",
            ),
            "multiple_exam_years": _scalar_int(
                conn,
                """
                SELECT count(*)
                FROM (
                  SELECT question_id
                  FROM question_exam_occurrences
                  WHERE exam_year IS NOT NULL
                  GROUP BY question_id
                  HAVING count(DISTINCT exam_year) > 1
                )
                """,
            ),
            "self_graded_qroc": _scalar_int(
                conn,
                """
                SELECT count(*)
                FROM questions q
                WHERE q.response_type = 'saq'
                  AND NOT EXISTS (
                    SELECT 1 FROM saq_answers s WHERE s.question_id = q.id
                  )
                """,
            ),
            "invalid_occurrence_years": _scalar_int(
                conn,
                """
                SELECT count(*)
                FROM question_exam_occurrences
                WHERE normalization_status = 'manual_review'
                """,
            ),
            "year_ranges": {
                str(label): int(count)
                for label, count in rows
            },
        }
    finally:
        conn.close()


def _group_warnings(warnings: list[str]) -> Counter[str]:
    return Counter(_warning_category(warning) for warning in warnings)


def _warning_category(warning: str) -> str:
    text = warning.lower()
    if "duplicate" in text:
        return "Duplicate source keys"
    if "missing question text" in text or "short question text" in text:
        return "Question text quality"
    if "html-like" in text:
        return "HTML-like text"
    if "question type" in text:
        return "Question type"
    if "multiple choice" in text or "option" in text:
        return "Choice/options"
    if "combination" in text:
        return "Combination choices"
    if "qroc" in text:
        return "QROC answer keys"
    if "category" in text or "subcategory" in text:
        return "Category metadata"
    return "Other"


def _classify_import_notes(
    notes: list[str],
    quality: SourceQualityReport,
    warnings: list[str],
) -> None:
    for note in notes:
        if note.startswith("Question type: reclassified"):
            continue
        elif note.startswith("Exam year:"):
            quality.record(
                "transformations",
                "Question latest year aligned to normalized occurrences",
                note,
            )
        elif note.startswith("Category metadata: inferred"):
            continue
        else:
            warnings.append(note)


# ─── SQLite setup ─────────────────────────────────────────────────────────────

def _configure_sqlite(conn: sqlite3.Connection) -> None:
    """Use one fixed SQLite configuration for reproducible staged builds."""
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = OFF")
    conn.execute("PRAGMA synchronous = OFF")
    conn.execute("PRAGMA temp_store = MEMORY")
    conn.execute("PRAGMA page_size = 4096")
    conn.execute("PRAGMA auto_vacuum = NONE")


def _create_schema(
    conn: sqlite3.Connection,
    *,
    create_indexes: bool = True,
) -> None:
    """Create the content tables matching ContentDatabase in content_database.dart."""
    statements = [
        """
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
        """,
        """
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
        """,
        """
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
        """,
        """
        CREATE TABLE exam_sources (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          code TEXT UNIQUE NOT NULL,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE exam_families (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          numbered INTEGER NOT NULL DEFAULT 0,
          order_index INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE exam_session_kinds (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE TABLE exam_institutions (
          code TEXT PRIMARY KEY,
          label TEXT NOT NULL,
          order_index INTEGER NOT NULL DEFAULT 0
        )
        """,
        """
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
        """,
        """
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
        """,
        """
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
        """,
        """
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
        """,
        """
        CREATE TABLE explanations (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          text TEXT NOT NULL,
          language TEXT,
          format TEXT NOT NULL DEFAULT 'markdown'
        )
        """,
        """
        CREATE TABLE option_explanations (
          option_id INTEGER NOT NULL,
          explanation_id INTEGER NOT NULL,
          position INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (option_id, explanation_id),
          FOREIGN KEY (option_id) REFERENCES question_options(id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
        """,
        """
        CREATE TABLE question_explanations (
          question_id INTEGER NOT NULL,
          explanation_id INTEGER NOT NULL,
          position INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY (question_id, explanation_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id)
        )
        """,
        """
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
        """,
        """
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
        """,
        """
        CREATE TABLE question_tags (
          question_id INTEGER NOT NULL,
          tag_id INTEGER NOT NULL,
          position INTEGER,
          PRIMARY KEY (question_id, tag_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (tag_id) REFERENCES tags(id)
        )
        """,
        """
        CREATE TABLE category_tags (
          category_id INTEGER NOT NULL,
          tag_id INTEGER NOT NULL,
          position INTEGER,
          PRIMARY KEY (category_id, tag_id),
          FOREIGN KEY (category_id) REFERENCES categories(id),
          FOREIGN KEY (tag_id) REFERENCES tags(id)
        )
        """,
        """
        CREATE TABLE subcategory_sources (
          subcategory_id INTEGER NOT NULL,
          source_name TEXT NOT NULL,
          PRIMARY KEY (subcategory_id, source_name),
          FOREIGN KEY (subcategory_id) REFERENCES subcategories(id)
        )
        """,
        """
        CREATE TABLE saq_answers (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          question_id INTEGER NOT NULL,
          expected_answer TEXT NOT NULL,
          is_case_sensitive INTEGER NOT NULL DEFAULT 0,
          grading_mode TEXT NOT NULL DEFAULT 'accepted_answer'
            CHECK (grading_mode = 'accepted_answer'),
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
        """,
        """
        CREATE TABLE media (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          filename TEXT NOT NULL,
          url TEXT,
          type TEXT,
          description TEXT,
          original_value TEXT
        )
        """,
        """
        CREATE TABLE question_media (
          question_id INTEGER NOT NULL,
          media_id INTEGER NOT NULL,
          PRIMARY KEY (question_id, media_id),
          FOREIGN KEY (question_id) REFERENCES questions(id),
          FOREIGN KEY (media_id) REFERENCES media(id)
        )
        """,
        """
        CREATE TABLE explanation_media (
          explanation_id INTEGER NOT NULL,
          media_id INTEGER NOT NULL,
          PRIMARY KEY (explanation_id, media_id),
          FOREIGN KEY (explanation_id) REFERENCES explanations(id),
          FOREIGN KEY (media_id) REFERENCES media(id)
        )
        """,
        """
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
        """,
        """
        CREATE TABLE imported_question_stats (
          question_id INTEGER PRIMARY KEY,
          correct_rate INTEGER,
          error_rate INTEGER,
          raw_json TEXT,
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
        """,
        """
        CREATE TABLE imported_option_stats (
          question_id INTEGER NOT NULL,
          option_label TEXT NOT NULL,
          selected_percentage INTEGER,
          raw_json TEXT,
          PRIMARY KEY (question_id, option_label),
          FOREIGN KEY (question_id) REFERENCES questions(id)
        )
        """,
        """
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
        """,
        """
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
        """,
        """
        CREATE VIRTUAL TABLE questions_fts USING fts5(
          question_id UNINDEXED,
          text
        )
        """,
    ]
    for stmt in statements:
        conn.execute(stmt)

    if create_indexes:
        _create_indexes(conn)


def _create_indexes(conn: sqlite3.Connection) -> None:
    indexes = [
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
    ]
    for stmt in indexes:
        conn.execute(stmt)


# ─── Import logic ─────────────────────────────────────────────────────────────

def validate_rows(
    rows: list[dict[str, Any]],
    registry: ContentIdentityRegistry | None = None,
) -> tuple[list[str], list[str]]:
    registry = registry or ContentIdentityRegistry()
    errors = []
    warnings = []
    seen_ids = set()

    for idx, row in enumerate(rows):
        try:
            source_key = _question_source_key(row, idx, registry)
        except ValueError as error:
            errors.append(f"Row {idx}: {error}")
            continue
        q_label = f"Row {idx} (ID: {source_key})"

        if source_key in seen_ids:
            continue
        seen_ids.add(source_key)

        raw_text = first_string(row, "text", "Text", "question")
        question_text = clean_to_pure_text(_text(raw_text)) or ""
        raw_type = first_string(row, "type", "Type")
        answer = _normalized_answer_contract(row)
        if _quarantine_reason(
            question_type=answer.response_type,
            question_text=question_text,
            options=list(answer.options),
            correct=set(answer.correct_option_labels),
            hints=list(answer.combination_choices),
            saq_answers=set(answer.saq_answers),
        ) is not None:
            continue

        if len(question_text) < 5:
            warnings.append(
                f"{q_label}: Extremely short question text "
                f"(length: {len(question_text)})."
            )
        if not raw_type:
            warnings.append(f"{q_label}: Missing question type.")
        elif answer.response_type is None:
            warnings.append(
                f"{q_label}: Invalid question type '{raw_type}' "
                "(no canonical response type)."
            )

        if answer.response_type in {"scq", "mcq"}:
            if len(answer.options) > 8:
                warnings.append(
                    f"{q_label}: Too many options "
                    f"(count: {len(answer.options)}, max: 8)."
                )
            for opt_idx, option in enumerate(answer.options):
                if not str(option.get("text", "")).strip():
                    warnings.append(
                        f"{q_label}: Option "
                        f"{option.get('label', opt_idx)} has empty text."
                    )

    return errors, warnings


def _source_quiz_snapshots(
    rows: list[dict[str, Any]],
    registry: ContentIdentityRegistry,
    row_hashes: list[str] | None = None,
) -> list[SourceQuizSnapshot]:
    metadata_by_key: dict[str, dict[str, Any]] = {}
    row_hashes_by_key: dict[str, list[tuple[int, str]]] = {}

    for index, row in enumerate(rows):
        source_key = _source_quiz_source_key(row, registry)
        if not source_key:
            continue
        metadata_by_key.setdefault(
            source_key,
            {
                "name": _text(first_string(row, "sourceBundleName", "quizName"))
                or source_key,
                "type": _text(first_string(row, "sourceBundleType")),
                "saved_at_ms": int_value(row.get("sourceBundleSavedAtMs")),
                "declared_questions_count": int_value(
                    row.get("sourceBundleQuestionsCount")
                ),
                "payload_size": int_value(row.get("sourceBundleSize")),
            },
        )
        row_hashes_by_key.setdefault(source_key, []).append(
            (
                _row_source_quiz_ordinal(row, index),
                row_hashes[index] if row_hashes is not None else _row_hash(row),
            )
        )

    payload_owner_by_hash: dict[str, str] = {}
    snapshots: list[SourceQuizSnapshot] = []
    for order_index, (source_key, metadata) in enumerate(metadata_by_key.items()):
        row_hashes = [
            row_hash
            for _, row_hash in sorted(
                row_hashes_by_key.get(source_key, []),
                key=lambda item: item[0],
            )
        ]
        payload_hash = stable_id("source_quiz_payload", "\n".join(row_hashes))
        duplicate_of = payload_owner_by_hash.get(payload_hash)
        if duplicate_of is None:
            payload_owner_by_hash[payload_hash] = source_key
        snapshots.append(
            SourceQuizSnapshot(
                source_key=source_key,
                name=str(metadata["name"]),
                type=metadata["type"],
                saved_at_ms=metadata["saved_at_ms"],
                declared_questions_count=metadata["declared_questions_count"],
                payload_size=metadata["payload_size"],
                payload_hash=payload_hash,
                duplicate_of_source_key=duplicate_of,
                order_index=order_index,
            )
        )
    return snapshots


def _source_quiz_source_key(
    row: dict[str, Any],
    registry: ContentIdentityRegistry | None = None,
) -> str | None:
    registry = registry or ContentIdentityRegistry()
    explicit = _required_identity_component_or_none(row, "sourceBundleId")
    if explicit:
        return source_quiz_uuid(registry.collection_authority, explicit)
    return None


def _row_source_quiz_ordinal(row: dict[str, Any], fallback: int) -> int:
    parsed = int_value(row.get("sourceBundleOrdinal"))
    return fallback if parsed is None else parsed


def _row_hash(row: dict[str, Any]) -> str:
    return stable_id(
        "source_quiz_row",
        json.dumps(row, sort_keys=True, ensure_ascii=False, default=str),
    )


def _normalized_updated_at(row: dict[str, Any]) -> tuple[int, int] | None:
    value = row.get("updatedAt")
    if isinstance(value, dict):
        seconds_value = (
            value.get("_seconds")
            if "_seconds" in value
            else value.get("seconds")
        )
        nanoseconds_value = (
            value.get("_nanoseconds")
            if "_nanoseconds" in value
            else value.get("nanoseconds")
        )
        seconds = int_value(seconds_value)
        nanoseconds = int_value(nanoseconds_value)
        if seconds is not None:
            return seconds, nanoseconds or 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = int(value)
        return seconds, int((float(value) - seconds) * 1_000_000_000)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
<<<<<<< HEAD
            parsed = parsed.replace(tzinfo=UTC)
        parsed = parsed.astimezone(UTC)
=======
            parsed = parsed.replace(tzinfo=timezone.utc)
        parsed = parsed.astimezone(timezone.utc)
>>>>>>> origin/main
        return int(parsed.timestamp()), parsed.microsecond * 1000
    return None


def _taxonomy_projection_for_row(
    row: dict[str, Any],
    taxonomy: CurriculumTaxonomy,
    registry: ContentIdentityRegistry,
) -> tuple[str | None, str | None]:
    placement, _ = _resolve_curriculum_placement(row, taxonomy, registry)
    if placement is not None:
        return placement.category_source_key, placement.subcategory_source_key
    raw_category = _text(
        first_string(
            row,
            "categorySourceKey",
            "category_source_key",
            "categoryId",
            "category_id",
        )
    )
    raw_subcategory = _text(
        first_string(
            row,
            "subcategorySourceKey",
            "subcategory_source_key",
            "subcategoryId",
            "subcategory_id",
        )
    )
    return (
        canonical_component(raw_category) if raw_category else None,
        canonical_component(raw_subcategory) if raw_subcategory else None,
    )


def _candidate_case_identity(
    row: dict[str, Any],
    source_key: str,
    registry: ContentIdentityRegistry,
    fallback: str | None,
) -> str | None:
    try:
        return _clinical_case_identity(row, source_key, registry)
    except ValueError:
        return fallback


def _normalized_occurrence_projection(
    row: dict[str, Any],
    pack_id: str | None,
) -> tuple[tuple[Any, ...], ...]:
    return tuple(
        sorted(
            {
                (
                    _exam_source_for_occurrence(row, occurrence, pack_id),
                    occurrence.family,
                    occurrence.exam_number,
                    occurrence.session_kind,
                    occurrence.institution,
                    occurrence.year,
                )
                for occurrence in _exam_occurrences_for_row(row, pack_id)
            },
            key=lambda item: tuple("" if value is None else str(value) for value in item),
        )
    )


def _normalized_tag_projection(row: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                normalized
                for value in _row_tag_values(row)
                if (normalized := _normalized_lookup(value))
            }
        )
    )


def _insert_source_quiz_membership(
    conn: sqlite3.Connection,
    *,
    source_quiz_id: int | None,
    question_id: int,
    question_source_key: str,
    ordinal: int,
    row: dict[str, Any],
    row_hash: str | None = None,
) -> None:
    if source_quiz_id is None:
        return
    conn.execute(
        """
        INSERT INTO source_quiz_questions (
          source_quiz_id, question_id, question_source_key, ordinal, row_hash
        ) VALUES (?, ?, ?, ?, ?)
        """,
        (
            source_quiz_id,
            question_id,
            question_source_key,
            ordinal,
            row_hash or _row_hash(row),
        ),
    )


def _parse_case_order_label(value: Any) -> tuple[int | None, int | None, str | None]:
    label = _text(value)
    if not label:
        return None, None, None
    match = re.search(r"(\d+)\s*/\s*(\d+)", label)
    if match:
        return int(match.group(1)), int(match.group(2)), label
    number = int_value(label)
    return number, None, label


def _citation_items(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def _insert_explanation_citations(
    conn: sqlite3.Connection,
    explanation_id: int,
    value: Any,
) -> None:
    for position, citation in enumerate(_citation_items(value)):
        conn.execute(
            """
            INSERT INTO explanation_citations (
              explanation_id, position, source_title, source_filename,
              source_url, source_subcategory_key, citation_text,
              relevance_score, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                explanation_id,
                position,
                _text(first_string(citation, "title", "sourceTitle")),
                _text(first_string(citation, "filename", "sourceFilename")),
                _text(first_string(citation, "pdfUrl", "sourceUrl", "url")),
                _text(first_string(citation, "subcategoryId", "sourceSubcategoryKey")),
                _text(first_string(citation, "snippet", "citationText", "text")),
                _float_value(citation.get("score") or citation.get("relevanceScore")),
                json.dumps(citation, ensure_ascii=False, sort_keys=True),
            ),
        )


def _insert_imported_stats(
    conn: sqlite3.Connection,
    *,
    question_id: int,
    value: Any,
) -> None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return
    if not isinstance(value, dict):
        return

    conn.execute(
        """
        INSERT INTO imported_question_stats (
          question_id, correct_rate, error_rate, raw_json
        ) VALUES (?, ?, ?, ?)
        """,
        (
            question_id,
            int_value(value.get("correctRate") or value.get("correct_rate")),
            int_value(value.get("errorRate") or value.get("error_rate")),
            json.dumps(value, ensure_ascii=False, sort_keys=True),
        ),
    )
    for label, raw_stats in value.items():
        normalized_label = str(label).strip().upper()
        if not re.match(r"^[A-J]$", normalized_label):
            continue
        if isinstance(raw_stats, str):
            try:
                raw_stats = json.loads(raw_stats)
            except json.JSONDecodeError:
                raw_stats = {"percentage": int_value(raw_stats)}
        if not isinstance(raw_stats, dict):
            continue
        conn.execute(
            """
            INSERT INTO imported_option_stats (
              question_id, option_label, selected_percentage, raw_json
            ) VALUES (?, ?, ?, ?)
            """,
            (
                question_id,
                normalized_label,
                int_value(
                    raw_stats.get("percentage")
                    or raw_stats.get("selectedPercentage")
                    or raw_stats.get("selected_percentage")
                ),
                json.dumps(raw_stats, ensure_ascii=False, sort_keys=True),
            ),
        )


def _float_value(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass(frozen=True)
class NormalizedAnswerContract:
    response_type: str | None
    options: tuple[dict[str, Any], ...]
    correct_option_labels: frozenset[str]
    combination_choices: tuple[str, ...]
    saq_answers: tuple[str, ...]
    reclassified_scq: bool = False


def _normalized_answer_contract(row: dict[str, Any]) -> NormalizedAnswerContract:
    response_type = normalize_question_type(first_string(row, "type", "Type"))
    options = tuple(extract_options(row))
    correct = {
        *correct_letter_set(
            first_string(row, "Correct", "correct") or infer_correct(list(options))
        ),
        *{
            str(option.get("id") or option.get("label") or "").strip().upper()
            for option in options
            if option.get("isCorrect")
        },
    }
    correct.discard("")
    reclassified_scq = response_type == "scq" and len(correct) > 1
    if reclassified_scq:
        response_type = "mcq"
    choices = tuple(combination_list(row.get("Hint") or row.get("hint")))
    answers = tuple(sorted(_saq_answer_values(row)))
    return NormalizedAnswerContract(
        response_type=response_type,
        options=options,
        correct_option_labels=frozenset(correct),
        combination_choices=choices,
        saq_answers=answers,
        reclassified_scq=reclassified_scq,
    )


def _saq_answer_values(row: dict[str, Any]) -> set[str]:
    answers = {
        *_explicit_saq_answer_values(row),
    }
    correct_value = _text(first_string(row, "Correct", "correct"))
    if correct_value and correct_value != "-":
        answers.add(correct_value)
    return {answer for answer in answers if answer.strip()}


def _explicit_saq_answer_values(row: dict[str, Any]) -> set[str]:
    """Return fields that are meaningful only for an SAQ/QROC response."""
    return {
        *_clean_list(row.get("expectedAnswers") or row.get("saqAnswers")),
        *_clean_list(row.get("qrocKeyPoints")),
        *_clean_list(row.get("qrocModelAnswer")),
    }


def _quarantine_reason(
    *,
    question_type: str | None,
    question_text: str,
    options: list[dict[str, Any]],
    correct: set[str],
    hints: list[str],
    saq_answers: set[str] | None = None,
) -> str | None:
    if not question_text.strip():
        return "empty question text"
    if question_type not in {"mcq", "scq", "combination", "saq"}:
        return "missing or unsupported response type"
    labels = [str(option.get("label") or "").strip().upper() for option in options]
    if len(labels) != len(set(labels)):
        return "duplicate option labels"
    if question_type in {"mcq", "scq"} and len(options) < 2:
        return "choice question with fewer than two options"
    if question_type == "mcq" and not correct:
        return "MCQ without any correct option"
    if question_type == "scq" and len(correct) != 1:
        return "SCQ without exactly one correct option"
    if question_type == "combination":
        if len(hints) < 2:
            return "combination question with fewer than two choices"
        correct_combination = normalize_combination("".join(sorted(correct)))
        if not correct_combination or hints.count(correct_combination) != 1:
            return "combination question without exactly one correct choice"
    return None


def _revision_hash(algorithm: str, payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        {
            "algorithm": algorithm,
            "payload": _compact_revision_payload(payload),
        },
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _compact_revision_payload(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: compacted
            for key, item in sorted(value.items())
            if (compacted := _compact_revision_payload(item)) is not None
        }
    if isinstance(value, list):
        return [
            compacted
            for item in value
            if (compacted := _compact_revision_payload(item)) is not None
        ]
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value)
    return value


def _clinical_case_revision_hash_for_payload(
    *,
    title: str,
    vignette_text: str | None,
    language: str | None,
    media_url: str | None = None,
) -> str:
    return _revision_hash(
        CLINICAL_CASE_REVISION_ALGORITHM,
        {
            "title": title,
            "vignetteText": vignette_text,
            "language": language,
            "mediaUrl": media_url,
        },
    )


def _resolved_clinical_case_payloads(
    rows: list[dict[str, Any]],
    registry: ContentIdentityRegistry,
    case_identities: dict[str, str | None] | None = None,
) -> dict[str, ClinicalCaseRevisionPayload]:
    case_identities = case_identities or _resolved_clinical_case_identities(
        rows,
        registry,
    )
    grouped: dict[str, list[dict[str, Any]]] = {}
    for index, row in enumerate(rows):
        source_key = _question_source_key(row, index, registry)
        case_source_key = case_identities.get(source_key)
        if case_source_key is not None:
            grouped.setdefault(case_source_key, []).append(row)

    payloads: dict[str, ClinicalCaseRevisionPayload] = {}
    for case_source_key, case_rows in grouped.items():
        explicit_title = next(
            (
                title
                for row in case_rows
                if (title := _text(first_string(row, "caseTitle", "clinicalCaseTitle")))
            ),
            None,
        )
        vignettes = [
            vignette
            for row in case_rows
            if (vignette := _clinical_case_vignette(row))
        ]
        vignette_text = max(
            vignettes,
            key=lambda value: (len(value), value),
            default=None,
        )
        language = next(
            (
                language
                for row in case_rows
                if (
                    language := _text(
                        first_string(
                            row,
                            "contentLanguage",
                            "language",
                            "originalLanguage",
                        )
                    )
                )
            ),
            None,
        )
        declared_questions_count = next(
            (
                total
                for row in case_rows
                if (total := _parse_case_order_label(row.get("casClinik"))[1])
                is not None
            ),
            None,
        )
        title = explicit_title or (vignette_text or case_source_key).splitlines()[0][
            :160
        ]
        revision_hash = _clinical_case_revision_hash_for_payload(
            title=title,
            vignette_text=vignette_text,
            language=language,
        )
        payloads[case_source_key] = ClinicalCaseRevisionPayload(
            source_key=case_source_key,
            revision_hash=revision_hash,
            title=title,
            vignette_text=vignette_text,
            language=language,
            declared_questions_count=declared_questions_count,
        )
    return payloads


def _question_revision_hash_for_row(
    row: dict[str, Any],
    *,
    taxonomy: CurriculumTaxonomy,
    registry: ContentIdentityRegistry,
    case_source_key: str | None,
    case_revision_hash: str | None,
    explanation_profile: str,
    case_position: int | None = None,
    require_valid_taxonomy: bool = True,
) -> str:
    include_option_explanations = _include_option_explanations(explanation_profile)
    include_question_explanations = _include_question_explanations(explanation_profile)
    question_text = (
        clean_to_pure_text(_text(first_string(row, "text", "Text", "question")))
        or ""
    )
    answer_contract = _normalized_answer_contract(row)
    question_type = answer_contract.response_type
    if question_type is None:
        raise ValueError("Question revision requires a canonical response type.")
    options = list(answer_contract.options)
    correct = set(answer_contract.correct_option_labels)
    hints = list(answer_contract.combination_choices)
    case_order_position, _, case_order_label = _parse_case_order_label(
        row.get("casClinik")
    )
    effective_case_position = (
        case_position
        if case_position is not None
        else case_order_position - 1
        if case_order_position is not None and case_order_position > 0
        else case_order_position
    )
    language = _text(first_string(row, "language"))
    original_language = _text(first_string(row, "originalLanguage"))
    content_language = _text(first_string(row, "contentLanguage"))
    if require_valid_taxonomy:
        placement, placement_reason = _resolve_curriculum_placement(
            row,
            taxonomy,
            registry,
        )
        if placement is None:
            raise ValueError(placement_reason or "Question revision requires taxonomy.")

    option_payloads = []
    for option_index, option in enumerate(options):
        label = str(option["label"])
        option_payloads.append(
            {
                "label": label,
                "text": clean_to_pure_text(_text(str(option["text"]))) or "",
                "isCorrect": bool(label in correct or option.get("isCorrect")),
                "orderIndex": option_index,
                "explanations": [
                    {
                        "text": clean_to_markdown(option_explanation) or "",
                        "position": 0,
                    }
                ]
                if include_option_explanations
                and (option_explanation := _text(option.get("explanation")))
                else [],
            }
        )

    choice_payloads = []
    if question_type == "combination":
        correct_combination = normalize_combination("".join(sorted(correct)))
        for choice_index, choice in enumerate(hints):
            normalized = normalize_combination(choice)
            if normalized:
                choice_payloads.append(
                    {
                        "combination": normalized,
                        "isCorrect": normalized == correct_combination,
                        "optionLabels": sorted(correct_letter_set(normalized)),
                        "orderIndex": choice_index,
                    }
                )

    main_explanation = _text(first_string(row, "explanation", "Exp", "EXP"))
    question_explanations = (
        [
            {
                "text": clean_to_markdown(main_explanation) or "",
                "position": 0,
                "citations": [
                    {
                        "position": position,
                        "sourceTitle": _text(first_string(citation, "title", "sourceTitle")),
                        "sourceFilename": _text(
                            first_string(citation, "filename", "sourceFilename")
                        ),
                        "sourceUrl": _text(
                            first_string(citation, "pdfUrl", "sourceUrl", "url")
                        ),
                        "sourceSubcategoryKey": _text(
                            first_string(
                                citation,
                                "subcategoryId",
                                "sourceSubcategoryKey",
                            )
                        ),
                        "citationText": _text(
                            first_string(citation, "snippet", "citationText", "text")
                        ),
                        "relevanceScore": _float_value(
                            citation.get("score") or citation.get("relevanceScore")
                        ),
                    }
                    for position, citation in enumerate(
                        _citation_items(row.get("explanationCitations"))
                    )
                ],
            }
        ]
        if include_question_explanations and main_explanation
        else []
    )

    media_refs = [
        *[("question", v) for v in _clean_list(row.get("Image"))],
        *[("question", v) for v in _clean_list(row.get("imageFilenames"))],
        *(
            [("explanation", v) for v in _clean_list(row.get("explanationImage"))]
            if include_question_explanations
            else []
        ),
        *(
            [
                ("explanation", v)
                for v in _clean_list(row.get("explanationImageFilenames"))
            ]
            if include_question_explanations
            else []
        ),
    ]

    return _revision_hash(
        QUESTION_REVISION_ALGORITHM,
        {
            "text": question_text,
            "responseType": question_type,
            "language": language,
            "originalLanguage": original_language,
            "contentLanguage": content_language,
            "hint": " ".join(hints) if hints else None,
            "case": {
                "sourceKey": case_source_key,
                "revisionHash": case_revision_hash,
                "position": effective_case_position,
                "sourceOrderLabel": case_order_label,
            }
            if case_source_key is not None
            else None,
            "options": option_payloads,
            "combinationChoices": choice_payloads,
            "questionExplanations": question_explanations,
            "media": [
                {
                    "role": role,
                    "value": value,
                    "orderIndex": index,
                }
                for index, (role, value) in enumerate(media_refs)
            ],
        },
    )


def _select_canonical_row_indexes(
    rows: list[dict[str, Any]],
    *,
    registry: ContentIdentityRegistry,
    row_input_indexes: list[int] | None = None,
    duplicate_revision_policy: str = "fail",
) -> dict[str, int]:
    """Choose one whole content row per durable question identity."""

    if duplicate_revision_policy not in DUPLICATE_REVISION_POLICIES:
        raise ValueError(
            f"Unsupported duplicate revision policy: {duplicate_revision_policy!r}"
        )
    if row_input_indexes is None:
        row_input_indexes = [0] * len(rows)
    if len(row_input_indexes) != len(rows):
        raise ValueError("row_input_indexes must align one-to-one with rows")

    grouped_indexes: dict[str, list[int]] = {}
    errors: list[str] = []
    for index, row in enumerate(rows):
        try:
            source_key = _question_source_key(row, index, registry)
        except ValueError as error:
            errors.append(f"Row {index}: {error}")
            continue
        grouped_indexes.setdefault(source_key, []).append(index)

    if errors:
        sample = "\n".join(f"- {error}" for error in errors[:20])
        raise SystemExit(
            "Build cancelled due to content identity conflicts:\n" f"{sample}"
        )

    selected: dict[str, int] = {}
    for source_key, indexes in grouped_indexes.items():
        if duplicate_revision_policy == "later-input-wins":
            selected[source_key] = max(
                indexes,
                key=lambda index: (row_input_indexes[index], index),
            )
        else:
            selected[source_key] = indexes[0]
    return selected


def _validate_identity_preflight(
    rows: list[dict[str, Any]],
    *,
    taxonomy: CurriculumTaxonomy,
    registry: ContentIdentityRegistry,
    quarantine_plan: dict[str, str],
    explanation_profile: str,
    row_input_indexes: list[int] | None = None,
    input_paths: list[Path] | None = None,
    duplicate_revision_policy: str = "fail",
    canonical_row_indexes: dict[str, int] | None = None,
    pack_id: str | None = None,
    allow_missing_exam_occurrences: bool = False,
) -> IdentityPreflightResult:
    if row_input_indexes is None:
        row_input_indexes = [0] * len(rows)
    if len(row_input_indexes) != len(rows):
        raise ValueError("row_input_indexes must align one-to-one with rows")
    canonical_row_indexes = canonical_row_indexes or _select_canonical_row_indexes(
        rows,
        registry=registry,
        row_input_indexes=row_input_indexes,
        duplicate_revision_policy=duplicate_revision_policy,
    )
    canonical_rows = [rows[index] for index in canonical_row_indexes.values()]
    case_identities = _resolved_clinical_case_identities(canonical_rows, registry)
    case_payloads = _resolved_clinical_case_payloads(
        canonical_rows,
        registry,
        case_identities,
    )

    candidates_by_source_key: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    clinical_case_duplicate_memberships = 0
    membership_slots: dict[tuple[str, int], tuple[str, str, int]] = {}
    for index, row in enumerate(rows):
        try:
            source_key = _question_source_key(row, index, registry)
            source_quiz_key = _source_quiz_source_key(row, registry)
            if source_quiz_key is not None:
                ordinal = _row_source_quiz_ordinal(row, index)
                slot = (source_quiz_key, ordinal)
                membership = (source_key, _row_hash(row), index)
                existing_membership = membership_slots.get(slot)
                if (
                    existing_membership is not None
                    and existing_membership[:2] != membership[:2]
                ):
                    errors.append(
                        "Source quiz ordinal collision has conflicting memberships: "
                        f"{source_quiz_key} ordinal {ordinal} at rows "
                        f"{existing_membership[2]} and {index}"
                    )
                else:
                    membership_slots.setdefault(slot, membership)
            case_source_key = case_identities.get(source_key)
            case_payload = (
                case_payloads.get(case_source_key)
                if case_source_key is not None
                else None
            )
            if case_payload is not None and source_key not in quarantine_plan:
                clinical_case_duplicate_memberships += 1
            revision_error: str | None = None
            try:
                revision_hash = _question_revision_hash_for_row(
                    row,
                    taxonomy=taxonomy,
                    registry=registry,
                    case_source_key=case_source_key,
                    case_revision_hash=(
                        case_payload.revision_hash
                        if case_payload is not None
                        else None
                    ),
                    explanation_profile=explanation_profile,
                    require_valid_taxonomy=(
                        index == canonical_row_indexes[source_key]
                        and source_key not in quarantine_plan
                    ),
                )
            except ValueError as error:
                revision_hash = None
                revision_error = str(error)
            candidates_by_source_key.setdefault(source_key, []).append(
                {
                    "index": index,
                    "inputIndex": row_input_indexes[index],
                    "externalId": _question_external_id(row, index),
                    "fullRowHash": _row_hash(row),
                    "revisionHash": revision_hash,
                    "revisionError": revision_error,
                    "taxonomyPlacement": _taxonomy_projection_for_row(
                        row,
                        taxonomy,
                        registry,
                    ),
                    "clinicalCaseSourceKey": _candidate_case_identity(
                        row,
                        source_key,
                        registry,
                        case_source_key,
                    ),
                    "examOccurrences": _normalized_occurrence_projection(
                        row,
                        pack_id,
                    ),
                    "tags": _normalized_tag_projection(row),
                    "updatedAt": _normalized_updated_at(row),
                    "quarantined": source_key in quarantine_plan,
                    "quarantineReason": quarantine_plan.get(source_key),
                }
            )
        except ValueError as error:
            errors.append(f"Row {index}: {error}")

    def input_label(input_index: int) -> str:
        if input_paths is not None and 0 <= input_index < len(input_paths):
            return _manifest_path(input_paths[input_index])
        return f"<input:{input_index}>"

    duplicate_memberships = 0
    duplicate_revision_candidates = 0
    revision_owner_by_hash: dict[str, str] = {}
    override_records: list[dict[str, Any]] = []
    metadata_change_records: list[dict[str, Any]] = []
    quarantined_winner_records: list[dict[str, Any]] = []
    duplicate_quarantined_records: list[dict[str, Any]] = []

    def revision_token(candidate: dict[str, Any]) -> tuple[str, str]:
        revision_hash = candidate["revisionHash"]
        if revision_hash is not None:
            return "hash", str(revision_hash)
        return "error", str(candidate["revisionError"] or "unavailable")

    def candidate_evidence(candidate: dict[str, Any]) -> dict[str, Any]:
        return {
            "input": input_label(int(candidate["inputIndex"])),
            "inputIndex": int(candidate["inputIndex"]),
            "rowIndex": int(candidate["index"]),
            "fullRowHash": candidate["fullRowHash"],
            "revisionHash": candidate["revisionHash"],
            "revisionError": candidate["revisionError"],
            "updatedAt": candidate["updatedAt"],
            "taxonomyPlacement": candidate["taxonomyPlacement"],
            "clinicalCaseSourceKey": candidate["clinicalCaseSourceKey"],
            "examOccurrences": candidate["examOccurrences"],
            "tags": candidate["tags"],
            "quarantined": bool(candidate["quarantined"]),
            "quarantineReason": candidate["quarantineReason"],
        }

    def resolution_record(
        source_key: str,
        external_id: str,
        winner: dict[str, Any],
        losers: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return {
            "questionSourceKey": source_key,
            "externalQuestionId": external_id,
            "losers": [candidate_evidence(candidate) for candidate in losers],
            "winner": candidate_evidence(winner),
            "losingInputs": [
                input_label(int(candidate["inputIndex"])) for candidate in losers
            ],
            "winningInput": input_label(int(winner["inputIndex"])),
            "losingFullRowHashes": [candidate["fullRowHash"] for candidate in losers],
            "winningFullRowHash": winner["fullRowHash"],
            "losingRevisionHashes": [candidate["revisionHash"] for candidate in losers],
            "winningRevisionHash": winner["revisionHash"],
        }

    for source_key, candidates in candidates_by_source_key.items():
        is_quarantined = source_key in quarantine_plan
        if not is_quarantined:
            duplicate_memberships += max(0, len(candidates) - 1)
        canonical_index = canonical_row_indexes[source_key]
        winner = next(
            candidate
            for candidate in candidates
            if candidate["index"] == canonical_index
        )
        external_id = str(winner["externalId"])

        by_input: dict[int, list[dict[str, Any]]] = {}
        for candidate in candidates:
            by_input.setdefault(int(candidate["inputIndex"]), []).append(candidate)
        for input_index, same_input_candidates in by_input.items():
            revision_tokens = {
                revision_token(candidate) for candidate in same_input_candidates
            }
            taxonomy_placements = {
                tuple(candidate["taxonomyPlacement"])
                for candidate in same_input_candidates
            }
            case_source_keys = {
                candidate["clinicalCaseSourceKey"]
                for candidate in same_input_candidates
            }
            occurrence_sets = {
                tuple(candidate["examOccurrences"])
                for candidate in same_input_candidates
            }
            tag_sets = {
                tuple(candidate["tags"])
                for candidate in same_input_candidates
            }
            has_revision_difference = len(revision_tokens) > 1
            has_metadata_difference = (
                len(taxonomy_placements) > 1
                or len(case_source_keys) > 1
                or len(occurrence_sets) > 1
                or len(tag_sets) > 1
            )
            if (
                has_metadata_difference
                or (
                    duplicate_revision_policy == "fail"
                    and has_revision_difference
                )
            ):
                indexes = ", ".join(
                    str(candidate["index"])
                    for candidate in same_input_candidates
                )
                errors.append(
                    "Question UUID has multiple revisions within one input: "
                    f"{source_key} in {input_label(input_index)} at rows {indexes}"
                )

        distinct_revision_tokens = {revision_token(candidate) for candidate in candidates}
        distinct_taxonomy = {
            tuple(candidate["taxonomyPlacement"]) for candidate in candidates
        }
        distinct_cases = {
            candidate["clinicalCaseSourceKey"] for candidate in candidates
        }
        distinct_occurrences = {
            tuple(candidate["examOccurrences"]) for candidate in candidates
        }
        distinct_tags = {tuple(candidate["tags"]) for candidate in candidates}
        if (
            duplicate_revision_policy == "fail"
            and len(by_input) > 1
            and (
                len(distinct_revision_tokens) > 1
                or len(distinct_taxonomy) > 1
                or len(distinct_cases) > 1
                or len(distinct_occurrences) > 1
                or len(distinct_tags) > 1
            )
        ):
            indexes = ", ".join(str(candidate["index"]) for candidate in candidates)
            errors.append(
                "Question UUID has multiple revisions across inputs: "
                f"{source_key} at rows {indexes}"
            )

        winning_input_index = int(winner["inputIndex"])
        winning_source_position = (winning_input_index, int(winner["index"]))
        earlier_candidates = [
            candidate
            for candidate in candidates
            if (int(candidate["inputIndex"]), int(candidate["index"]))
            < winning_source_position
        ]
        if duplicate_revision_policy == "later-input-wins" and earlier_candidates:
            # The publisher-selected input order is authoritative. updatedAt is
            # forensic source metadata, not a revision selector, so an older
            # timestamp in the reviewed later overlay must not veto its row.
            if is_quarantined:

                quarantined_record = resolution_record(
                    source_key,
                    external_id,
                    winner,
                    earlier_candidates,
                )
                independently_valid_earlier = []
                for candidate in earlier_candidates:
                    candidate_row = rows[int(candidate["index"])]
                    try:
                        candidate_quarantine = _build_quarantine_plan(
                            [candidate_row],
                            taxonomy,
                            registry,
                            pack_id=pack_id,
                            allow_missing_exam_occurrences=(
                                allow_missing_exam_occurrences
                            ),
                        )
                    except ValueError:
                        candidate_quarantine = {source_key: "identity error"}
                    if source_key not in candidate_quarantine:
                        independently_valid_earlier.append(candidate)
                if independently_valid_earlier:
                    quarantined_record["resolution"] = (
                        "supersededByQuarantinedWinner"
                    )
                    quarantined_record["previouslyValidRows"] = [
                        int(candidate["index"])
                        for candidate in independently_valid_earlier
                    ]
                    quarantined_winner_records.append(quarantined_record)
                else:
                    quarantined_record["resolution"] = (
                        "duplicateQuarantinedCandidates"
                    )
                    duplicate_quarantined_records.append(quarantined_record)
            else:
                differing_losers = [
                    candidate
                    for candidate in earlier_candidates
                    if revision_token(candidate) != revision_token(winner)
                ]
                if differing_losers:
                    override_records.append(
                        resolution_record(
                            source_key,
                            external_id,
                            winner,
                            differing_losers,
                        )
                    )

                metadata_losers: list[dict[str, Any]] = []
                changed_fields: set[str] = set()
                for candidate in earlier_candidates:
                    candidate_changed_fields: list[str] = []
                    for field_name in (
                        "taxonomyPlacement",
                        "clinicalCaseSourceKey",
                        "examOccurrences",
                        "tags",
                    ):
                        if candidate[field_name] != winner[field_name]:
                            candidate_changed_fields.append(field_name)
                            changed_fields.add(field_name)
                    if candidate_changed_fields:
                        enriched = dict(candidate)
                        enriched["changedFields"] = candidate_changed_fields
                        metadata_losers.append(enriched)
                if metadata_losers:
                    metadata_record = resolution_record(
                        source_key,
                        external_id,
                        winner,
                        metadata_losers,
                    )
                    metadata_record["changedFields"] = sorted(changed_fields)
                    metadata_change_records.append(metadata_record)

        winner_revision_hash = winner["revisionHash"]
        if winner_revision_hash is None:
            if source_key not in quarantine_plan:
                errors.append(
                    f"Row {canonical_index}: {winner['revisionError']}"
                )
        elif not is_quarantined:
            revision_hash_text = str(winner_revision_hash)
            duplicate_owner = revision_owner_by_hash.get(revision_hash_text)
            if duplicate_owner is not None and duplicate_owner != source_key:
                duplicate_revision_candidates += 1
            else:
                revision_owner_by_hash[revision_hash_text] = source_key

    if errors:
        sample = "\n".join(f"- {error}" for error in errors[:20])
        extra = (
            f"\n... and {len(errors) - 20} more identity errors."
            if len(errors) > 20
            else ""
        )
        raise SystemExit(
            "Build cancelled due to content identity conflicts:\n"
            f"{sample}{extra}"
        )

    return IdentityPreflightResult(
        duplicate_memberships=duplicate_memberships,
        duplicate_revision_candidates=duplicate_revision_candidates,
        clinical_case_duplicate_memberships=clinical_case_duplicate_memberships,
        canonical_row_indexes=canonical_row_indexes,
        cross_input_override_count=len(override_records),
        cross_input_override_samples=tuple(
            override_records[:DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT]
        ),
        cross_input_overrides=tuple(override_records),
        cross_input_metadata_changes=tuple(metadata_change_records),
        superseded_by_quarantined_winner=tuple(quarantined_winner_records),
        duplicate_quarantined_candidates=tuple(duplicate_quarantined_records),
    )


def _clinical_case_identity(
    row: dict[str, Any],
    question_source_key: str,
    registry: ContentIdentityRegistry | None = None,
) -> str | None:
    registry = registry or ContentIdentityRegistry()
    raw_key = _raw_clinical_case_key(row)
    vignette = _clinical_case_vignette(row)
    if raw_key:
        if _is_embedded_case_content_key(raw_key):
            raise ValueError(
                f"Clinical case for question {question_source_key} has content-shaped source key."
            )
        source_key = canonical_component(raw_key)
        canonical_key = registry.resolve_clinical_case_id(source_key)
        if source_key.startswith("temp-master-") and (
            source_key not in registry.allowed_temporary_clinical_case_ids
            and canonical_key == source_key
        ):
            raise ValueError(
                f"Temporary clinical case id {source_key!r} is not registry-approved."
            )
        return clinical_case_uuid(registry.source_authority, canonical_key)
    if vignette:
        raise ValueError(
            f"Clinical case for question {question_source_key} has a vignette but no source id."
        )
    return None


def _raw_clinical_case_key(row: dict[str, Any]) -> str | None:
    return _text(
        first_string(
            row,
            "masterId",
            "masterID",
            "clinicalCaseSourceKey",
            "clinical_case_source_key",
            "Cas",
            "cas",
        )
    )


def _is_embedded_case_content_key(value: str) -> bool:
    """Detect source defects where the vignette was stored as the case ID."""
    return contains_html_markup(value) or "\n" in value or len(value) > 256


def _resolved_clinical_case_identities(
    rows: list[dict[str, Any]],
    registry: ContentIdentityRegistry | None = None,
) -> dict[str, str | None]:
    """Resolve only evidence-backed aliases for malformed clinical-case IDs.

    A content-shaped raw key can be joined to a durable key only when the rows
    share the exact normalized vignette, there is exactly one durable key in
    that vignette group, and their declared totals do not conflict. Ordinary
    distinct durable keys are never merged merely because text is repeated.
    """
    registry = registry or ContentIdentityRegistry()
    seen: set[str] = set()
    resolved: dict[str, str | None] = {}
    by_vignette: dict[
        str,
        list[tuple[str, dict[str, Any], str | None, str | None, str | None]],
    ] = {}
    content_shaped_case_keys: set[str] = set()

    for index, row in enumerate(rows):
        source_key = _question_source_key(row, index, registry)
        if source_key in seen:
            continue
        seen.add(source_key)
        raw_key = _raw_clinical_case_key(row)
        vignette = _clinical_case_vignette(row)
        if raw_key and _is_embedded_case_content_key(raw_key):
            identity = None
            content_shaped_case_keys.add(source_key)
        else:
            identity = _clinical_case_identity(row, source_key, registry)
        entry = (source_key, row, raw_key, vignette, identity)
        resolved[source_key] = identity
        if vignette:
            by_vignette.setdefault(vignette, []).append(entry)

    for vignette_entries in by_vignette.values():
        malformed = [
            entry
            for entry in vignette_entries
            if entry[2] and _is_embedded_case_content_key(entry[2])
        ]
        if not malformed:
            continue
        durable_keys = {
            entry[2]
            for entry in vignette_entries
            if entry[2] and not _is_embedded_case_content_key(entry[2])
        }
        declared_totals = {
            total
            for _, row, _, _, _ in vignette_entries
            if (total := _parse_case_order_label(row.get("casClinik"))[1])
            is not None
        }
        if len(durable_keys) != 1 or len(declared_totals) > 1:
            continue
        canonical_key = next(iter(durable_keys))
        for source_key, _, raw_key, _, _ in vignette_entries:
            if raw_key == canonical_key or (
                raw_key and _is_embedded_case_content_key(raw_key)
            ):
                resolved[source_key] = clinical_case_uuid(
                    registry.source_authority,
                    canonical_key,
                )
                content_shaped_case_keys.discard(source_key)

    if content_shaped_case_keys:
        sample = ", ".join(sorted(content_shaped_case_keys)[:5])
        raise ValueError(
            "Content-shaped clinical case ids could not be resolved to a "
            f"durable source id for questions: {sample}"
        )

    return resolved


def _clinical_case_vignette(row: dict[str, Any]) -> str | None:
    return clean_to_pure_text(
        _text(
            first_string(
                row,
                "casContent",
                "caseContent",
                "clinicalCase",
                "clinical_case",
            )
        )
    )


def _row_exam_source_values(row: dict[str, Any]) -> list[str]:
    values: list[str] = []
    for key in EXAM_SOURCE_VALUE_KEYS:
        values.extend(_clean_list(row.get(key)))
    values.extend(_row_tag_values(row))

    metadata = row.get("metadata")
    if isinstance(metadata, dict):
        for value in metadata.values():
            values.extend(_clean_list(value))
    return list(dict.fromkeys(values))


def _explicit_university_pack_ids(
    value: str,
    *,
    expected_pack_id: str | None = None,
) -> frozenset[str]:
    normalized = _normalized_lookup(value)
    if "externat" not in normalized and "residanat" not in normalized:
        return frozenset()

    aliases_by_pack = dict(UNIVERSITY_PACK_ALIASES)
    if expected_pack_id is not None and expected_pack_id not in aliases_by_pack:
        aliases_by_pack[expected_pack_id] = (
            _normalized_lookup(expected_pack_id.replace("_", " ")),
        )

    padded = f" {normalized} "
    return frozenset(
        pack_id
        for pack_id, aliases in aliases_by_pack.items()
        if any(f" {_normalized_lookup(alias)} " in padded for alias in aliases)
    )


def _explicit_university_provenance_mismatches(
    row: dict[str, Any],
    pack_id: str | None,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    if pack_id is None:
        return (), ()

    foreign_pack_ids: set[str] = set()
    samples: list[str] = []
    for value in _row_exam_source_values(row):
        explicit_pack_ids = _explicit_university_pack_ids(
            value,
            expected_pack_id=pack_id,
        )
        foreign = explicit_pack_ids - {pack_id}
        if not foreign:
            continue
        foreign_pack_ids.update(foreign)
        sample = " ".join(value.split())[:120]
        if sample and sample not in samples:
            samples.append(sample)
    return tuple(sorted(foreign_pack_ids)), tuple(samples)


def _university_provenance_mismatch_reason(
    row: dict[str, Any],
    pack_id: str | None,
) -> str | None:
    foreign_pack_ids, samples = _explicit_university_provenance_mismatches(
        row,
        pack_id,
    )
    if not foreign_pack_ids or pack_id is None:
        return None
    sample_text = "; ".join(samples[:3])
    return (
        f"explicit university provenance mismatch for pack {pack_id}: "
        f"{', '.join(foreign_pack_ids)} ({sample_text})"
    )


def _exam_occurrences_for_row(
    row: dict[str, Any],
    pack_id: str | None = None,
) -> tuple[ExamOccurrence, ...]:
    tag_values = _row_tag_values(row)
    parsed = tuple(
        occurrence
        for value in tag_values
        if (occurrence := _parse_exam_occurrence(value)) is not None
    )
    if parsed:
        return parsed

    source_tags: dict[str, str] = {}
    for raw_tag in tag_values:
        source_code = _source_code_from_text(raw_tag, pack_id)
        if source_code is not None:
            source_tags.setdefault(source_code, raw_tag)
    declared_year = int_value(row.get("year") or row.get("Year"))
    one_source = len(source_tags) == 1
    return tuple(
        ExamOccurrence(
            raw_tag=raw_tag,
            family=None,
            exam_number=None,
            session_kind="regular",
            institution=None,
            year=declared_year if one_source else None,
            normalization_status="partial",
        )
        for source_code, raw_tag in sorted(source_tags.items())
    )


def _source_code_from_text(
    value: str,
    pack_id: str | None = None,
) -> str | None:
    normalized = _ascii_key(value)
    has_externat = "externat" in normalized
    has_residanat = "residanat" in normalized
    if has_externat == has_residanat:
        return None
    if pack_id is not None:
        explicit_pack_ids = _explicit_university_pack_ids(
            value,
            expected_pack_id=pack_id,
        )
        if explicit_pack_ids - {pack_id}:
            return None
    return _exam_source_code("externat" if has_externat else "residanat", pack_id)


def _exam_source_for_occurrence(
    row: dict[str, Any],
    occurrence: ExamOccurrence,
    pack_id: str | None = None,
) -> str | None:
    if _explicit_university_provenance_mismatches(row, pack_id)[0]:
        return None
    if occurrence.family in EXTERNAT_OCCURRENCE_FAMILIES:
        return _exam_source_code("externat", pack_id)
    if occurrence.family in RESIDANAT_OCCURRENCE_FAMILIES:
        return _exam_source_code("residanat", pack_id)
    raw_source_code = _source_code_from_text(occurrence.raw_tag, pack_id)
    if raw_source_code is not None:
        return raw_source_code
    # Family-null session tags carry no domain on their own. Accept only an
    # unambiguous explicit row/source tag; curriculum placement is not exam
    # provenance and must not be used to fabricate an occurrence source.
    source_code, _ = _infer_exam_source(row, pack_id=pack_id)
    return source_code


def _build_quarantine_plan(
    rows: list[dict[str, Any]],
    taxonomy: CurriculumTaxonomy,
    registry: ContentIdentityRegistry | None = None,
    *,
    pack_id: str | None = None,
    allow_missing_exam_occurrences: bool = False,
) -> dict[str, str]:
    registry = registry or ContentIdentityRegistry()
    unique_rows: dict[str, dict[str, Any]] = {}
    case_groups: dict[str, list[str]] = {}
    reasons: dict[str, str] = {}
    case_identities = _resolved_clinical_case_identities(rows, registry)

    for index, row in enumerate(rows):
        try:
            source_key = _question_source_key(row, index, registry)
        except ValueError as error:
            source_key = f"invalid-row-{index}"
            reasons[source_key] = str(error)
            continue
        if source_key in unique_rows:
            continue
        unique_rows[source_key] = row
        case_key = case_identities.get(source_key)
        if case_key is not None:
            case_groups.setdefault(case_key, []).append(source_key)

        question_text = (
            clean_to_pure_text(_text(first_string(row, "text", "Text", "question")))
            or ""
        )
        answer = _normalized_answer_contract(row)
        reason = _university_provenance_mismatch_reason(row, pack_id)
        reason = reason or _quarantine_reason(
            question_type=answer.response_type,
            question_text=question_text,
            options=list(answer.options),
            correct=set(answer.correct_option_labels),
            hints=list(answer.combination_choices),
            saq_answers=set(answer.saq_answers),
        )
        placement, curriculum_reason = _resolve_curriculum_placement(
            row,
            taxonomy,
            registry,
        )
        reason = reason or curriculum_reason
        if reason is None:
            occurrences = _exam_occurrences_for_row(row, pack_id)
            unresolved_occurrences = [
                occurrence.raw_tag
                for occurrence in occurrences
                if _exam_source_for_occurrence(row, occurrence, pack_id) is None
            ]
            if not occurrences and not allow_missing_exam_occurrences:
                reason = "missing canonical exam source occurrence"
            elif unresolved_occurrences:
                reason = (
                    "exam occurrence with ambiguous source: "
                    + ", ".join(unresolved_occurrences[:3])
                )
        if reason is not None:
            reasons[source_key] = reason

    for case_key, child_keys in case_groups.items():
        invalid_child = next((key for key in child_keys if key in reasons), None)
        if invalid_child is not None:
            child_reason = reasons[invalid_child]
            for child_key in child_keys:
                reasons.setdefault(
                    child_key,
                    "clinical case cascade from invalid child "
                    f"({child_reason})",
                )
            continue
        declared_totals = {
            total
            for key in child_keys
            if (
                total := _parse_case_order_label(
                    unique_rows[key].get("casClinik")
                )[1]
            )
            is not None
        }
        if len(declared_totals) > 1:
            case_reason = (
                "clinical case has conflicting declared question counts "
                f"({', '.join(str(value) for value in sorted(declared_totals))})"
            )
            for child_key in child_keys:
                reasons[child_key] = case_reason
            continue
        if declared_totals:
            declared_total = next(iter(declared_totals))
            actual_total = len(child_keys)
            if declared_total != actual_total:
                case_reason = (
                    "clinical case declared question count mismatch "
                    f"(declared {declared_total}, found {actual_total})"
                )
                for child_key in child_keys:
                    reasons[child_key] = case_reason
                continue
        has_context = any(
            _clinical_case_vignette(unique_rows[key])
            or _text(first_string(unique_rows[key], "caseTitle", "clinicalCaseTitle"))
            for key in child_keys
        )
        if not has_context:
            for child_key in child_keys:
                reasons[child_key] = (
                    "clinical case without a vignette or meaningful title"
                )

    return reasons


def _analyze_source_quality(
    rows: list[dict[str, Any]],
    taxonomy: CurriculumTaxonomy | None = None,
    registry: ContentIdentityRegistry | None = None,
    quarantine_plan: dict[str, str] | None = None,
    *,
    pack_id: str | None = None,
    allow_missing_exam_occurrences: bool = False,
) -> SourceQualityReport:
    report = SourceQualityReport()
    taxonomy = taxonomy or CurriculumTaxonomy.empty()
    registry = registry or ContentIdentityRegistry()
    if quarantine_plan is None:
        quarantine_plan = _build_quarantine_plan(
            rows,
            taxonomy,
            registry,
            pack_id=pack_id,
            allow_missing_exam_occurrences=allow_missing_exam_occurrences,
        )
    seen: set[str] = set()
    case_types: dict[str, set[str]] = {}
    case_identities = _resolved_clinical_case_identities(rows, registry)
    for index, row in enumerate(rows):
        source_key = _question_source_key(row, index, registry)
        sample = f"Row {index} (ID: {_question_external_id(row, index)})"
        if source_key in seen:
            report.record(
                "observations",
                "Duplicate source memberships deduplicated",
                sample,
            )
            continue
        seen.add(source_key)

        raw_text = first_string(row, "text", "Text", "question")
        answer = _normalized_answer_contract(row)
        quarantine_reason = quarantine_plan.get(source_key)
        if quarantine_reason is not None:
            report.record("quarantines", quarantine_reason, sample)
            continue

        if contains_html_markup(raw_text):
            report.record(
                "transformations",
                "Question HTML converted to structured text",
                sample,
            )
        placement, _ = _resolve_curriculum_placement(row, taxonomy, registry)
        if placement and placement.matched_by_alias:
            report.record(
                "transformations",
                "Category matched to curriculum by normalized alias",
                sample,
            )
        if placement and placement.general_fallback:
            report.record(
                "transformations",
                "Valid category-level content mapped to General subcategory",
                sample,
            )
        if answer.reclassified_scq:
            report.record(
                "transformations",
                "SCQ with multiple answer keys reclassified as MCQ",
                sample,
            )
        if (
            answer.response_type != "saq"
            and _explicit_saq_answer_values(row)
        ):
            report.record(
                "transformations",
                "Non-SAQ accepted-answer metadata ignored",
                sample,
            )
        occurrences = _exam_occurrences_for_row(row, pack_id)
        occurrence_sources = {
            source
            for occurrence in occurrences
            if (source := _exam_source_for_occurrence(row, occurrence, pack_id))
            is not None
        }
        if not occurrences:
            report.record(
                "observations",
                "Questions without exam occurrences",
                sample,
            )
        if len(occurrence_sources) > 1:
            report.record(
                "observations",
                "Multi-source durable questions",
                sample,
            )
        case_key = case_identities.get(source_key)
        if case_key and answer.response_type:
            case_types.setdefault(case_key, set()).add(answer.response_type)

    incomplete_cases = sum(
        response_types != {"mcq", "scq", "combination", "saq"}
        for response_types in case_types.values()
    )
    if incomplete_cases:
        report.observations[
            "Clinical cases lacking one or more response formats"
        ] = incomplete_cases
    return report


# ─── Import logic ─────────────────────────────────────────────────────────────

def _import_rows(
    conn: sqlite3.Connection,
    rows: list[dict[str, Any]],
    *,
    imported_at: str | None,
    taxonomy: CurriculumTaxonomy | None = None,
    identity_registry: ContentIdentityRegistry | None = None,
    quarantine_plan: dict[str, str] | None = None,
    explanation_profile: str = EXPLANATION_PROFILE_FULL,
    pack_id: str | None = None,
    pack_label: str | None = None,
    allow_missing_exam_occurrences: bool = False,
    canonical_row_indexes: dict[str, int] | None = None,
) -> tuple[
    Summary,
    dict[str, int],
    dict[str, int],
    dict[str, int],
    list[str],
]:
    taxonomy = taxonomy or CurriculumTaxonomy.empty()
    identity_registry = identity_registry or ContentIdentityRegistry()
    canonical_row_indexes = canonical_row_indexes or _select_canonical_row_indexes(
        rows,
        registry=identity_registry,
    )
    canonical_rows = [rows[index] for index in canonical_row_indexes.values()]
    canonical_indexes = frozenset(canonical_row_indexes.values())
    include_option_explanations = _include_option_explanations(explanation_profile)
    include_question_explanations = _include_question_explanations(explanation_profile)
    summary = Summary(source_rows=len(rows), content_version=0)
    summary.duplicate_rows = len(rows) - len(canonical_indexes)
    category_ids: dict[str, int] = {}
    subcategory_ids: dict[str, int] = {}
    case_ids: dict[str, int] = {}
    exam_source_definitions = _exam_source_definitions(pack_id, pack_label)
    _seed_exam_sources(conn, pack_id=pack_id, pack_label=pack_label)
    _seed_exam_dimensions(conn)
    question_ids_by_source_key: dict[str, int] = {}
    source_quiz_ids: dict[str, int] = {}
    tag_ids: dict[str, int] = {}
    case_positions: dict[int, int] = {}

    category_counts: dict[str, int] = {}
    type_counts: dict[str, int] = {}
    exam_source_counts: dict[str, int] = {}
    taxonomy_warnings: list[str] = []
    warned_taxonomy_keys: set[str] = set()
    if quarantine_plan is None:
        quarantine_plan = _build_quarantine_plan(
            canonical_rows,
            taxonomy,
            identity_registry,
            pack_id=pack_id,
            allow_missing_exam_occurrences=allow_missing_exam_occurrences,
        )
    case_identities = _resolved_clinical_case_identities(
        canonical_rows,
        identity_registry,
    )
    case_payloads = _resolved_clinical_case_payloads(
        canonical_rows,
        identity_registry,
        case_identities,
    )
    row_hashes = [_row_hash(row) for row in rows]

    for snapshot in _source_quiz_snapshots(rows, identity_registry, row_hashes):
        cur = conn.execute(
            """
            INSERT INTO source_quizzes (
              source_key, name, type, saved_at_ms, declared_questions_count,
              payload_size, payload_hash, duplicate_of_source_key, order_index
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snapshot.source_key,
                snapshot.name,
                snapshot.type,
                snapshot.saved_at_ms,
                snapshot.declared_questions_count,
                snapshot.payload_size,
                snapshot.payload_hash,
                snapshot.duplicate_of_source_key,
                snapshot.order_index,
            ),
        )
        source_quiz_ids[snapshot.source_key] = int(cur.lastrowid)

    for index in canonical_row_indexes.values():
        row = rows[index]
        source_key = _question_source_key(row, index, identity_registry)

        if source_key in quarantine_plan:
            summary.quarantined_rows += 1
            continue

        question_text = (
            clean_to_pure_text(_text(first_string(row, "text", "Text", "question")))
            or ""
        )
        answer_contract = _normalized_answer_contract(row)
        question_type = answer_contract.response_type
        assert question_type is not None
        options = list(answer_contract.options)
        correct = set(answer_contract.correct_option_labels)
        if answer_contract.reclassified_scq:
            taxonomy_warnings.append(
                "Question type: reclassified QCS with multiple correct options "
                f"as QCM for {source_key}"
            )
        hints = list(answer_contract.combination_choices)

        main_explanation = _text(first_string(row, "explanation", "Exp", "EXP"))
        tag_values = _row_tag_values(row)
        exam_occurrences = list(_exam_occurrences_for_row(row, pack_id))
        declared_year = int_value(row.get("year") or row.get("Year"))
        occurrence_years = {
            occurrence.year
            for occurrence in exam_occurrences
            if occurrence.year is not None
        }
        newest_occurrence_year = (
            max(occurrence_years) if occurrence_years else None
        )
        year_value = newest_occurrence_year
        if (
            declared_year is not None
            and newest_occurrence_year is not None
            and declared_year != newest_occurrence_year
        ):
            taxonomy_warnings.append(
                "Exam year: declared year replaced by newest normalized occurrence "
                f"for {source_key}: {declared_year} -> {newest_occurrence_year}"
            )
        # ── Category ──────────────────────────────────────────────────────────
        placement, placement_reason = _resolve_curriculum_placement(
            row,
            taxonomy,
            identity_registry,
        )
        assert placement is not None, placement_reason
        curriculum_module = placement.module
        category_name = placement.category_name
        category_source_key = placement.category_source_key
        if placement.matched_by_alias:
            if placement.raw_category_source_key not in warned_taxonomy_keys:
                taxonomy_warnings.append(
                    "Category metadata: inferred curriculum mapping by alias for "
                    f"{category_name!r} ({placement.raw_category_source_key}) -> "
                    f"{curriculum_module.source_key}"
                )
                warned_taxonomy_keys.add(placement.raw_category_source_key)
        category_study_level = curriculum_module.study_level
        category_order_index = (
            curriculum_module.study_level * 1000 + curriculum_module.order_index
            if curriculum_module.study_level is not None
            else 1_000_000 + curriculum_module.order_index
        )

        if category_source_key in category_ids:
            category_id = category_ids[category_source_key]
        else:
            cur = conn.execute(
                """
                INSERT INTO categories (
                  name, source_key, order_index, study_level
                ) VALUES (?, ?, ?, ?)
                """,
                (
                    category_name,
                    category_source_key,
                    category_order_index,
                    category_study_level,
                ),
            )
            category_id = cur.lastrowid
            category_ids[category_source_key] = category_id

        # ── Subcategory ───────────────────────────────────────────────────────
        subcategory_name = placement.subcategory_name
        subcategory_source_key = placement.subcategory_source_key

        if subcategory_source_key in subcategory_ids:
            subcategory_id = subcategory_ids[subcategory_source_key]
        else:
            cur = conn.execute(
                """
                INSERT INTO subcategories (
                  category_id, name, source_key, order_index, study_level
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    category_id,
                    subcategory_name,
                    subcategory_source_key,
                    len(subcategory_ids),
                    category_study_level,
                ),
            )
            subcategory_id = cur.lastrowid
            subcategory_ids[subcategory_source_key] = subcategory_id
        conn.execute(
            """
            INSERT OR IGNORE INTO subcategory_sources (subcategory_id, source_name)
            VALUES (?, ?)
            """,
            (
                subcategory_id,
                placement.raw_subcategory_source_key or "<category-level>",
            ),
        )

        language = _text(first_string(row, "language"))
        original_language = _text(first_string(row, "originalLanguage"))
        content_language = _text(first_string(row, "contentLanguage"))

        # ── Clinical case ─────────────────────────────────────────────────────
        case_source_key = case_identities.get(source_key)
        case_payload = (
            case_payloads.get(case_source_key)
            if case_source_key is not None
            else None
        )
        case_order_position, case_order_total, case_order_label = (
            _parse_case_order_label(row.get("casClinik"))
        )
        clinical_case_id: int | None = None
        canonical_case_position: int | None = None
        if case_source_key is not None:
            assert case_payload is not None
            if case_source_key in case_ids:
                clinical_case_id = case_ids[case_source_key]
                conn.execute(
                    """
                    UPDATE clinical_cases
                    SET revision_hash = ?,
                        title = ?,
                        vignette_text = ?,
                        language = ?,
                        declared_questions_count = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        case_payload.revision_hash,
                        case_payload.title,
                        case_payload.vignette_text,
                        case_payload.language,
                        case_payload.declared_questions_count,
                        imported_at,
                        clinical_case_id,
                    ),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO clinical_cases (
                      source_key, revision_hash, title, vignette_text, language,
                      declared_questions_count, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        case_source_key,
                        case_payload.revision_hash,
                        case_payload.title,
                        case_payload.vignette_text,
                        case_payload.language,
                        case_payload.declared_questions_count,
                        imported_at,
                        imported_at,
                    ),
                )
                clinical_case_id = cur.lastrowid
                case_ids[case_source_key] = clinical_case_id
            canonical_case_position = case_positions.get(clinical_case_id, 0)
            case_positions[clinical_case_id] = canonical_case_position + 1

        # ── Question ──────────────────────────────────────────────────────────
        category_counts[category_name] = category_counts.get(category_name, 0) + 1
        type_counts[question_type] = type_counts.get(question_type, 0) + 1
        occurrence_source_codes = {
            source_code
            for occurrence in exam_occurrences
            if (source_code := _exam_source_for_occurrence(row, occurrence, pack_id))
            is not None
        }
        exam_source_labels = dict(exam_source_definitions)
        for occurrence_source_code in occurrence_source_codes:
            occurrence_source_label = exam_source_labels[occurrence_source_code]
            exam_source_counts[occurrence_source_label] = (
                exam_source_counts.get(occurrence_source_label, 0) + 1
            )
        if not occurrence_source_codes:
            exam_source_counts["No exam occurrence"] = (
                exam_source_counts.get("No exam occurrence", 0) + 1
            )

        main_explanation_id: int | None = None
        question_revision_hash = _question_revision_hash_for_row(
            row,
            taxonomy=taxonomy,
            registry=identity_registry,
            case_source_key=case_source_key,
            case_revision_hash=case_payload.revision_hash
            if case_payload is not None
            else None,
            explanation_profile=explanation_profile,
            case_position=canonical_case_position,
        )

        cur = conn.execute(
            """
            INSERT INTO questions (
              source_key, revision_hash, text, subcategory_id, response_type,
              latest_exam_year, clinical_case_id,
              case_position, source_order_label, language, original_language,
              content_language, hint, position, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source_key,
                question_revision_hash,
                question_text,
                subcategory_id,
                question_type,
                year_value,
                clinical_case_id,
                canonical_case_position,
                case_order_label,
                language,
                original_language,
                content_language,
                " ".join(hints) if hints else None,
                summary.questions,
                imported_at,
                imported_at,
            ),
        )
        question_id = cur.lastrowid
        question_ids_by_source_key[source_key] = question_id
        summary.questions += 1

        seen_occurrences: set[
            tuple[str | None, str | None, int | None, str, str | None, int | None]
        ] = set()
        for occurrence in exam_occurrences:
            exam_source_code = _exam_source_for_occurrence(row, occurrence, pack_id)
            assert exam_source_code is not None
            occurrence_key = (
                exam_source_code,
                occurrence.family,
                occurrence.exam_number,
                occurrence.session_kind,
                occurrence.institution,
                occurrence.year,
            )
            if occurrence_key in seen_occurrences:
                continue
            seen_occurrences.add(occurrence_key)
            conn.execute(
                """
                INSERT INTO question_exam_occurrences (
                  fingerprint, question_id, source_code, family_code,
                  exam_number, session_kind_code, institution_code, exam_year, raw_tag,
                  normalization_status, parser_version
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    _occurrence_fingerprint(
                        question_source_key=source_key,
                        source_code=exam_source_code,
                        occurrence=occurrence,
                    ),
                    question_id,
                    exam_source_code,
                    occurrence.family,
                    occurrence.exam_number,
                    occurrence.session_kind,
                    occurrence.institution,
                    occurrence.year,
                    occurrence.raw_tag,
                    occurrence.normalization_status,
                    occurrence.parser_version,
                ),
            )
            summary.exam_occurrences += 1

        # Populate full-text search table
        conn.execute(
            "INSERT INTO questions_fts (question_id, text) VALUES (?, ?)",
            (question_id, question_text),
        )

        # ── Options ───────────────────────────────────────────────────────────
        for option_index, option in enumerate(options):
            label = str(option["label"])
            cur = conn.execute(
                """
                INSERT INTO question_options (question_id, label, text, is_correct, order_index)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    question_id,
                    label,
                    clean_to_pure_text(_text(str(option["text"]))) or "",
                    1 if label in correct or option.get("isCorrect") else 0,
                    option_index,
                ),
            )
            option_id = cur.lastrowid
            summary.options += 1

            option_explanation = _text(option.get("explanation"))
            if include_option_explanations and option_explanation:
                explanation_id = _insert_explanation(
                    conn,
                    option_explanation,
                    language=content_language or language or original_language,
                )
                conn.execute(
                    """
                    INSERT INTO option_explanations (option_id, explanation_id, position)
                    VALUES (?, ?, 0)
                    """,
                    (option_id, explanation_id),
                )

        # ── Combination choices ───────────────────────────────────────────────
        if question_type == "combination":
            correct_combination = normalize_combination("".join(sorted(correct)))
            for choice_index, choice in enumerate(hints):
                normalized = normalize_combination(choice)
                if not normalized:
                    continue
                labels = sorted(correct_letter_set(normalized))
                conn.execute(
                    """
                    INSERT INTO combination_choices (
                      question_id, combination, is_correct, option_labels_json, order_index
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        question_id,
                        normalized,
                        1 if normalized == correct_combination else 0,
                        json.dumps(labels, ensure_ascii=False),
                        choice_index,
                    ),
                )
                summary.choices += 1

        # ── Main explanation ──────────────────────────────────────────────────
        if include_question_explanations and main_explanation:
            main_explanation_id = _insert_explanation(
                conn,
                main_explanation,
                language=content_language or language or original_language,
            )
            conn.execute(
                """
                INSERT INTO question_explanations (question_id, explanation_id, position)
                VALUES (?, ?, 0)
                """,
                (question_id, main_explanation_id),
            )
            _insert_explanation_citations(
                conn,
                main_explanation_id,
                row.get("explanationCitations"),
            )

        _insert_imported_stats(
            conn,
            question_id=question_id,
            value=row.get("optionStats"),
        )

        # ── Tags ──────────────────────────────────────────────────────────────
        linked_tag_ids: set[int] = set()
        for tag_index, value in enumerate(tag_values):
            normalized = _normalize_tag(value)
            tag_slug = normalized["slug"]
            if tag_slug in tag_ids:
                tag_id = tag_ids[tag_slug]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO tags (name, slug, type, order_index)
                    VALUES (?, ?, ?, ?)
                    """,
                    (
                        normalized["name"],
                        normalized["slug"],
                        normalized["type"],
                        len(tag_ids),
                    ),
                )
                tag_id = cur.lastrowid
                tag_ids[tag_slug] = tag_id
            if tag_id in linked_tag_ids:
                continue
            linked_tag_ids.add(tag_id)
            conn.execute(
                """
                INSERT INTO question_tags (question_id, tag_id, position)
                VALUES (?, ?, ?)
                """,
                (question_id, tag_id, tag_index),
            )

        # ── Media ─────────────────────────────────────────────────────────────
        media_refs = [
            *[("question", v) for v in _clean_list(row.get("Image"))],
            *[("question", v) for v in _clean_list(row.get("imageFilenames"))],
            *(
                [("explanation", v) for v in _clean_list(row.get("explanationImage"))]
                if include_question_explanations
                else []
            ),
            *(
                [
                    ("explanation", v)
                    for v in _clean_list(row.get("explanationImageFilenames"))
                ]
                if include_question_explanations
                else []
            ),
        ]
        for media_index, (role, value) in enumerate(media_refs):
<<<<<<< HEAD
            is_url = bool(re.match(r"^https?://", value, flags=re.IGNORECASE))
=======
            is_url = bool(re.match(r"^https?://", value, flags=re.I))
>>>>>>> origin/main
            
            cur = conn.execute(
                """
                INSERT INTO media (filename, url, type, original_value)
                VALUES (?, ?, ?, ?)
                """,
                (value, value if is_url else None, role, value),
            )
            media_id = cur.lastrowid

            conn.execute(
                """
                INSERT INTO media_attachments (
                  media_id, question_id, explanation_id, role, order_index,
                  created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id,
                    question_id if role == "question" else None,
                    main_explanation_id if role == "explanation" else None,
                    role,
                    media_index,
                    imported_at,
                    imported_at,
                ),
            )
            if role == "question":
                conn.execute(
                    """
                    INSERT OR IGNORE INTO question_media (question_id, media_id)
                    VALUES (?, ?)
                    """,
                    (question_id, media_id),
                )
            elif main_explanation_id is not None:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO explanation_media (explanation_id, media_id)
                    VALUES (?, ?)
                    """,
                    (main_explanation_id, media_id),
                )
            summary.media += 1

    membership_slots: dict[tuple[str, int], tuple[str, str, int]] = {}
    for index, membership_row in enumerate(rows):
        source_key = _question_source_key(membership_row, index, identity_registry)
        source_quiz_key = _source_quiz_source_key(
            membership_row,
            identity_registry,
        )
        if source_quiz_key is None:
            continue
        ordinal = _row_source_quiz_ordinal(membership_row, index)
        slot = (source_quiz_key, ordinal)
        membership = (source_key, row_hashes[index], index)
        existing = membership_slots.get(slot)
        if existing is not None:
            if existing[:2] != membership[:2]:
                raise SystemExit(
                    "Source quiz ordinal collision has conflicting memberships: "
                    f"{source_quiz_key} ordinal {ordinal} at rows "
                    f"{existing[2]} and {index}"
                )
            continue
        membership_slots[slot] = membership
        question_id = question_ids_by_source_key.get(source_key)
        if question_id is None:
            continue
        _insert_source_quiz_membership(
            conn,
            source_quiz_id=source_quiz_ids[source_quiz_key],
            question_id=question_id,
            question_source_key=source_key,
            ordinal=ordinal,
            row=membership_row,
            row_hash=row_hashes[index],
        )

    _stabilize_subcategory_order(conn)

    # ── Compute question counts ────────────────────────────────────────────────
    conn.execute(
        """
        UPDATE subcategories
        SET questions_count = (
          SELECT count(*) FROM questions q WHERE q.subcategory_id = subcategories.id
        )
        """
    )
    conn.execute(
        """
        UPDATE categories
        SET questions_count = (
          SELECT count(*)
          FROM subcategories s
          JOIN questions q ON q.subcategory_id = s.id
          WHERE s.category_id = categories.id
        )
        """
    )

    # ── Final summary counts ───────────────────────────────────────────────────
    summary.categories = _count(conn, "categories")
    summary.subcategories = _count(conn, "subcategories")
    summary.clinical_cases = _count(conn, "clinical_cases")
    summary.questions = _count(conn, "questions")
    summary.options = _count(conn, "question_options")
    summary.choices = _count(conn, "combination_choices")
    summary.saq_answers = _count(conn, "saq_answers")
    summary.tags = _count(conn, "question_tags")
    summary.exam_occurrences = _count(conn, "question_exam_occurrences")
    summary.media = _count(conn, "media")

    return (
        summary,
        type_counts,
        category_counts,
        exam_source_counts,
        taxonomy_warnings,
    )


def _stabilize_subcategory_order(conn: sqlite3.Connection) -> None:
    rows = conn.execute(
        "SELECT id, category_id, name, source_key FROM subcategories"
    ).fetchall()
    by_category: dict[int, list[tuple[int, str, str]]] = {}
    for subcategory_id, category_id, name, source_key in rows:
        by_category.setdefault(int(category_id), []).append(
            (int(subcategory_id), str(name), str(source_key or ""))
        )
    for items in by_category.values():
        items.sort(key=lambda item: (_normalized_lookup(item[1]), item[2]))
        conn.executemany(
            "UPDATE subcategories SET order_index = ? WHERE id = ?",
            [(order_index, item[0]) for order_index, item in enumerate(items)],
        )


# ─── Build audit ──────────────────────────────────────────────────────────────

def _audit_database(
    conn: sqlite3.Connection,
    *,
    pack_id: str | None = None,
    allow_missing_exam_occurrences: bool = False,
) -> BuildAuditResult:
    audit = BuildAuditResult()
    externat_source_code = _exam_source_code("externat", pack_id)
    residanat_source_code = _exam_source_code("residanat", pack_id)

    checks = [
        (
            "Database contains no questions",
            "SELECT CASE WHEN count(*) = 0 THEN 1 ELSE 0 END FROM questions",
        ),
        (
            "Empty question text",
            "SELECT count(*) FROM questions WHERE trim(COALESCE(text, '')) = ''",
        ),
        (
            "MCQ / SCQ questions with fewer than two options",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.response_type IN ('mcq', 'scq')
              AND (SELECT count(*) FROM question_options o
                   WHERE o.question_id = q.id) < 2
            """,
        ),
        (
            "MCQ questions without any correct option",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.response_type = 'mcq'
              AND NOT EXISTS (
                SELECT 1
                FROM question_options o
                WHERE o.question_id = q.id
                  AND COALESCE(o.is_correct, 0) != 0
              )
            """,
        ),
        (
            "SCQ questions without exactly one correct option",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.response_type = 'scq'
              AND (
                SELECT count(*)
                FROM question_options o
                WHERE o.question_id = q.id
                  AND COALESCE(o.is_correct, 0) != 0
              ) != 1
            """,
        ),
        (
            "Combination questions without at least two choices",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.response_type = 'combination'
              AND (SELECT count(*) FROM combination_choices ch
                   WHERE ch.question_id = q.id) < 2
            """,
        ),
        (
            "Combination questions without exactly one correct choice",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.response_type = 'combination'
              AND (SELECT count(*) FROM combination_choices ch
                   WHERE ch.question_id = q.id AND ch.is_correct != 0) != 1
            """,
        ),
        (
            "SAQ accepted-answer rows present",
            """
            SELECT count(*)
            FROM saq_answers s
            JOIN questions q ON q.id = s.question_id
            WHERE q.response_type = 'saq'
            """,
        ),
        (
            "SAQ answers attached to non-SAQ questions",
            """
            SELECT count(*)
            FROM saq_answers s
            JOIN questions q ON q.id = s.question_id
            WHERE q.response_type != 'saq'
            """,
        ),
        (
            "FTS row count differs from questions row count",
            """
            SELECT abs(
              (SELECT count(*) FROM questions_fts) -
              (SELECT count(*) FROM questions)
            )
            """,
        ),
        (
            "Unsupported question types",
            """
            SELECT count(*)
            FROM questions
            WHERE response_type NOT IN ('mcq', 'scq', 'combination', 'saq')
            """,
        ),
        (
            "Questions missing required identity or taxonomy",
            """
            SELECT count(*)
            FROM questions
            WHERE trim(source_key) = ''
               OR subcategory_id IS NULL
            """,
        ),
        (
            "Curriculum rows missing durable source keys",
            """
            SELECT
              (SELECT count(*) FROM categories
               WHERE source_key IS NULL OR trim(source_key) = '')
              +
              (SELECT count(*) FROM subcategories
               WHERE source_key IS NULL OR trim(source_key) = '')
            """,
        ),
        (
            "Clinical cases missing durable source keys",
            """
            SELECT count(*) FROM clinical_cases
            WHERE source_key IS NULL OR trim(source_key) = ''
            """,
        ),
        (
            "Source quizzes missing durable source keys",
            """
            SELECT count(*) FROM source_quizzes
            WHERE source_key IS NULL OR trim(source_key) = ''
            """,
        ),
        (
            "Unsupported exam occurrence values",
            """
            SELECT count(*)
            FROM question_exam_occurrences
            WHERE (family_code IS NOT NULL AND family_code NOT IN (
              'biologie', 'clinique', 'dossiers_cliniques', 'emd', 'p',
              's', 'uei', 'uet'
            ))
               OR session_kind_code NOT IN ('regular', 'synthese', 'rattrapage')
               OR normalization_status NOT IN (
                 'parsed', 'partial', 'manual_review'
               )
               OR parser_version != 3
            """,
        ),
        (
            "Occurrence family disagrees with its source domain",
            f"""
            SELECT count(*)
            FROM question_exam_occurrences
            WHERE (family_code IN ('p', 'emd', 's', 'uei', 'uet')
                   AND source_code != '{externat_source_code}')
               OR (family_code IN (
                     'biologie', 'clinique', 'dossiers_cliniques'
                   ) AND source_code != '{residanat_source_code}')
            """,
        ),
        (
            "Latest exam-year cache differs from occurrences",
            """
            SELECT count(*)
            FROM questions q
            WHERE q.latest_exam_year IS NOT (
              SELECT max(o.exam_year)
              FROM question_exam_occurrences o
              WHERE o.question_id = q.id
            )
            """,
        ),
        (
            "Questions without a canonical exam-source occurrence",
            """
            SELECT count(*)
            FROM questions q
            WHERE NOT EXISTS (
              SELECT 1 FROM question_exam_occurrences o
              WHERE o.question_id = q.id
            )
            """,
        ),
        (
            "Clinical cases with non-contiguous positions",
            """
            SELECT count(*)
            FROM (
              SELECT clinical_case_id
              FROM questions
              WHERE clinical_case_id IS NOT NULL
              GROUP BY clinical_case_id
              HAVING min(case_position) != 0
                 OR max(case_position) != count(*) - 1
                 OR count(DISTINCT case_position) != count(*)
            )
            """,
        ),
        (
            "Clinical case declared question counts differ from actual children",
            """
            SELECT count(*)
            FROM clinical_cases c
            WHERE c.declared_questions_count IS NOT NULL
              AND c.declared_questions_count != (
                SELECT count(*)
                FROM questions q
                WHERE q.clinical_case_id = c.id
              )
            """,
        ),
        (
            "Clinical cases without child questions",
            """
            SELECT count(*)
            FROM clinical_cases c
            WHERE NOT EXISTS (
              SELECT 1 FROM questions q WHERE q.clinical_case_id = c.id
            )
            """,
        ),
        (
            "Stored subcategory question counts differ from recomputed counts",
            """
            SELECT count(*)
            FROM subcategories s
            WHERE COALESCE(s.questions_count, -1) != (
              SELECT count(*) FROM questions q WHERE q.subcategory_id = s.id
            )
            """,
        ),
        (
            "Stored category question counts differ from recomputed counts",
            """
            SELECT count(*)
            FROM categories c
            WHERE COALESCE(c.questions_count, -1) != (
              SELECT count(*)
              FROM subcategories s
              JOIN questions q ON q.subcategory_id = s.id
              WHERE s.category_id = c.id
            )
            """,
        ),
    ]

    for label, sql in checks:
        count = _scalar_int(conn, sql)
        if (
            label == "Questions without a canonical exam-source occurrence"
            and allow_missing_exam_occurrences
        ):
            if count:
                audit.warnings.append(
                    "Questions without a canonical exam-source occurrence "
                    f"allowed by policy: {count}"
                )
            continue
        if count:
            audit.errors.append(f"{label}: {count}")

    for label, table, column in (
        ("Question text contains residual HTML", "questions", "text"),
        ("Question hints contain residual HTML", "questions", "hint"),
        ("Option text contains residual HTML", "question_options", "text"),
        ("Explanations contain residual HTML", "explanations", "text"),
        (
            "Clinical vignettes contain residual HTML",
            "clinical_cases",
            "vignette_text",
        ),
        ("QROC answers contain residual HTML", "saq_answers", "expected_answer"),
    ):
        count = _count_residual_html(conn, table, column)
        if count:
            audit.errors.append(f"{label}: {count}")

    for table in (
        "questions",
        "categories",
        "subcategories",
        "clinical_cases",
        "source_quizzes",
    ):
        count = _count_invalid_values(conn, table, "source_key", is_uuid)
        if count:
            audit.errors.append(f"{table}.source_key values are not UUIDs: {count}")

    for table in ("questions", "clinical_cases"):
        count = _count_invalid_values(conn, table, "revision_hash", is_sha256)
        if count:
            audit.errors.append(
                f"{table}.revision_hash values are not SHA-256 hashes: {count}"
            )

    missing_study_levels = _scalar_int(
        conn,
        "SELECT count(*) FROM categories WHERE study_level IS NULL",
    )
    if missing_study_levels:
        audit.warnings.append(
            f"Categories without curriculum study level: {missing_study_levels}"
        )

    manual_review_occurrences = _scalar_int(
        conn,
        """
        SELECT count(*)
        FROM question_exam_occurrences
        WHERE normalization_status = 'manual_review'
        """,
    )
    if manual_review_occurrences:
        audit.warnings.append(
            "Exam occurrences retained for manual review: "
            f"{manual_review_occurrences}"
        )

    quick_check = conn.execute("PRAGMA quick_check").fetchone()
    if quick_check is None or quick_check[0] != "ok":
        audit.errors.append(
            f"Database quick check failed: {quick_check[0] if quick_check else 'no result'}"
        )
    foreign_key_rows = conn.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_rows:
        audit.errors.append(f"Foreign-key violations: {len(foreign_key_rows)}")

    for label, sql in _orphan_checks().items():
        count = _scalar_int(conn, sql)
        if count:
            audit.errors.append(f"{label}: {count}")

    for index_name in _critical_indexes():
        exists = _scalar_int(
            conn,
            "SELECT count(*) FROM sqlite_master WHERE type = 'index' AND name = ?",
            (index_name,),
        )
        if not exists:
            audit.errors.append(f"Missing critical index: {index_name}")

    return audit


def _count_residual_html(
    conn: sqlite3.Connection,
    table: str,
    column: str,
) -> int:
    rows = conn.execute(
        f"SELECT {column} FROM {table} "
        f"WHERE {column} LIKE '%<%' AND {column} LIKE '%>%'"
    )
    return sum(1 for (value,) in rows if contains_html_markup(value))


def _count_invalid_values(
    conn: sqlite3.Connection,
    table: str,
    column: str,
    predicate: Any,
) -> int:
    rows = conn.execute(f"SELECT {column} FROM {table}")
    return sum(1 for (value,) in rows if not predicate(str(value or "")))


def _orphan_checks() -> dict[str, str]:
    return {
        "Options with missing questions": """
            SELECT count(*)
            FROM question_options o
            LEFT JOIN questions q ON q.id = o.question_id
            WHERE q.id IS NULL
        """,
        "Combination choices with missing questions": """
            SELECT count(*)
            FROM combination_choices ch
            LEFT JOIN questions q ON q.id = ch.question_id
            WHERE q.id IS NULL
        """,
        "SAQ answers with missing questions": """
            SELECT count(*)
            FROM saq_answers s
            LEFT JOIN questions q ON q.id = s.question_id
            WHERE q.id IS NULL
        """,
        "Question tags with missing questions or tags": """
            SELECT count(*)
            FROM question_tags qt
            LEFT JOIN questions q ON q.id = qt.question_id
            LEFT JOIN tags t ON t.id = qt.tag_id
            WHERE q.id IS NULL OR t.id IS NULL
        """,
        "Exam occurrences with missing dimension references": """
            SELECT count(*)
            FROM question_exam_occurrences qeo
            LEFT JOIN questions q ON q.id = qeo.question_id
            LEFT JOIN exam_sources es ON es.code = qeo.source_code
            LEFT JOIN exam_families ef ON ef.code = qeo.family_code
            LEFT JOIN exam_session_kinds esk ON esk.code = qeo.session_kind_code
            LEFT JOIN exam_institutions ei ON ei.code = qeo.institution_code
            WHERE q.id IS NULL
               OR es.code IS NULL
               OR (qeo.family_code IS NOT NULL AND ef.code IS NULL)
               OR esk.code IS NULL
               OR (qeo.institution_code IS NOT NULL AND ei.code IS NULL)
        """,
        "Question explanations with missing questions or explanations": """
            SELECT count(*)
            FROM question_explanations qe
            LEFT JOIN questions q ON q.id = qe.question_id
            LEFT JOIN explanations e ON e.id = qe.explanation_id
            WHERE q.id IS NULL OR e.id IS NULL
        """,
        "Option explanations with missing options or explanations": """
            SELECT count(*)
            FROM option_explanations oe
            LEFT JOIN question_options o ON o.id = oe.option_id
            LEFT JOIN explanations e ON e.id = oe.explanation_id
            WHERE o.id IS NULL OR e.id IS NULL
        """,
        "Explanation citations with missing explanations": """
            SELECT count(*)
            FROM explanation_citations ec
            LEFT JOIN explanations e ON e.id = ec.explanation_id
            WHERE e.id IS NULL
        """,
        "Question media links with missing rows": """
            SELECT count(*)
            FROM question_media qm
            LEFT JOIN questions q ON q.id = qm.question_id
            LEFT JOIN media m ON m.id = qm.media_id
            WHERE q.id IS NULL OR m.id IS NULL
        """,
        "Explanation media links with missing rows": """
            SELECT count(*)
            FROM explanation_media em
            LEFT JOIN explanations e ON e.id = em.explanation_id
            LEFT JOIN media m ON m.id = em.media_id
            WHERE e.id IS NULL OR m.id IS NULL
        """,
        "Media attachments with missing rows": """
            SELECT count(*)
            FROM media_attachments ma
            LEFT JOIN media m ON m.id = ma.media_id
            LEFT JOIN questions q ON q.id = ma.question_id
            LEFT JOIN explanations e ON e.id = ma.explanation_id
            WHERE m.id IS NULL
               OR (ma.question_id IS NOT NULL AND q.id IS NULL)
               OR (ma.explanation_id IS NOT NULL AND e.id IS NULL)
        """,
        "Imported question stats with missing questions": """
            SELECT count(*)
            FROM imported_question_stats iqs
            LEFT JOIN questions q ON q.id = iqs.question_id
            WHERE q.id IS NULL
        """,
        "Imported option stats with missing questions": """
            SELECT count(*)
            FROM imported_option_stats ios
            LEFT JOIN questions q ON q.id = ios.question_id
            WHERE q.id IS NULL
        """,
        "Source quiz question links with missing rows": """
            SELECT count(*)
            FROM source_quiz_questions sqq
            LEFT JOIN source_quizzes sq ON sq.id = sqq.source_quiz_id
            LEFT JOIN questions q ON q.id = sqq.question_id
            WHERE sq.id IS NULL
               OR q.id IS NULL
               OR sqq.question_source_key != q.source_key
        """,
        "Questions with invalid taxonomy": """
            SELECT count(*)
            FROM questions q
            LEFT JOIN subcategories s ON s.id = q.subcategory_id
            LEFT JOIN categories c ON c.id = s.category_id
            WHERE s.id IS NULL OR c.id IS NULL
        """,
        "Questions with invalid clinical case": """
            SELECT count(*)
            FROM questions q
            LEFT JOIN clinical_cases c ON c.id = q.clinical_case_id
            WHERE q.clinical_case_id IS NOT NULL AND c.id IS NULL
        """,
    }


def _critical_indexes() -> list[str]:
    return [
        "idx_questions_subcategory_format_case",
        "idx_questions_latest_year_source",
        "idx_questions_position_id",
        "idx_case_question_position",
        "idx_occurrence_filter",
        "idx_occurrence_question",
        "idx_occurrence_year_question",
        "idx_question_options_question_id",
        "idx_combination_choices_question_id",
        "idx_saq_answers_question",
        "idx_media_attachments_media",
        "idx_option_explanations_explanation",
        "idx_question_explanations_explanation",
        "idx_question_tags_tag",
        "idx_question_tags_tag_question",
        "idx_explanation_citations_explanation_order",
        "idx_source_quiz_questions_quiz_order",
        "idx_categories_study_order",
        "idx_subcategories_category_study_order",
    ]


def _scalar_int(
    conn: sqlite3.Connection,
    sql: str,
    params: tuple[Any, ...] = (),
) -> int:
    row = conn.execute(sql, params).fetchone()
    if row is None or row[0] is None:
        return 0
    return int(row[0])


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _seed_exam_sources(
    conn: sqlite3.Connection,
    *,
    pack_id: str | None = None,
    pack_label: str | None = None,
) -> dict[str, int]:
    ids: dict[str, int] = {}
    for order_index, (code, label) in enumerate(
        _exam_source_definitions(pack_id, pack_label)
    ):
        cur = conn.execute(
            """
            INSERT INTO exam_sources (code, label, order_index)
            VALUES (?, ?, ?)
            """,
            (code, label, order_index),
        )
        ids[code] = int(cur.lastrowid)
    return ids


def _seed_exam_dimensions(conn: sqlite3.Connection) -> None:
    conn.executemany(
        """
        INSERT INTO exam_families (code, label, numbered, order_index)
        VALUES (?, ?, ?, ?)
        """,
        [
            (code, label, numbered, order_index)
            for order_index, (code, label, numbered) in enumerate(
                EXAM_FAMILY_DEFINITIONS
            )
        ],
    )
    conn.executemany(
        """
        INSERT INTO exam_session_kinds (code, label, order_index)
        VALUES (?, ?, ?)
        """,
        [
            (code, label, order_index)
            for order_index, (code, label) in enumerate(
                EXAM_SESSION_KIND_DEFINITIONS
            )
        ],
    )
    conn.executemany(
        """
        INSERT INTO exam_institutions (code, label, order_index)
        VALUES (?, ?, ?)
        """,
        [
            (code, label, order_index)
            for order_index, (code, label) in enumerate(
                EXAM_INSTITUTION_DEFINITIONS
            )
        ],
    )


def _infer_exam_source(
    row: dict[str, Any],
    *,
    curriculum_module: CurriculumModule | None = None,
    pack_id: str | None = None,
    pack_label: str | None = None,
) -> tuple[str | None, str | None]:
    values = _row_exam_source_values(row)
    if _explicit_university_provenance_mismatches(row, pack_id)[0]:
        return None, None

    source_text = " ".join(_ascii_key(value) for value in values)
    if not source_text:
        return None, None
    has_externat = "externat" in source_text
    has_residanat = "residanat" in source_text
    if has_externat and has_residanat:
        return None, None
    source_labels = dict(_exam_source_definitions(pack_id, pack_label))
    if has_externat:
        code = _exam_source_code("externat", pack_id)
        return code, source_labels[code]
    if has_residanat:
        code = _exam_source_code("residanat", pack_id)
        return code, source_labels[code]

    family_hints: set[str] = set()
    for value in _row_tag_values(row):
        occurrence = _parse_exam_occurrence(value)
        if occurrence is None:
            continue
        if occurrence.family in EXTERNAT_OCCURRENCE_FAMILIES:
            family_hints.add("externat_alger")
        elif occurrence.family in RESIDANAT_OCCURRENCE_FAMILIES:
            family_hints.add("residanat_alger")
    if family_hints == {"externat_alger"}:
        code = _exam_source_code("externat", pack_id)
        return code, source_labels[code]
    if family_hints == {"residanat_alger"}:
        code = _exam_source_code("residanat", pack_id)
        return code, source_labels[code]
    return None, None


def _insert_explanation(
    conn: sqlite3.Connection,
    text: str,
    *,
    language: str | None = None,
    format: str = "markdown",
) -> int:
    cleaned = clean_to_markdown(text) or ""
    cur = conn.execute(
        """
        INSERT INTO explanations (text, language, format) VALUES (?, ?, ?)
        """,
        (cleaned, language, format),
    )
    return cur.lastrowid


def _question_source_key(
    row: dict[str, Any],
    index: int,
    registry: ContentIdentityRegistry | None = None,
) -> str:
    registry = registry or ContentIdentityRegistry()
    external_id = _question_external_id(row, index)
    return question_uuid(registry.source_authority, external_id)


def _question_external_id(row: dict[str, Any], index: int) -> str:
    external_id = _required_identity_component_or_none(row, "id", "sourceId", "source_id")
    if external_id is None:
        raise ValueError(
            f"Row {index} is missing required external question id "
            "(id/sourceId/source_id)."
        )
    return external_id


def _required_identity_component_or_none(
    row: dict[str, Any],
    *keys: str,
) -> str | None:
    for key in keys:
        if key not in row:
            continue
        value = row.get(key)
        if isinstance(value, str) and not value.strip():
            continue
        if value is None:
            continue
        return canonical_component(value)
    return None


def _row_tag_values(row: dict[str, Any]) -> list[str]:
    return list(
        dict.fromkeys(
            value
            for key in ("Tag", "tag", "Tags", "tags")
            for value in _clean_list(row.get(key))
        )
    )


def _parse_exam_occurrence(value: str) -> ExamOccurrence | None:
    raw_tag = str(value)
    normalized = _normalized_lookup(raw_tag)
    if not normalized:
        return None

    family: str | None = None
    exam_number: int | None = None
    session_kind = "regular"
    institution = "ensm" if re.search(r"\bensm\b", normalized) else None

    if re.search(r"\bdossiers? cliniques?\b", normalized):
        family = "dossiers_cliniques"
    elif re.search(r"\bbiologie\b", normalized):
        family = "biologie"
    elif re.search(r"\bclinique\b", normalized):
        family = "clinique"
    elif match := re.search(r"\b(?:uei|eui)\s*([1-9])\b", normalized):
        family = "uei"
        exam_number = int(match.group(1))
    elif match := re.search(r"\buet(?:\s*([1-9]))?\b", normalized):
        family = "uet"
        exam_number = int(match.group(1)) if match.group(1) else None
<<<<<<< HEAD
    elif (match := re.search(r"\bemd\s*([1-3])\b", normalized)) or (match := re.search(r"\b([1-3])\s*emd\b", normalized)):
=======
    elif match := re.search(r"\bemd\s*([1-3])\b", normalized):
        family = "emd"
        exam_number = int(match.group(1))
    elif match := re.search(r"\b([1-3])\s*emd\b", normalized):
>>>>>>> origin/main
        family = "emd"
        exam_number = int(match.group(1))
    elif match := re.search(r"\bp(?:\s*([1-8]))?\b", normalized):
        family = "p"
        exam_number = int(match.group(1)) if match.group(1) else None
    elif match := re.search(r"\bs\s*([1-2])\b", normalized):
        family = "s"
        exam_number = int(match.group(1))

    if re.search(r"\bsynthese\b", normalized):
        session_kind = "synthese"
    elif re.search(r"\brattrapage\b", normalized):
        session_kind = "rattrapage"

    ambiguous_second = bool(
        re.search(r"\b(?:2|deuxieme)\s*(?:eme|ieme)?\s+session\b", normalized)
    )
    if ambiguous_second and family == "emd":
        # In the frozen corpus every such tag is an EMD second sitting and is
        # explicitly confirmed to mean catch-up/rattrapage.
        session_kind = "rattrapage"

    invalid_family_match = re.search(
        r"\b(?:p\s*(?:0|9)|s\s*(?:0|[3-9])|emd\s*(?:0|[4-9]))\b",
        normalized,
    )
    if invalid_family_match and family is None:
        family = re.match(r"(?:p|s|emd)", invalid_family_match.group(0)).group(0)
    exam_like = (
        family is not None
        or session_kind != "regular"
        or ambiguous_second
        or invalid_family_match is not None
    )
    if not exam_like:
        return None

    valid_years = [
        int(match.group(0))
        for match in re.finditer(r"(?<!\d)(?:19|20)\d{2}(?!\d)", normalized)
        if 1900 <= int(match.group(0)) <= 2100
    ]
    year = max(valid_years) if valid_years else None
    suspicious_year = year is None and bool(
        re.search(r"(?<!\d)\d{3,4}(?!\d)", normalized)
    )
    invalid_number = invalid_family_match is not None
    unresolved_second = ambiguous_second and family != "emd"
    if suspicious_year or invalid_number or unresolved_second:
        status = "manual_review"
    elif year is None:
        status = "partial"
    else:
        status = "parsed"
    return ExamOccurrence(
        raw_tag=raw_tag,
        family=family,
        exam_number=exam_number,
        session_kind=session_kind,
        institution=institution,
        year=year,
        normalization_status=status,
    )


def _occurrence_fingerprint(
    *,
    question_source_key: str,
    source_code: str,
    occurrence: ExamOccurrence,
) -> str:
    identity = json.dumps(
        [
            question_source_key,
            source_code,
            occurrence.family,
            occurrence.exam_number,
            occurrence.session_kind,
            occurrence.institution,
            occurrence.year,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _normalize_tag(value: str) -> dict[str, str]:
    name = _text(value) or "tag"
    slug = _normalized_lookup(name) or "tag"
    if "externat" in slug or "residanat" in slug:
        tag_type = "source"
    elif _parse_exam_occurrence(name) is not None:
        tag_type = "session"
    elif (
        slug.startswith("corrige type")
        or "reponse fausse" in slug
        or "reponses fausses" in slug
        or "reponse juste" in slug
        or slug.startswith("ct ")
    ):
        tag_type = "correction"
    elif slug in {"qcm", "qcs"}:
        tag_type = "question_type"
    else:
        tag_type = "topic"
    return {"name": name, "slug": slug, "type": tag_type}


def _ascii_key(value: str) -> str:
    return (
        value.strip()
        .lower()
        .replace("é", "e")
        .replace("è", "e")
        .replace("ê", "e")
        .replace("ë", "e")
        .replace("à", "a")
        .replace("â", "a")
        .replace("ä", "a")
        .replace("î", "i")
        .replace("ï", "i")
        .replace("ô", "o")
        .replace("ö", "o")
        .replace("ù", "u")
        .replace("û", "u")
        .replace("ü", "u")
        .replace("ç", "c")
    )


def _clean_list(value: Any) -> list[str]:
    return [item for item in (_text(item) for item in string_list(value)) if item]


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).replace("\x00", "").strip()
    return text or None


def _count(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0])


if __name__ == "__main__":
    main()
