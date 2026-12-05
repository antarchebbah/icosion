#!/usr/bin/env python3
"""Build and atomically publish the configured university question packs.

The compiler owns the SQLite content contract. This orchestrator owns source
discovery, stable pack metadata, isolated compiler outputs, publication
validation, and the all-or-nothing replacement of the bundled ``packs``
directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

from content_identity import (
    CLINICAL_CASE_REVISION_ALGORITHM,
    QUESTION_REVISION_ALGORITHM,
    namespace_manifest,
)
from import_questions_db_to_flutter import (
    COMPILER_VERSION,
    EXAM_OCCURRENCE_PARSER_VERSION,
    _schema_fingerprint,
)


FORMAT_VERSION = 1
CATALOG_FORMAT_VERSION = 1
IDENTITY_EPOCH = 2
PACK_ID_PATTERN = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")
PACK_ONLY_FLAG_PATTERN = re.compile(
    r"^--packs?-([a-z0-9][a-z0-9-]*)-only$",
    re.IGNORECASE,
)
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
QUIZ_FILE_PATTERN = re.compile(r"^.*_quizzes.*\.json$", re.IGNORECASE)
EXPLANATION_PROFILES = (
    "full-explanation",
    "without-option-explanation",
    "without-question-explanation",
    "without-all-explanation",
)
DUPLICATE_REVISION_POLICIES = ("fail", "later-input-wins")
DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT = 20
DEFAULT_EXPLANATION_PROFILE = "full-explanation"
FULL_PACK_ID = "full"
FULL_PACK_LABEL = "Full Pack"
FULL_PACK_DATABASE_NAME = "full_questions.db"
FULL_PACK_IDENTITY_REGISTRY_NAME = "full_content_identity_registry.json"
FULL_PACK_TAXONOMY_NAME = "full_curriculum_taxonomy.json"
FULL_PACK_BUILD_SUMMARY_NAME = "full_build_summary.md"
FULL_PACK_QUALITY_REPORT_NAME = "full_data_quality_report.json"
PACK_FLAG_ALIASES = {
    "constatine": "constantine",
    "telemcen": "tlemcen",
    "tiziouzou": "tizi_ouzou",
}
INSTITUTE_TAG_TYPE = "institution"
SCHEMA_FINGERPRINT_ALGORITHM = "sqlite-master-v1"
# Small files are decoded during discovery so zero-row fixtures are omitted
# before compiler invocation. Large sources are not decoded twice: the compiler
# performs their authoritative UTF-8/JSON/row validation inside the all-or-
# nothing staging build. This keeps the orchestrator's preflight memory bounded
# while preserving strict failure for malformed nonempty inputs.
STRUCTURAL_PREFLIGHT_MAX_BYTES = 4 * 1024 * 1024
WINDOWS_PUBLICATION_RETRY_DELAYS = (0.25, 0.5, 1.0, 2.0, 4.0)


class PackBuildError(RuntimeError):
    """Raised when a configured pack cannot be safely published."""


@dataclass(frozen=True)
class PackDefinition:
    pack_id: str
    label: str
    source_directory: Path
    taxonomy: str | Path
    identity_registry: Path | None
    identity: Mapping[str, Any] | None
    allow_missing_exam_occurrences: bool
    duplicate_revision_policy: str


@dataclass(frozen=True)
class PackRegistry:
    default_pack_id: str
    packs: tuple[PackDefinition, ...]


@dataclass(frozen=True)
class BuildConfig:
    registry_path: Path
    data_root: Path
    compiler_path: Path
    assets_database_directory: Path
    python_executable: str = sys.executable
    explanation_profile: str = DEFAULT_EXPLANATION_PROFILE
    remove_legacy_seed: bool = False
    selected_pack_ids: tuple[str, ...] | None = None
    include_full_pack: bool = True


@dataclass(frozen=True)
class BuiltPack:
    pack_id: str
    label: str
    question_count: int
    database_asset: str
    manifest_asset: str
    sha256_asset: str
    sha256: str
    database_bytes: int

    def to_catalog_json(self) -> dict[str, Any]:
        return {
            "id": self.pack_id,
            "label": self.label,
            "questionCount": self.question_count,
            "databaseAsset": self.database_asset,
            "manifestAsset": self.manifest_asset,
            "sha256Asset": self.sha256_asset,
            "sha256": self.sha256,
            "bytes": self.database_bytes,
        }


@dataclass(frozen=True)
class BuildResult:
    destination: Path
    built_packs: tuple[BuiltPack, ...]
    skipped_pack_ids: tuple[str, ...]
    default_pack_id: str


WarningSink = Callable[[str], None]


def _default_warning_sink(message: str) -> None:
    print(f"WARNING: {message}", file=sys.stderr, flush=True)


def _natural_sort_key(path: Path) -> tuple[tuple[int, int | str], ...]:
    parts = re.split(r"(\d+)", path.name.casefold())
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part)
        for part in parts
        if part
    )


def _read_json(path: Path, *, description: str) -> Any:
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except FileNotFoundError as error:
        raise PackBuildError(f"{description} not found: {path}") from error
    except UnicodeDecodeError as error:
        raise PackBuildError(f"{description} is not valid UTF-8: {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise PackBuildError(
            f"Malformed nonempty {description} {path}: "
            f"line {error.lineno}, column {error.colno}: {error.msg}"
        ) from error


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def _normalize_pack_selector(value: str) -> str:
    normalized = value.strip().casefold().replace("-", "_")
    normalized = PACK_FLAG_ALIASES.get(normalized, normalized)
    if not PACK_ID_PATTERN.fullmatch(normalized):
        raise PackBuildError(f"Invalid pack selector: {value!r}")
    return normalized


def _extract_pack_only_flags(argv: Sequence[str]) -> tuple[list[str], tuple[str, ...]]:
    cleaned: list[str] = []
    selected: list[str] = []
    for token in argv:
        match = PACK_ONLY_FLAG_PATTERN.fullmatch(token)
        if match is None:
            cleaned.append(token)
            continue
        selected.append(_normalize_pack_selector(match.group(1)))
    return cleaned, tuple(dict.fromkeys(selected))


def _parse_pack_list(value: str) -> tuple[str, ...]:
    try:
        selected = [
            _normalize_pack_selector(part)
            for part in re.split(r"[,;\s]+", value)
            if part.strip()
        ]
    except PackBuildError as error:
        raise argparse.ArgumentTypeError(str(error)) from error
    if not selected:
        raise argparse.ArgumentTypeError("Pack list cannot be empty")
    return tuple(dict.fromkeys(selected))


def _format_pack_choices(ids: Iterable[str]) -> str:
    return ", ".join(sorted(ids))


def _resolved_child(root: Path, relative: str, *, description: str) -> Path:
    candidate = Path(relative)
    if candidate.is_absolute():
        raise PackBuildError(f"{description} must be relative to {root}: {relative!r}")
    resolved_root = root.resolve()
    resolved = (resolved_root / candidate).resolve()
    try:
        resolved.relative_to(resolved_root)
    except ValueError as error:
        raise PackBuildError(
            f"{description} escapes configured data root {resolved_root}: {relative!r}"
        ) from error
    return resolved


def load_pack_registry(path: Path, data_root: Path) -> PackRegistry:
    decoded = _read_json(path, description="pack registry")
    if not isinstance(decoded, dict):
        raise PackBuildError(f"Pack registry must be a JSON object: {path}")
    if decoded.get("formatVersion") != FORMAT_VERSION:
        raise PackBuildError(
            f"Pack registry formatVersion must be {FORMAT_VERSION}: {path}"
        )

    default_pack_id = str(decoded.get("defaultPackId") or "").strip()
    raw_packs = decoded.get("packs")
    if not PACK_ID_PATTERN.fullmatch(default_pack_id):
        raise PackBuildError(f"Invalid defaultPackId in {path}: {default_pack_id!r}")
    if not isinstance(raw_packs, list) or not raw_packs:
        raise PackBuildError(f"Pack registry has no pack definitions: {path}")

    definitions: list[PackDefinition] = []
    seen_ids: set[str] = set()
    seen_source_directories: set[Path] = set()
    for index, raw in enumerate(raw_packs):
        if not isinstance(raw, dict):
            raise PackBuildError(f"Pack registry entry {index} must be an object")
        pack_id = str(raw.get("id") or "").strip()
        label = str(raw.get("label") or "").strip()
        source_name = str(raw.get("sourceDirectory") or "").strip()
        if not PACK_ID_PATTERN.fullmatch(pack_id):
            raise PackBuildError(f"Invalid pack id at entry {index}: {pack_id!r}")
        if pack_id in seen_ids:
            raise PackBuildError(f"Duplicate pack id in registry: {pack_id}")
        if not label:
            raise PackBuildError(f"Pack {pack_id} has an empty display label")
        source_parts = Path(source_name).parts
        if len(source_parts) != 1 or source_name in {"", ".", ".."}:
            raise PackBuildError(
                f"Pack {pack_id} sourceDirectory must name one immediate data folder"
            )
        source_directory = _resolved_child(
            data_root,
            source_name,
            description=f"Pack {pack_id} sourceDirectory",
        )
        if source_directory in seen_source_directories:
            raise PackBuildError(
                f"Multiple pack ids target the same source directory: {source_name}"
            )

        raw_taxonomy = str(raw.get("taxonomy") or "auto").strip()
        taxonomy: str | Path
        if raw_taxonomy == "auto":
            taxonomy = "auto"
        else:
            taxonomy = _resolved_child(
                data_root,
                raw_taxonomy,
                description=f"Pack {pack_id} taxonomy",
            )

        raw_identity_registry = raw.get("identityRegistry")
        identity_registry = (
            _resolved_child(
                data_root,
                str(raw_identity_registry),
                description=f"Pack {pack_id} identityRegistry",
            )
            if raw_identity_registry is not None
            else None
        )
        raw_identity = raw.get("identity")
        identity = _validate_identity_definition(pack_id, raw_identity)
        if identity_registry is not None and identity is not None:
            raise PackBuildError(
                f"Pack {pack_id} cannot define both identityRegistry and identity"
            )
        if identity_registry is None and identity is None:
            raise PackBuildError(
                f"Pack {pack_id} must define identityRegistry or stable identity authorities"
            )

        allow_missing = raw.get("allowMissingExamOccurrences", False)
        if not isinstance(allow_missing, bool):
            raise PackBuildError(
                f"Pack {pack_id} allowMissingExamOccurrences must be boolean"
            )
        duplicate_revision_policy = str(
            raw.get("duplicateRevisionPolicy") or "fail"
        ).strip()
        if duplicate_revision_policy not in DUPLICATE_REVISION_POLICIES:
            raise PackBuildError(
                f"Pack {pack_id} duplicateRevisionPolicy must be one of "
                f"{', '.join(DUPLICATE_REVISION_POLICIES)}"
            )
        definitions.append(
            PackDefinition(
                pack_id=pack_id,
                label=label,
                source_directory=source_directory,
                taxonomy=taxonomy,
                identity_registry=identity_registry,
                identity=identity,
                allow_missing_exam_occurrences=allow_missing,
                duplicate_revision_policy=duplicate_revision_policy,
            )
        )
        seen_ids.add(pack_id)
        seen_source_directories.add(source_directory)

    if default_pack_id not in seen_ids:
        raise PackBuildError(
            f"defaultPackId {default_pack_id!r} is not present in the registry"
        )
    return PackRegistry(default_pack_id, tuple(definitions))


def audit_unregistered_source_directories(
    registry: PackRegistry,
    data_root: Path,
) -> None:
    """Fail when quiz sources exist outside the stable pack registry."""

    if not data_root.is_dir():
        raise PackBuildError(f"Configured data root is missing: {data_root}")
    registered_directories = {
        definition.source_directory.resolve() for definition in registry.packs
    }
    unregistered: list[tuple[Path, tuple[str, ...]]] = []
    for directory in sorted(
        (path for path in data_root.iterdir() if path.is_dir()),
        key=lambda path: path.name.casefold(),
    ):
        if directory.resolve() in registered_directories:
            continue
        matching_files = tuple(
            path.name
            for path in sorted(directory.iterdir(), key=_natural_sort_key)
            if path.is_file() and QUIZ_FILE_PATTERN.fullmatch(path.name)
        )
        if matching_files:
            unregistered.append((directory, matching_files))
    if not unregistered:
        return

    details = "; ".join(
        f"{directory.name}: {', '.join(files)}"
        for directory, files in unregistered
    )
    raise PackBuildError(
        "Unregistered immediate data folder(s) contain *_quizzes*.json sources. "
        "Add stable id/label entries to the pack registry before building: "
        f"{details}"
    )


def _validate_identity_definition(
    pack_id: str,
    raw_identity: Any,
) -> Mapping[str, Any] | None:
    if raw_identity is None:
        return None
    if not isinstance(raw_identity, dict):
        raise PackBuildError(f"Pack {pack_id} identity must be an object")
    result: dict[str, Any] = {"identityEpoch": IDENTITY_EPOCH}
    for key in ("sourceAuthority", "taxonomyAuthority", "collectionAuthority"):
        value = str(raw_identity.get(key) or "").strip()
        if not value:
            raise PackBuildError(f"Pack {pack_id} identity is missing {key}")
        result[key] = value
    for key in (
        "allowedTemporaryClinicalCaseIds",
        "allowedDuplicateQuestionRevisionConflictIds",
    ):
        values = raw_identity.get(key, [])
        if not isinstance(values, list) or any(
            not isinstance(value, (str, int)) or not str(value).strip()
            for value in values
        ):
            raise PackBuildError(f"Pack {pack_id} identity {key} must be a string list")
        result[key] = [str(value).strip() for value in values]
    raw_case_aliases = raw_identity.get("temporaryClinicalCaseIdAliases", {})
    if not isinstance(raw_case_aliases, dict) or any(
        not isinstance(source, str)
        or not source.strip()
        or not isinstance(target, (str, int))
        or not str(target).strip()
        for source, target in raw_case_aliases.items()
    ):
        raise PackBuildError(
            f"Pack {pack_id} identity temporaryClinicalCaseIdAliases "
            "must be a string map"
        )
    result["temporaryClinicalCaseIdAliases"] = {
        source.strip(): str(target).strip()
        for source, target in sorted(raw_case_aliases.items())
    }
    return result


def _is_whitespace_only(path: Path) -> bool:
    try:
        with path.open("r", encoding="utf-8-sig") as handle:
            while chunk := handle.read(64 * 1024):
                if not chunk.isspace():
                    return False
    except UnicodeDecodeError as error:
        raise PackBuildError(f"Source JSON is not valid UTF-8: {path}: {error}") from error
    return True


def _source_row_count(decoded: Any) -> int:
    def envelope_count(envelope: Mapping[str, Any]) -> int | None:
        data = envelope.get("data")
        if isinstance(data, dict) and isinstance(data.get("questions"), list):
            return sum(isinstance(item, dict) for item in data["questions"])
        questions = envelope.get("questions")
        if isinstance(questions, list):
            return sum(isinstance(item, dict) for item in questions)
        return None

    if isinstance(decoded, list):
        count = 0
        for item in decoded:
            if not isinstance(item, dict):
                continue
            nested_count = envelope_count(item)
            count += 1 if nested_count is None else nested_count
        return count
    if isinstance(decoded, dict):
        return envelope_count(decoded) or 0
    return 0


def discover_pack_sources(
    definition: PackDefinition,
    *,
    warn: WarningSink = _default_warning_sink,
) -> tuple[Path, ...]:
    source_directory = definition.source_directory
    if not source_directory.is_dir():
        raise PackBuildError(
            f"Configured source directory for {definition.pack_id} is missing: "
            f"{source_directory}"
        )
    candidates = sorted(
        (
            path
            for path in source_directory.iterdir()
            if path.is_file() and QUIZ_FILE_PATTERN.fullmatch(path.name)
        ),
        key=_natural_sort_key,
    )
    if not candidates:
        warn(
            f"Pack {definition.pack_id} has no immediate *_quizzes*.json files "
            f"in {source_directory}; omitting it"
        )
        return ()

    usable: list[Path] = []
    for path in candidates:
        if _is_whitespace_only(path):
            warn(f"Skipping empty source JSON for {definition.pack_id}: {path.name}")
            continue
        if path.stat().st_size > STRUCTURAL_PREFLIGHT_MAX_BYTES:
            usable.append(path.resolve())
            continue
        decoded = _read_json(path, description="source JSON")
        try:
            row_count = _source_row_count(decoded)
        finally:
            del decoded
        if row_count == 0:
            warn(
                f"Skipping structurally empty source JSON for "
                f"{definition.pack_id}: {path.name}"
            )
            continue
        usable.append(path.resolve())
    if not usable:
        warn(f"Pack {definition.pack_id} has zero source rows; omitting it")
    return tuple(usable)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _generated_at(environment: Mapping[str, str]) -> str:
    epoch = environment.get("SOURCE_DATE_EPOCH")
    if epoch is None:
        timestamp = datetime.now(timezone.utc)
    else:
        try:
            seconds = int(epoch)
            timestamp = datetime.fromtimestamp(seconds, timezone.utc)
        except (ValueError, OverflowError, OSError) as error:
            raise PackBuildError(
                "SOURCE_DATE_EPOCH must be a valid integer Unix timestamp"
            ) from error
    return timestamp.isoformat().replace("+00:00", "Z")


def _remove_tree_with_retry(path: Path) -> None:
    last_error: OSError | None = None
    for delay in (0.0, *WINDOWS_PUBLICATION_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            shutil.rmtree(path)
            return
        except FileNotFoundError:
            return
        except OSError as error:
            last_error = error
    assert last_error is not None
    raise last_error


def _safe_remove_tree(path: Path, expected_parent: Path) -> None:
    if not path.exists():
        return
    resolved = path.resolve()
    if resolved.parent != expected_parent.resolve():
        raise PackBuildError(f"Refusing to remove directory outside {expected_parent}: {path}")
    _remove_tree_with_retry(resolved)


def _safe_remove_publication_backups(base_backup: Path) -> None:
    parent = base_backup.parent
    for candidate in parent.glob(f"{base_backup.name}*"):
        if candidate.is_dir() and candidate.name.startswith(base_backup.name):
            _safe_remove_tree(candidate, parent)


def _recover_publication(
    destination: Path,
    staging: Path,
    backup: Path,
) -> None:
    parent = destination.parent
    backups = sorted(
        (
            candidate
            for candidate in parent.glob(f"{backup.name}*")
            if candidate.is_dir() and candidate.name.startswith(backup.name)
        ),
        key=lambda candidate: candidate.stat().st_mtime_ns,
        reverse=True,
    )
    if destination.exists():
        for candidate in backups:
            _safe_remove_tree(candidate, parent)
    elif backups:
        restore = backups[0]
        _replace_path_with_retry(restore, destination)
        for candidate in backups[1:]:
            _safe_remove_tree(candidate, parent)
    _safe_remove_tree(staging, parent)


def _replace_path_with_retry(source: Path, destination: Path) -> None:
    last_error: OSError | None = None
    for delay in (0.0, *WINDOWS_PUBLICATION_RETRY_DELAYS):
        if delay:
            time.sleep(delay)
        try:
            os.replace(source, destination)
            return
        except OSError as error:
            last_error = error
    assert last_error is not None
    raise last_error


def _unique_backup_path(base_backup: Path) -> Path:
    return base_backup.with_name(
        f"{base_backup.name}.{os.getpid()}.{time.monotonic_ns()}"
    )


def _publish_directory_contents_with_retry(
    staging: Path,
    destination: Path,
    backup: Path,
) -> None:
    """Fallback publisher for Windows when the destination root is open.

    A process with its current directory inside ``destination`` can prevent
    renaming the root directory while still allowing child entries to move.
    This path preserves the old children in ``backup`` until every staged child
    is moved into the existing destination directory.
    """

    parent = destination.parent
    backup.mkdir(parents=False, exist_ok=False)
    moved_old: list[tuple[Path, Path]] = []
    moved_new: list[tuple[Path, Path]] = []
    try:
        for child in sorted(destination.iterdir(), key=lambda item: item.name):
            target = backup / child.name
            _replace_path_with_retry(child, target)
            moved_old.append((target, child))
        for child in sorted(staging.iterdir(), key=lambda item: item.name):
            target = destination / child.name
            _replace_path_with_retry(child, target)
            moved_new.append((target, child))
    except BaseException:
        for target, original in reversed(moved_new):
            if target.exists() and not original.exists():
                _replace_path_with_retry(target, original)
        for target, original in reversed(moved_old):
            if target.exists() and not original.exists():
                _replace_path_with_retry(target, original)
        raise
    else:
        _safe_remove_tree(backup, parent)
        _safe_remove_tree(staging, parent)


def _publish_directory_atomically(
    staging: Path,
    destination: Path,
    backup: Path,
) -> None:
    parent = destination.parent
    if not staging.is_dir():
        raise PackBuildError(f"Pack staging directory is missing: {staging}")
    _safe_remove_publication_backups(backup)
    previous_exists = destination.exists()
    active_backup = _unique_backup_path(backup)
    if previous_exists:
        try:
            _replace_path_with_retry(destination, active_backup)
        except PermissionError:
            _publish_directory_contents_with_retry(
                staging,
                destination,
                active_backup,
            )
            return
    try:
        _replace_path_with_retry(staging, destination)
    except BaseException:
        if previous_exists and active_backup.exists() and not destination.exists():
            _replace_path_with_retry(active_backup, destination)
        raise
    _safe_remove_tree(active_backup, parent)


def _materialize_identity_registry(
    definition: PackDefinition,
    output: Path,
) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if definition.identity_registry is not None:
        if not definition.identity_registry.is_file():
            raise PackBuildError(
                f"Identity registry for {definition.pack_id} is missing: "
                f"{definition.identity_registry}"
            )
        shutil.copyfile(definition.identity_registry, output)
        return
    assert definition.identity is not None
    _write_json(output, dict(definition.identity))


def _materialize_explicit_taxonomy(
    definition: PackDefinition,
    output: Path,
) -> None:
    assert isinstance(definition.taxonomy, Path)
    if not definition.taxonomy.is_file():
        raise PackBuildError(
            f"Taxonomy for {definition.pack_id} is missing: {definition.taxonomy}"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(definition.taxonomy, output)


def _compiler_command(
    config: BuildConfig,
    definition: PackDefinition,
    sources: Sequence[Path],
    *,
    database_path: Path,
    taxonomy_path: Path,
    identity_registry_path: Path,
    build_summary_path: Path,
    quality_report_path: Path,
) -> list[str]:
    command = [config.python_executable, str(config.compiler_path)]
    for source in sources:
        command.extend(("--input", str(source)))
    if definition.taxonomy == "auto":
        command.extend(
            (
                "--taxonomy",
                "auto",
                "--generated-taxonomy-out",
                str(taxonomy_path),
            )
        )
    else:
        command.extend(("--taxonomy", str(taxonomy_path)))
    command.extend(
        (
            "--identity-registry",
            str(identity_registry_path),
            "--pack-id",
            definition.pack_id,
            "--pack-label",
            definition.label,
            "--explanation-profile",
            config.explanation_profile,
            "--duplicate-revision-policy",
            definition.duplicate_revision_policy,
            "--build-summary-out",
            str(build_summary_path),
            "--quality-report-out",
            str(quality_report_path),
            "--sqlite-out",
            str(database_path),
            "--overwrite",
        )
    )
    if definition.allow_missing_exam_occurrences:
        command.append("--allow-missing-exam-occurrences")
    return command


def _asset_path(relative: str) -> str:
    return f"assets/database/packs/{relative}"


def _normalize_manifest_paths(
    manifest_path: Path,
    *,
    definition: PackDefinition,
    database_asset: str,
    taxonomy_asset: str,
    identity_registry_asset: str,
    build_summary_asset: str,
    quality_report_asset: str,
) -> None:
    manifest = _read_json(manifest_path, description="compiler manifest")
    if not isinstance(manifest, dict):
        raise PackBuildError(f"Compiler manifest must be an object: {manifest_path}")
    database = manifest.get("database")
    taxonomy = manifest.get("taxonomy")
    identity = manifest.get("identity")
    if not isinstance(database, dict) or not isinstance(taxonomy, dict):
        raise PackBuildError(
            f"Compiler manifest for {definition.pack_id} lacks database/taxonomy metadata"
        )
    database["path"] = database_asset
    taxonomy["path"] = taxonomy_asset
    if not isinstance(identity, dict):
        raise PackBuildError(
            f"Compiler manifest for {definition.pack_id} lacks identity metadata"
        )
    registry = identity.get("registry")
    if not isinstance(registry, dict):
        raise PackBuildError(
            f"Compiler manifest for {definition.pack_id} lacks identity registry metadata"
        )
    registry["path"] = identity_registry_asset
    reports = manifest.get("reports")
    if not isinstance(reports, dict):
        raise PackBuildError(
            f"Compiler manifest for {definition.pack_id} lacks report metadata"
        )
    reports["buildSummary"] = build_summary_asset
    reports["dataQuality"] = quality_report_asset
    _write_json(manifest_path, manifest)


def _required_nonempty_file(path: Path, description: str) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise PackBuildError(f"Missing or empty {description}: {path}")


def _sqlite_pack_counts(database_path: Path) -> tuple[int, int]:
    connection = sqlite3.connect(
        f"file:{database_path.resolve().as_posix()}?mode=ro",
        uri=True,
    )
    try:
        quick_check = str(connection.execute("PRAGMA quick_check").fetchone()[0])
        if quick_check != "ok":
            raise PackBuildError(
                f"SQLite quick_check failed for {database_path}: {quick_check}"
            )
        foreign_key_violations = connection.execute(
            "PRAGMA foreign_key_check"
        ).fetchall()
        if foreign_key_violations:
            raise PackBuildError(
                f"SQLite foreign_key_check found {len(foreign_key_violations)} "
                f"violations in {database_path}"
            )
        schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        question_count = int(
            connection.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
        )
        fts_table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'questions_fts'"
        ).fetchone()
        if fts_table is not None:
            fts_count = int(
                connection.execute("SELECT COUNT(*) FROM questions_fts").fetchone()[0]
            )
            if fts_count != question_count:
                raise PackBuildError(
                    f"FTS parity failed for {database_path}: "
                    f"questions={question_count}, questions_fts={fts_count}"
                )
        return schema_version, question_count
    except sqlite3.Error as error:
        raise PackBuildError(f"Invalid SQLite pack {database_path}: {error}") from error
    finally:
        connection.close()


def _quote_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _row_dicts(
    conn: sqlite3.Connection,
    table: str,
    *,
    schema: str | None = None,
    order_by: str | None = "id",
) -> list[sqlite3.Row]:
    table_name = _quote_identifier(table)
    if schema is not None:
        table_name = f"{_quote_identifier(schema)}.{table_name}"
    query = f"SELECT * FROM {table_name}"
    if order_by is not None:
        query += f" ORDER BY {_quote_identifier(order_by)}"
    return list(conn.execute(query))


def _insert_row(
    conn: sqlite3.Connection,
    table: str,
    row: sqlite3.Row,
    *,
    skip: Iterable[str] = ("id",),
    overrides: Mapping[str, Any] | None = None,
) -> int:
    skipped = set(skip)
    values = {key: row[key] for key in row.keys() if key not in skipped}
    if overrides is not None:
        values.update(overrides)
    columns = list(values)
    placeholders = ", ".join("?" for _ in columns)
    column_sql = ", ".join(_quote_identifier(column) for column in columns)
    cur = conn.execute(
        f"INSERT INTO {_quote_identifier(table)} ({column_sql}) VALUES ({placeholders})",
        [values[column] for column in columns],
    )
    return int(cur.lastrowid)


def _lookup_existing_id(
    conn: sqlite3.Connection,
    table: str,
    key_column: str,
    key_value: Any,
) -> int | None:
    row = conn.execute(
        f"""
        SELECT id
        FROM {_quote_identifier(table)}
        WHERE {_quote_identifier(key_column)} IS ?
        """,
        (key_value,),
    ).fetchone()
    return None if row is None else int(row["id"])


def _required_mapping(
    mapping: Mapping[int, int],
    value: Any,
    *,
    table: str,
    column: str,
) -> int:
    try:
        key = int(value)
    except (TypeError, ValueError) as error:
        raise PackBuildError(
            f"Full pack merge missing source {table}.{column}: {value!r}"
        ) from error
    if key not in mapping:
        raise PackBuildError(
            f"Full pack merge missing target mapping for {table}.{column}={key}"
        )
    return mapping[key]


def _optional_mapping(
    mapping: Mapping[int, int],
    value: Any,
    *,
    table: str,
    column: str,
) -> int | None:
    if value is None:
        return None
    return _required_mapping(mapping, value, table=table, column=column)


def _insert_lookup_rows(
    conn: sqlite3.Connection,
    source_schema: str,
    table: str,
    key_column: str,
) -> None:
    for row in _row_dicts(conn, table, schema=source_schema, order_by=key_column):
        existing = conn.execute(
            f"""
            SELECT *
            FROM {_quote_identifier(table)}
            WHERE {_quote_identifier(key_column)} = ?
            """,
            (row[key_column],),
        ).fetchone()
        if existing is None:
            skip = ("id",) if "id" in row.keys() else ()
            _insert_row(conn, table, row, skip=skip)
            continue
        for column in row.keys():
            if existing[column] != row[column] and column not in {"id", "order_index"}:
                raise PackBuildError(
                    f"Full pack merge found conflicting {table}.{key_column} "
                    f"{row[key_column]!r}"
                )


def _pack_tag_slug(pack_id: str) -> str:
    return f"university-pack-{pack_id.replace('_', '-')}"


def _ensure_institute_tag(
    conn: sqlite3.Connection,
    definition: PackDefinition,
    *,
    order_index: int,
) -> int:
    slug = _pack_tag_slug(definition.pack_id)
    existing = _lookup_existing_id(conn, "tags", "slug", slug)
    if existing is not None:
        return existing
    cur = conn.execute(
        """
        INSERT INTO tags (
          name, slug, type, is_active, description, order_index, created_at, updated_at
        )
        VALUES (?, ?, ?, 1, ?, ?, NULL, NULL)
        """,
        (
            f"University: {definition.label}",
            slug,
            INSTITUTE_TAG_TYPE,
            f"Questions from the {definition.label} source pack.",
            order_index,
        ),
    )
    return int(cur.lastrowid)


def _link_institute_tag(
    conn: sqlite3.Connection,
    *,
    tag_id: int,
    question_ids: Iterable[int] | None = None,
) -> None:
    if question_ids is None:
        conn.execute(
            """
            INSERT OR IGNORE INTO question_tags (question_id, tag_id, position)
            SELECT id, ?, NULL FROM questions
            """,
            (tag_id,),
        )
        return
    conn.executemany(
        """
        INSERT OR IGNORE INTO question_tags (question_id, tag_id, position)
        VALUES (?, ?, NULL)
        """,
        [(question_id, tag_id) for question_id in question_ids],
    )


def _insert_tag_from_source(
    conn: sqlite3.Connection,
    row: sqlite3.Row,
) -> int:
    slug = row["slug"]
    if slug is not None:
        existing = _lookup_existing_id(conn, "tags", "slug", slug)
        if existing is not None:
            return existing
    return _insert_row(conn, "tags", row)


def _append_sqlite_pack(
    conn: sqlite3.Connection,
    *,
    source_database: Path,
    source_schema: str,
    definition: PackDefinition,
    pack_order_index: int,
) -> None:
    conn.execute(
        f"ATTACH DATABASE ? AS {_quote_identifier(source_schema)}",
        (str(source_database),),
    )
    try:
        _insert_lookup_rows(conn, source_schema, "exam_families", "code")
        _insert_lookup_rows(conn, source_schema, "exam_session_kinds", "code")
        _insert_lookup_rows(conn, source_schema, "exam_institutions", "code")
        _insert_lookup_rows(conn, source_schema, "exam_sources", "code")

        category_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "categories", schema=source_schema):
            category_ids[int(row["id"])] = _insert_row(conn, "categories", row)

        subcategory_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "subcategories", schema=source_schema):
            subcategory_ids[int(row["id"])] = _insert_row(
                conn,
                "subcategories",
                row,
                overrides={
                    "category_id": _required_mapping(
                        category_ids,
                        row["category_id"],
                        table="subcategories",
                        column="category_id",
                    )
                },
            )

        clinical_case_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "clinical_cases", schema=source_schema):
            clinical_case_ids[int(row["id"])] = _insert_row(
                conn,
                "clinical_cases",
                row,
            )

        question_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "questions", schema=source_schema):
            question_ids[int(row["id"])] = _insert_row(
                conn,
                "questions",
                row,
                overrides={
                    "subcategory_id": _required_mapping(
                        subcategory_ids,
                        row["subcategory_id"],
                        table="questions",
                        column="subcategory_id",
                    ),
                    "clinical_case_id": _optional_mapping(
                        clinical_case_ids,
                        row["clinical_case_id"],
                        table="questions",
                        column="clinical_case_id",
                    ),
                },
            )

        option_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "question_options", schema=source_schema):
            option_ids[int(row["id"])] = _insert_row(
                conn,
                "question_options",
                row,
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="question_options",
                        column="question_id",
                    )
                },
            )

        for row in _row_dicts(conn, "combination_choices", schema=source_schema):
            _insert_row(
                conn,
                "combination_choices",
                row,
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="combination_choices",
                        column="question_id",
                    )
                },
            )

        explanation_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "explanations", schema=source_schema):
            explanation_ids[int(row["id"])] = _insert_row(conn, "explanations", row)

        tag_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "tags", schema=source_schema):
            tag_ids[int(row["id"])] = _insert_tag_from_source(conn, row)

        media_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "media", schema=source_schema):
            media_ids[int(row["id"])] = _insert_row(conn, "media", row)

        for row in _row_dicts(conn, "question_exam_occurrences", schema=source_schema):
            _insert_row(
                conn,
                "question_exam_occurrences",
                row,
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="question_exam_occurrences",
                        column="question_id",
                    )
                },
            )

        for row in _row_dicts(conn, "option_explanations", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "option_explanations",
                row,
                skip=(),
                overrides={
                    "option_id": _required_mapping(
                        option_ids,
                        row["option_id"],
                        table="option_explanations",
                        column="option_id",
                    ),
                    "explanation_id": _required_mapping(
                        explanation_ids,
                        row["explanation_id"],
                        table="option_explanations",
                        column="explanation_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "question_explanations", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "question_explanations",
                row,
                skip=(),
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="question_explanations",
                        column="question_id",
                    ),
                    "explanation_id": _required_mapping(
                        explanation_ids,
                        row["explanation_id"],
                        table="question_explanations",
                        column="explanation_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "explanation_citations", schema=source_schema):
            _insert_row(
                conn,
                "explanation_citations",
                row,
                overrides={
                    "explanation_id": _required_mapping(
                        explanation_ids,
                        row["explanation_id"],
                        table="explanation_citations",
                        column="explanation_id",
                    )
                },
            )

        for row in _row_dicts(conn, "question_tags", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "question_tags",
                row,
                skip=(),
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="question_tags",
                        column="question_id",
                    ),
                    "tag_id": _required_mapping(
                        tag_ids,
                        row["tag_id"],
                        table="question_tags",
                        column="tag_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "category_tags", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "category_tags",
                row,
                skip=(),
                overrides={
                    "category_id": _required_mapping(
                        category_ids,
                        row["category_id"],
                        table="category_tags",
                        column="category_id",
                    ),
                    "tag_id": _required_mapping(
                        tag_ids,
                        row["tag_id"],
                        table="category_tags",
                        column="tag_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "subcategory_sources", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "subcategory_sources",
                row,
                skip=(),
                overrides={
                    "subcategory_id": _required_mapping(
                        subcategory_ids,
                        row["subcategory_id"],
                        table="subcategory_sources",
                        column="subcategory_id",
                    )
                },
            )

        for row in _row_dicts(conn, "saq_answers", schema=source_schema):
            _insert_row(
                conn,
                "saq_answers",
                row,
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="saq_answers",
                        column="question_id",
                    )
                },
            )

        for row in _row_dicts(conn, "question_media", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "question_media",
                row,
                skip=(),
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="question_media",
                        column="question_id",
                    ),
                    "media_id": _required_mapping(
                        media_ids,
                        row["media_id"],
                        table="question_media",
                        column="media_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "explanation_media", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "explanation_media",
                row,
                skip=(),
                overrides={
                    "explanation_id": _required_mapping(
                        explanation_ids,
                        row["explanation_id"],
                        table="explanation_media",
                        column="explanation_id",
                    ),
                    "media_id": _required_mapping(
                        media_ids,
                        row["media_id"],
                        table="explanation_media",
                        column="media_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "media_attachments", schema=source_schema):
            _insert_row(
                conn,
                "media_attachments",
                row,
                overrides={
                    "media_id": _required_mapping(
                        media_ids,
                        row["media_id"],
                        table="media_attachments",
                        column="media_id",
                    ),
                    "question_id": _optional_mapping(
                        question_ids,
                        row["question_id"],
                        table="media_attachments",
                        column="question_id",
                    ),
                    "explanation_id": _optional_mapping(
                        explanation_ids,
                        row["explanation_id"],
                        table="media_attachments",
                        column="explanation_id",
                    ),
                },
            )

        for row in _row_dicts(conn, "imported_question_stats", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "imported_question_stats",
                row,
                skip=(),
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="imported_question_stats",
                        column="question_id",
                    )
                },
            )

        for row in _row_dicts(conn, "imported_option_stats", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "imported_option_stats",
                row,
                skip=(),
                overrides={
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="imported_option_stats",
                        column="question_id",
                    )
                },
            )

        source_quiz_ids: dict[int, int] = {}
        for row in _row_dicts(conn, "source_quizzes", schema=source_schema):
            source_quiz_ids[int(row["id"])] = _insert_row(conn, "source_quizzes", row)

        for row in _row_dicts(conn, "source_quiz_questions", schema=source_schema, order_by=None):
            _insert_row(
                conn,
                "source_quiz_questions",
                row,
                skip=(),
                overrides={
                    "source_quiz_id": _required_mapping(
                        source_quiz_ids,
                        row["source_quiz_id"],
                        table="source_quiz_questions",
                        column="source_quiz_id",
                    ),
                    "question_id": _required_mapping(
                        question_ids,
                        row["question_id"],
                        table="source_quiz_questions",
                        column="question_id",
                    ),
                },
            )

        tag_id = _ensure_institute_tag(
            conn,
            definition,
            order_index=pack_order_index,
        )
        _link_institute_tag(conn, tag_id=tag_id, question_ids=question_ids.values())
        conn.commit()
    except sqlite3.IntegrityError as error:
        conn.rollback()
        raise PackBuildError(
            f"Full pack merge failed for {definition.pack_id}: {error}"
        ) from error
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.execute(f"DETACH DATABASE {_quote_identifier(source_schema)}")


def _rebuild_questions_fts(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM questions_fts")
    conn.execute(
        """
        INSERT INTO questions_fts (question_id, text)
        SELECT id, text FROM questions ORDER BY id
        """
    )


def _table_count(conn: sqlite3.Connection, table: str) -> int:
    return int(
        conn.execute(
            f"SELECT COUNT(*) FROM {_quote_identifier(table)}"
        ).fetchone()[0]
    )


def _full_pack_definition() -> PackDefinition:
    return PackDefinition(
        pack_id=FULL_PACK_ID,
        label=FULL_PACK_LABEL,
        source_directory=Path("."),
        taxonomy="auto",
        identity_registry=None,
        identity={
            "sourceAuthority": "multiple-university-source-authorities",
            "taxonomyAuthority": "multiple-university-taxonomy-authorities",
            "collectionAuthority": "multiple-university-collection-authorities",
        },
        allow_missing_exam_occurrences=True,
        duplicate_revision_policy="fail",
    )


def _empty_duplicate_revision_resolution() -> dict[str, Any]:
    return {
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
    }


def _source_pack_records(
    staging: Path,
    source_packs: Sequence[tuple[PackDefinition, BuiltPack]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for definition, built_pack in source_packs:
        manifest_path = staging / Path(built_pack.manifest_asset).name
        manifest = _read_json(manifest_path, description="source pack manifest")
        identity = manifest.get("identity") if isinstance(manifest, dict) else None
        records.append(
            {
                "id": definition.pack_id,
                "label": definition.label,
                "questionCount": built_pack.question_count,
                "databaseAsset": built_pack.database_asset,
                "sha256": built_pack.sha256,
                "bytes": built_pack.database_bytes,
                "sourceAuthority": (
                    identity.get("sourceAuthority")
                    if isinstance(identity, dict)
                    else None
                ),
                "taxonomyAuthority": (
                    identity.get("taxonomyAuthority")
                    if isinstance(identity, dict)
                    else None
                ),
                "collectionAuthority": (
                    identity.get("collectionAuthority")
                    if isinstance(identity, dict)
                    else None
                ),
            }
        )
    return records


def _aggregate_source_pack_hash(records: Sequence[Mapping[str, Any]]) -> str:
    payload = json.dumps(
        [
            {
                "id": record["id"],
                "sha256": record["sha256"],
                "questionCount": record["questionCount"],
                "bytes": record["bytes"],
            }
            for record in records
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _write_full_metadata(
    conn: sqlite3.Connection,
    *,
    identity_registry_path: Path,
    taxonomy_path: Path,
    source_pack_records: Sequence[Mapping[str, Any]],
) -> tuple[str, str]:
    identity = {
        "formatVersion": 1,
        "mode": "merged-university-pack-identities",
        "sourceAuthority": "multiple-university-source-authorities",
        "taxonomyAuthority": "multiple-university-taxonomy-authorities",
        "collectionAuthority": "multiple-university-collection-authorities",
        "sourcePacks": list(source_pack_records),
    }
    _write_json(identity_registry_path, identity)

    categories = [
        {
            "sourceKey": row["source_key"],
            "name": row["name"],
            "studyLevel": row["study_level"],
            "orderIndex": row["order_index"],
        }
        for row in conn.execute(
            """
            SELECT source_key, name, study_level, order_index
            FROM categories
            ORDER BY order_index, name, source_key
            """
        )
    ]
    subcategories = [
        {
            "sourceKey": row["source_key"],
            "categorySourceKey": row["category_source_key"],
            "name": row["name"],
            "studyLevel": row["study_level"],
            "orderIndex": row["order_index"],
        }
        for row in conn.execute(
            """
            SELECT s.source_key, c.source_key AS category_source_key,
                   s.name, s.study_level, s.order_index
            FROM subcategories s
            JOIN categories c ON c.id = s.category_id
            ORDER BY c.order_index, s.order_index, s.name, s.source_key
            """
        )
    ]
    taxonomy = {
        "version": 2,
        "mode": "merged-university-pack-taxonomy",
        "description": (
            "Taxonomy extracted from the validated per-university packs "
            "included in the full pack."
        ),
        "modules": categories,
        "subcategories": subcategories,
    }
    _write_json(taxonomy_path, taxonomy)
    return _sha256_file(identity_registry_path), _sha256_file(taxonomy_path)


def _write_full_reports(
    *,
    database_path: Path,
    build_summary_path: Path,
    quality_report_path: Path,
    generated_at: str,
    database_hash: str,
    database_bytes: int,
    source_pack_records: Sequence[Mapping[str, Any]],
    table_counts: Mapping[str, int],
    explanation_profile: str,
) -> None:
    source_questions = sum(int(record["questionCount"]) for record in source_pack_records)
    lines = [
        "# Full Question Pack Build Summary",
        "",
        f"**Date:** {generated_at}",
        f"**Output Database:** `{database_path.name}`",
        f"**Database SHA-256:** `{database_hash}`",
        f"**Explanation Profile:** `{explanation_profile}`",
        "**Build Status:** PASSED",
        f"**Pack:** `{FULL_PACK_ID}` ({FULL_PACK_LABEL})",
        "",
        "## Source Packs",
        "",
        "| Pack | Questions | Database SHA-256 |",
        "| :--- | ---: | :--- |",
    ]
    for record in source_pack_records:
        lines.append(
            f"| {record['label']} (`{record['id']}`) | "
            f"{record['questionCount']} | `{record['sha256']}` |"
        )
    lines.extend(
        [
            "",
            "## Merge Metrics",
            "",
            "| Metric | Count |",
            "| :--- | ---: |",
            f"| Source pack questions | {source_questions} |",
            f"| Merged questions | {table_counts['questions']} |",
            f"| Categories | {table_counts['categories']} |",
            f"| Subcategories | {table_counts['subcategories']} |",
            f"| Exam occurrences | {table_counts['question_exam_occurrences']} |",
            f"| Source quizzes | {table_counts['source_quizzes']} |",
            f"| Institution tags | {len(source_pack_records)} |",
            "",
        ]
    )
    build_summary_path.parent.mkdir(parents=True, exist_ok=True)
    build_summary_path.write_text(
        "\n".join(lines) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    duplicate_resolution = _empty_duplicate_revision_resolution()
    report = {
        "formatVersion": 1,
        "generatedAt": generated_at,
        "buildStatus": "passed",
        "outputDatabase": database_path.name,
        "explanationProfile": explanation_profile,
        "mergeMode": "validated-sqlite-pack-merge",
        "sourcePacks": list(source_pack_records),
        "duplicateRevisionResolution": duplicate_resolution,
        "summary": {
            "questions": table_counts["questions"],
            "categories": table_counts["categories"],
            "subcategories": table_counts["subcategories"],
            "options": table_counts["question_options"],
            "clinicalCases": table_counts["clinical_cases"],
            "examOccurrences": table_counts["question_exam_occurrences"],
            "sourceQuizzes": table_counts["source_quizzes"],
            "sourcePackQuestions": source_questions,
        },
        "pack": {"id": FULL_PACK_ID, "label": FULL_PACK_LABEL},
        "quality": {
            "importedQuestions": table_counts["questions"],
            "sourcePackQuestions": source_questions,
            "databaseBytes": database_bytes,
            "databaseSha256": database_hash,
        },
        "audit": {"errors": [], "warnings": []},
    }
    _write_json(quality_report_path, report)


def _build_full_pack(
    config: BuildConfig,
    source_packs: Sequence[tuple[PackDefinition, BuiltPack]],
    staging: Path,
    generated_at: str,
) -> BuiltPack:
    if not source_packs:
        raise PackBuildError("Full pack requires at least one non-empty source pack")

    metadata_directory = staging / "metadata"
    reports_directory = staging / "reports"
    database_path = staging / FULL_PACK_DATABASE_NAME
    hash_path = staging / f"{FULL_PACK_DATABASE_NAME}.sha256"
    manifest_path = staging / f"{FULL_PACK_DATABASE_NAME}.manifest.json"
    identity_registry_path = metadata_directory / FULL_PACK_IDENTITY_REGISTRY_NAME
    taxonomy_path = metadata_directory / FULL_PACK_TAXONOMY_NAME
    build_summary_path = reports_directory / FULL_PACK_BUILD_SUMMARY_NAME
    quality_report_path = reports_directory / FULL_PACK_QUALITY_REPORT_NAME

    first_definition, first_pack = source_packs[0]
    first_database = staging / Path(first_pack.database_asset).name
    shutil.copyfile(first_database, database_path)

    conn = sqlite3.connect(database_path)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        first_tag_id = _ensure_institute_tag(
            conn,
            first_definition,
            order_index=0,
        )
        _link_institute_tag(conn, tag_id=first_tag_id)
        for index, (definition, built_pack) in enumerate(source_packs[1:], start=1):
            source_database = staging / Path(built_pack.database_asset).name
            _append_sqlite_pack(
                conn,
                source_database=source_database,
                source_schema=f"src_{index}",
                definition=definition,
                pack_order_index=index,
            )
        _rebuild_questions_fts(conn)
        table_counts = {
            table: _table_count(conn, table)
            for table in (
                "questions",
                "categories",
                "subcategories",
                "question_options",
                "clinical_cases",
                "question_exam_occurrences",
                "source_quizzes",
            )
        }
        exam_sources = [
            {"code": row["code"], "label": row["label"]}
            for row in conn.execute(
                "SELECT code, label FROM exam_sources ORDER BY order_index, code"
            )
        ]
        source_pack_records = _source_pack_records(staging, source_packs)
        identity_hash, taxonomy_hash = _write_full_metadata(
            conn,
            identity_registry_path=identity_registry_path,
            taxonomy_path=taxonomy_path,
            source_pack_records=source_pack_records,
        )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

    database_hash = _sha256_file(database_path)
    hash_path.write_text(database_hash, encoding="utf-8", newline="")
    database_bytes = database_path.stat().st_size
    schema_fingerprint = _schema_fingerprint(database_path)
    source_pack_hash = _aggregate_source_pack_hash(source_pack_records)
    _write_full_reports(
        database_path=database_path,
        build_summary_path=build_summary_path,
        quality_report_path=quality_report_path,
        generated_at=generated_at,
        database_hash=database_hash,
        database_bytes=database_bytes,
        source_pack_records=source_pack_records,
        table_counts=table_counts,
        explanation_profile=config.explanation_profile,
    )
    manifest = {
        "manifestVersion": 3,
        "contentSchemaVersion": 10,
        "compilerVersion": f"{COMPILER_VERSION}+packmerge",
        "examParserVersion": EXAM_OCCURRENCE_PARSER_VERSION,
        "input": {
            "path": "validated-university-pack-databases",
            "sha256": source_pack_hash,
            "rows": sum(record["questionCount"] for record in source_pack_records),
            "fileCount": len(source_pack_records),
            "aggregateSha256": source_pack_hash,
        },
        "inputs": [
            {
                "path": record["databaseAsset"],
                "sha256": record["sha256"],
                "rows": record["questionCount"],
                "status": "merged",
            }
            for record in source_pack_records
        ],
        "duplicateRevisionResolution": {
            key: value
            for key, value in _empty_duplicate_revision_resolution().items()
            if not key.endswith("Overrides")
            and not key.endswith("Changes")
            and key
            not in {
                "supersededByQuarantinedWinner",
                "duplicateQuarantinedCandidates",
            }
        },
        "taxonomy": {
            "path": _asset_path(f"metadata/{FULL_PACK_TAXONOMY_NAME}"),
            "sha256": taxonomy_hash,
            "mode": "merged",
            "modules": table_counts["categories"],
        },
        "identity": {
            "identityEpoch": IDENTITY_EPOCH,
            "sourceAuthority": "multiple-university-source-authorities",
            "taxonomyAuthority": "multiple-university-taxonomy-authorities",
            "collectionAuthority": "multiple-university-collection-authorities",
            "namespaces": namespace_manifest(),
            "questionRevisionAlgorithm": QUESTION_REVISION_ALGORITHM,
            "clinicalCaseRevisionAlgorithm": CLINICAL_CASE_REVISION_ALGORITHM,
            "sourcePacks": list(source_pack_records),
            "registry": {
                "path": _asset_path(f"metadata/{FULL_PACK_IDENTITY_REGISTRY_NAME}"),
                "sha256": identity_hash,
            },
        },
        "database": {
            "path": _asset_path(FULL_PACK_DATABASE_NAME),
            "sha256": database_hash,
            "bytes": database_bytes,
        },
        "schema": {
            "algorithm": SCHEMA_FINGERPRINT_ALGORITHM,
            "fingerprint": schema_fingerprint,
        },
        "explanationProfile": config.explanation_profile,
        "allowMissingExamOccurrences": True,
        "examSources": exam_sources,
        "reports": {
            "buildSummary": _asset_path(f"reports/{FULL_PACK_BUILD_SUMMARY_NAME}"),
            "dataQuality": _asset_path(f"reports/{FULL_PACK_QUALITY_REPORT_NAME}"),
        },
        "quality": {
            "importedQuestions": table_counts["questions"],
            "sourcePackQuestions": sum(
                record["questionCount"] for record in source_pack_records
            ),
            "sourcePacks": len(source_pack_records),
        },
        "generatedAt": generated_at,
        "pack": {"id": FULL_PACK_ID, "label": FULL_PACK_LABEL},
    }
    _write_json(manifest_path, manifest)
    return _validate_built_pack(
        _full_pack_definition(),
        database_path=database_path,
        hash_path=hash_path,
        manifest_path=manifest_path,
        build_summary_path=build_summary_path,
        quality_report_path=quality_report_path,
    )


def _validate_built_pack(
    definition: PackDefinition,
    *,
    database_path: Path,
    hash_path: Path,
    manifest_path: Path,
    build_summary_path: Path,
    quality_report_path: Path,
) -> BuiltPack:
    for path, description in (
        (database_path, "pack database"),
        (hash_path, "pack SHA-256 sidecar"),
        (manifest_path, "pack manifest"),
        (build_summary_path, "pack build summary"),
        (quality_report_path, "pack quality report"),
    ):
        _required_nonempty_file(path, description)

    actual_hash = _sha256_file(database_path)
    sidecar_hash = hash_path.read_text(encoding="utf-8").strip().lower()
    if not SHA256_PATTERN.fullmatch(sidecar_hash) or sidecar_hash != actual_hash:
        raise PackBuildError(
            f"SHA-256 sidecar mismatch for {definition.pack_id}: "
            f"{sidecar_hash!r} != {actual_hash}"
        )

    manifest = _read_json(manifest_path, description="pack manifest")
    quality = _read_json(quality_report_path, description="pack quality report")
    if not isinstance(manifest, dict) or not isinstance(quality, dict):
        raise PackBuildError(f"Invalid report object for {definition.pack_id}")
    expected_pack = {"id": definition.pack_id, "label": definition.label}
    if manifest.get("pack") != expected_pack or quality.get("pack") != expected_pack:
        raise PackBuildError(
            f"Compiler pack metadata mismatch for {definition.pack_id}"
        )
    manifest_resolution = manifest.get("duplicateRevisionResolution")
    quality_resolution = quality.get("duplicateRevisionResolution")
    quality_overrides = (
        quality_resolution.get("crossInputOverrides")
        if isinstance(quality_resolution, dict)
        else None
    )
    manifest_override_samples = (
        manifest_resolution.get("crossInputOverrideSamples")
        if isinstance(manifest_resolution, dict)
        else None
    )

    def resolution_records_match(
        count_key: str,
        samples_key: str,
        records_key: str,
    ) -> bool:
        if not isinstance(manifest_resolution, dict) or not isinstance(
            quality_resolution,
            dict,
        ):
            return False
        count = quality_resolution.get(count_key)
        samples = manifest_resolution.get(samples_key)
        quality_samples = quality_resolution.get(samples_key)
        records = quality_resolution.get(records_key)
        if (
            not isinstance(count, int)
            or not isinstance(samples, list)
            or not isinstance(quality_samples, list)
            or not isinstance(records, list)
            or count != len(records)
        ):
            return False
        expected = records[:DUPLICATE_REVISION_OVERRIDE_SAMPLE_LIMIT]
        return samples == expected and quality_samples == expected

    resolution_evidence_matches = all(
        resolution_records_match(*keys)
        for keys in (
            (
                "crossInputOverrideCount",
                "crossInputOverrideSamples",
                "crossInputOverrides",
            ),
            (
                "crossInputMetadataChangeCount",
                "crossInputMetadataChangeSamples",
                "crossInputMetadataChanges",
            ),
            (
                "supersededByQuarantinedWinnerCount",
                "supersededByQuarantinedWinnerSamples",
                "supersededByQuarantinedWinner",
            ),
            (
                "duplicateQuarantinedCandidatesCount",
                "duplicateQuarantinedCandidatesSamples",
                "duplicateQuarantinedCandidates",
            ),
        )
    )
    if (
        not isinstance(manifest_resolution, dict)
        or not isinstance(quality_resolution, dict)
        or manifest_resolution.get("policy") != definition.duplicate_revision_policy
        or quality_resolution.get("policy") != definition.duplicate_revision_policy
        or manifest_resolution.get("crossInputOverrideCount")
        != quality_resolution.get("crossInputOverrideCount")
        or not isinstance(manifest_override_samples, list)
        or not isinstance(quality_overrides, list)
        or not resolution_evidence_matches
    ):
        raise PackBuildError(
            f"Duplicate revision policy/report mismatch for {definition.pack_id}"
        )
    database_metadata = manifest.get("database")
    if not isinstance(database_metadata, dict):
        raise PackBuildError(f"Manifest database metadata missing for {definition.pack_id}")
    database_bytes = database_path.stat().st_size
    database_asset = _asset_path(database_path.name)
    manifest_asset = _asset_path(manifest_path.name)
    sha256_asset = _asset_path(hash_path.name)
    if (
        database_metadata.get("path") != database_asset
        or database_metadata.get("sha256") != actual_hash
        or database_metadata.get("bytes") != database_bytes
    ):
        raise PackBuildError(
            f"Manifest database metadata mismatch for {definition.pack_id}"
        )

    schema_version, question_count = _sqlite_pack_counts(database_path)
    if question_count <= 0:
        raise PackBuildError(
            f"Nonempty source pack {definition.pack_id} compiled zero questions"
        )
    if manifest.get("contentSchemaVersion") != schema_version:
        raise PackBuildError(
            f"Schema version mismatch for {definition.pack_id}: "
            f"manifest={manifest.get('contentSchemaVersion')}, sqlite={schema_version}"
        )
    manifest_quality = manifest.get("quality")
    quality_summary = quality.get("summary")
    if (
        quality.get("buildStatus") != "passed"
        or not isinstance(manifest_quality, dict)
        or manifest_quality.get("importedQuestions") != question_count
        or not isinstance(quality_summary, dict)
        or quality_summary.get("questions") != question_count
    ):
        raise PackBuildError(
            f"Question-count/report mismatch for {definition.pack_id}"
        )
    return BuiltPack(
        pack_id=definition.pack_id,
        label=definition.label,
        question_count=question_count,
        database_asset=database_asset,
        manifest_asset=manifest_asset,
        sha256_asset=sha256_asset,
        sha256=actual_hash,
        database_bytes=database_bytes,
    )


def _build_one_pack(
    config: BuildConfig,
    definition: PackDefinition,
    sources: Sequence[Path],
    staging: Path,
    environment: Mapping[str, str],
) -> BuiltPack:
    metadata_directory = staging / "metadata"
    reports_directory = staging / "reports"
    identity_registry_path = (
        metadata_directory / f"{definition.pack_id}_content_identity_registry.json"
    )
    taxonomy_path = (
        metadata_directory / f"{definition.pack_id}_curriculum_taxonomy.json"
    )
    database_path = staging / f"{definition.pack_id}_questions.db"
    hash_path = staging / f"{database_path.name}.sha256"
    manifest_path = staging / f"{database_path.name}.manifest.json"
    build_summary_path = reports_directory / f"{definition.pack_id}_build_summary.md"
    quality_report_path = (
        reports_directory / f"{definition.pack_id}_data_quality_report.json"
    )

    _materialize_identity_registry(definition, identity_registry_path)
    if definition.taxonomy != "auto":
        _materialize_explicit_taxonomy(definition, taxonomy_path)
    reports_directory.mkdir(parents=True, exist_ok=True)
    command = _compiler_command(
        config,
        definition,
        sources,
        database_path=database_path,
        taxonomy_path=taxonomy_path,
        identity_registry_path=identity_registry_path,
        build_summary_path=build_summary_path,
        quality_report_path=quality_report_path,
    )
    print(
        f"Building {definition.pack_id} ({definition.label}) from "
        f"{len(sources)} source file(s)...",
        flush=True,
    )
    completed = subprocess.run(
        command,
        cwd=config.compiler_path.parent,
        env=dict(environment),
        check=False,
    )
    if completed.returncode != 0:
        raise PackBuildError(
            f"Compiler failed for nonempty pack {definition.pack_id} "
            f"with exit code {completed.returncode}"
        )

    _required_nonempty_file(taxonomy_path, "pack taxonomy")
    _required_nonempty_file(identity_registry_path, "pack identity registry")
    _normalize_manifest_paths(
        manifest_path,
        definition=definition,
        database_asset=_asset_path(database_path.name),
        taxonomy_asset=_asset_path(f"metadata/{taxonomy_path.name}"),
        identity_registry_asset=_asset_path(f"metadata/{identity_registry_path.name}"),
        build_summary_asset=_asset_path(f"reports/{build_summary_path.name}"),
        quality_report_asset=_asset_path(f"reports/{quality_report_path.name}"),
    )
    return _validate_built_pack(
        definition,
        database_path=database_path,
        hash_path=hash_path,
        manifest_path=manifest_path,
        build_summary_path=build_summary_path,
        quality_report_path=quality_report_path,
    )


def _write_and_validate_catalog(
    staging: Path,
    default_pack_id: str,
    built_packs: Sequence[BuiltPack],
    generated_at: str,
) -> None:
    built_ids = {pack.pack_id for pack in built_packs}
    if default_pack_id not in built_ids:
        raise PackBuildError(
            f"Default pack {default_pack_id!r} has no usable questions"
        )
    catalog = {
        "formatVersion": CATALOG_FORMAT_VERSION,
        "defaultPackId": default_pack_id,
        "generatedAt": generated_at,
        "packs": [pack.to_catalog_json() for pack in built_packs],
    }
    catalog_path = staging / "catalog.json"
    _write_json(catalog_path, catalog)
    decoded = _read_json(catalog_path, description="pack catalog")
    if decoded != catalog:
        raise PackBuildError("Pack catalog failed deterministic round-trip validation")
    for pack in built_packs:
        database_path = staging / Path(pack.database_asset).name
        manifest_path = staging / Path(pack.manifest_asset).name
        hash_path = staging / Path(pack.sha256_asset).name
        if (
            _sha256_file(database_path) != pack.sha256
            or database_path.stat().st_size != pack.database_bytes
            or not manifest_path.is_file()
            or not hash_path.is_file()
        ):
            raise PackBuildError(f"Catalog artifact validation failed for {pack.pack_id}")


def _remove_legacy_seed_assets(assets_database_directory: Path) -> None:
    for name in (
        "questions.db",
        "questions.db.sha256",
        "questions.db.manifest.json",
    ):
        path = assets_database_directory / name
        if path.is_file():
            path.unlink()
            print(f"Removed legacy bundled seed: {path}", flush=True)


def _resolve_default_pack_id(
    registry: PackRegistry,
    built_packs: Sequence[BuiltPack],
    selected_pack_ids: Sequence[str] | None,
) -> str:
    built_ids = {pack.pack_id for pack in built_packs}
    if registry.default_pack_id in built_ids:
        return registry.default_pack_id
    if selected_pack_ids is not None:
        for pack_id in selected_pack_ids:
            if pack_id in built_ids:
                return pack_id
    return built_packs[0].pack_id


def _remove_unpublished_pack_artifacts(
    staging: Path,
    source_packs: Sequence[tuple[PackDefinition, BuiltPack]],
    published_pack_ids: set[str],
) -> None:
    for definition, built_pack in source_packs:
        if definition.pack_id in published_pack_ids:
            continue
        for relative_asset in (
            built_pack.database_asset,
            built_pack.manifest_asset,
            built_pack.sha256_asset,
            _asset_path(
                f"metadata/{definition.pack_id}_content_identity_registry.json"
            ),
            _asset_path(f"metadata/{definition.pack_id}_curriculum_taxonomy.json"),
            _asset_path(f"reports/{definition.pack_id}_build_summary.md"),
            _asset_path(f"reports/{definition.pack_id}_data_quality_report.json"),
        ):
            path = staging / Path(relative_asset).relative_to("assets/database/packs")
            if path.is_file():
                path.unlink()


def build_university_packs(
    config: BuildConfig,
    *,
    environment: Mapping[str, str] | None = None,
    warn: WarningSink = _default_warning_sink,
) -> BuildResult:
    if config.explanation_profile not in EXPLANATION_PROFILES:
        raise PackBuildError(
            f"Unsupported explanation profile: {config.explanation_profile}"
        )
    if not config.compiler_path.is_file():
        raise PackBuildError(f"Question compiler not found: {config.compiler_path}")

    effective_environment = dict(os.environ if environment is None else environment)
    generated_at = _generated_at(effective_environment)
    registry = load_pack_registry(config.registry_path, config.data_root)
    audit_unregistered_source_directories(registry, config.data_root)
    definitions_by_id = {definition.pack_id: definition for definition in registry.packs}
    selected_pack_ids = config.selected_pack_ids
    if selected_pack_ids is not None:
        unknown = sorted(
            pack_id
            for pack_id in selected_pack_ids
            if pack_id != FULL_PACK_ID and pack_id not in definitions_by_id
        )
        if unknown:
            available = _format_pack_choices((*definitions_by_id, FULL_PACK_ID))
            raise PackBuildError(
                f"Unknown selected pack id(s): {', '.join(unknown)}. "
                f"Available packs: {available}"
            )
        if not selected_pack_ids:
            raise PackBuildError("At least one selected pack id is required")

    if selected_pack_ids is None:
        publish_university_ids = set(definitions_by_id)
        build_full_pack = config.include_full_pack
    else:
        publish_university_ids = set(selected_pack_ids) - {FULL_PACK_ID}
        build_full_pack = FULL_PACK_ID in selected_pack_ids
    if not publish_university_ids and not build_full_pack:
        raise PackBuildError("No packs selected for publication")

    source_pack_ids = set(definitions_by_id) if build_full_pack else publish_university_ids
    assets_database_directory = config.assets_database_directory.resolve()
    assets_database_directory.mkdir(parents=True, exist_ok=True)
    destination = assets_database_directory / "packs"
    staging = assets_database_directory / ".packs.staging"
    backup = assets_database_directory / ".packs.previous"
    _recover_publication(destination, staging, backup)

    discovered: list[tuple[PackDefinition, tuple[Path, ...]]] = []
    skipped: list[str] = []
    for definition in registry.packs:
        if definition.pack_id not in source_pack_ids:
            continue
        sources = discover_pack_sources(definition, warn=warn)
        if not sources:
            skipped.append(definition.pack_id)
            continue
        discovered.append((definition, sources))
    requested_empty = (
        sorted(publish_university_ids.intersection(skipped))
        if selected_pack_ids is not None
        else []
    )
    if requested_empty:
        raise PackBuildError(
            "Selected pack(s) have zero usable question rows: "
            f"{', '.join(requested_empty)}"
        )
    if build_full_pack and not discovered:
        raise PackBuildError("Full pack requires at least one usable university pack")
    if not discovered and publish_university_ids:
        raise PackBuildError("No selected university contains usable question rows")

    staging.mkdir(parents=True, exist_ok=False)
    source_built: list[tuple[PackDefinition, BuiltPack]] = []
    published: list[BuiltPack] = []
    try:
        for definition, sources in discovered:
            built_pack = _build_one_pack(
                config,
                definition,
                sources,
                staging,
                effective_environment,
            )
            source_built.append((definition, built_pack))
            if definition.pack_id in publish_university_ids:
                published.append(built_pack)
        if build_full_pack:
            full_pack = _build_full_pack(
                config,
                source_built,
                staging,
                generated_at,
            )
            if selected_pack_ids is None or FULL_PACK_ID in selected_pack_ids:
                published.append(full_pack)
            _remove_unpublished_pack_artifacts(
                staging,
                source_built,
                {pack.pack_id for pack in published},
            )
        if not published:
            raise PackBuildError("No selected pack produced publishable questions")
        default_pack_id = _resolve_default_pack_id(
            registry,
            published,
            selected_pack_ids,
        )
        _write_and_validate_catalog(staging, default_pack_id, published, generated_at)
        _publish_directory_atomically(staging, destination, backup)
    except BaseException:
        _safe_remove_tree(staging, assets_database_directory)
        raise

    if config.remove_legacy_seed:
        _remove_legacy_seed_assets(assets_database_directory)
    print(
        f"Published {len(published)} question pack(s) atomically to {destination}",
        flush=True,
    )
    return BuildResult(destination, tuple(published), tuple(skipped), default_pack_id)


def _argument_parser(script_root: Path) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Build and atomically publish configured university question packs."
    )
    parser.add_argument(
        "--registry",
        type=Path,
        default=script_root / "data" / "packs.json",
        help="Pack registry JSON (default: data/packs.json).",
    )
    parser.add_argument(
        "--data-root",
        type=Path,
        help="Source-data root (default: directory containing the registry).",
    )
    parser.add_argument(
        "--compiler",
        type=Path,
        default=script_root / "import_questions_db_to_flutter.py",
        help="Question snapshot compiler entrypoint.",
    )
    parser.add_argument(
        "--assets-database-dir",
        type=Path,
        default=script_root / ".." / ".." / "icosionapp" / "assets" / "database",
        help="Flutter assets/database directory that owns packs/.",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python executable used for compiler subprocesses.",
    )
    explanation_group = parser.add_mutually_exclusive_group()
    explanation_group.add_argument(
        "--explanation-profile",
        choices=EXPLANATION_PROFILES,
        default=DEFAULT_EXPLANATION_PROFILE,
        help="Compiler explanation publication profile.",
    )
    explanation_group.add_argument(
        "--full-explanation",
        action="store_const",
        const="full-explanation",
        dest="explanation_profile",
        help="Publish question and option explanations (default).",
    )
    explanation_group.add_argument(
        "--without-options-explanation",
        "--without-option-explanation",
        action="store_const",
        const="without-option-explanation",
        dest="explanation_profile",
        help="Publish question explanations but omit per-option explanations.",
    )
    explanation_group.add_argument(
        "--without-questions-explanation",
        "--without-question-explanation",
        "-without-questions-explanation",
        "-without-question-explanation",
        action="store_const",
        const="without-question-explanation",
        dest="explanation_profile",
        help="Publish option explanations but omit question explanations.",
    )
    explanation_group.add_argument(
        "--without-all-explanation",
        "--without-all-explanations",
        "--without-all-explaiantions",
        action="store_const",
        const="without-all-explanation",
        dest="explanation_profile",
        help="Omit all question and option explanations.",
    )
    parser.add_argument(
        "--packs",
        type=_parse_pack_list,
        help=(
            "Comma/space-separated pack ids to publish. Include 'full' for "
            "assets/database/packs/full_questions.db."
        ),
    )
    parser.add_argument(
        "--without-full-pack",
        action="store_true",
        help="When building all universities, do not also publish the full pack.",
    )
    parser.add_argument(
        "--remove-legacy-seed",
        action="store_true",
        help=(
            "After successful pack publication only, remove questions.db and its "
            "hash/manifest sidecars from assets/database."
        ),
    )
    return parser


def _parse_args(
    parser: argparse.ArgumentParser,
    argv: Sequence[str] | None,
) -> argparse.Namespace:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    try:
        cleaned_argv, only_pack_ids = _extract_pack_only_flags(raw_argv)
    except PackBuildError as error:
        parser.error(str(error))
    args = parser.parse_args(cleaned_argv)
    listed_pack_ids = args.packs
    if listed_pack_ids is not None and only_pack_ids:
        parser.error("Use either --packs or --pack-<id>-only/--packs-<id>-only, not both.")
    args.selected_pack_ids = listed_pack_ids or (only_pack_ids or None)
    return args


def main(argv: Sequence[str] | None = None) -> int:
    script_root = Path(__file__).resolve().parent
    parser = _argument_parser(script_root)
    args = _parse_args(parser, argv)
    registry_path = args.registry.resolve()
    data_root = (
        args.data_root.resolve()
        if args.data_root is not None
        else registry_path.parent.resolve()
    )
    config = BuildConfig(
        registry_path=registry_path,
        data_root=data_root,
        compiler_path=args.compiler.resolve(),
        assets_database_directory=args.assets_database_dir.resolve(),
        python_executable=args.python,
        explanation_profile=args.explanation_profile,
        remove_legacy_seed=args.remove_legacy_seed,
        selected_pack_ids=args.selected_pack_ids,
        include_full_pack=not args.without_full_pack,
    )
    try:
        build_university_packs(config)
    except (PackBuildError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
