from __future__ import annotations

import json
import re
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Any, Iterable

ROOT_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "urn:icosion:content-identity:v2")
QUESTION_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "question")
CATEGORY_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "category")
SUBCATEGORY_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "subcategory")
CLINICAL_CASE_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "clinical-case")
OPTION_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "option")
SOURCE_QUIZ_NAMESPACE = uuid.uuid5(ROOT_NAMESPACE, "source-quiz")

IDENTITY_EPOCH = 2
QUESTION_REVISION_ALGORITHM = "question-revision-v3"
CLINICAL_CASE_REVISION_ALGORITHM = "clinical-case-revision-v1"
UUID_PATTERN = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ContentIdentityRegistry:
    source_authority: str = "icosion-legacy-algiers"
    taxonomy_authority: str = "icosion-curriculum-algiers"
    collection_authority: str = "icosion-legacy-algiers"
    allowed_temporary_clinical_case_ids: frozenset[str] = frozenset()
    temporary_clinical_case_id_aliases: tuple[tuple[str, str], ...] = ()
    allowed_duplicate_question_revision_conflict_ids: frozenset[str] = frozenset()

    @classmethod
    def from_json(cls, decoded: Any) -> "ContentIdentityRegistry":
        if decoded is None:
            return cls()
        if not isinstance(decoded, dict):
            raise ValueError("Content identity registry must be a JSON object.")
        return cls(
            source_authority=canonical_component(
                decoded.get("sourceAuthority", cls.source_authority)
            ),
            taxonomy_authority=canonical_component(
                decoded.get("taxonomyAuthority", cls.taxonomy_authority)
            ),
            collection_authority=canonical_component(
                decoded.get("collectionAuthority", cls.collection_authority)
            ),
            allowed_temporary_clinical_case_ids=frozenset(
                canonical_component(value)
                for value in decoded.get("allowedTemporaryClinicalCaseIds", [])
            ),
            temporary_clinical_case_id_aliases=(
                _temporary_clinical_case_aliases(decoded)
            ),
            allowed_duplicate_question_revision_conflict_ids=frozenset(
                canonical_component(value)
                for value in decoded.get(
                    "allowedDuplicateQuestionRevisionConflictIds",
                    [],
                )
            ),
        )

    def to_manifest(self) -> dict[str, Any]:
        return {
            "identityEpoch": IDENTITY_EPOCH,
            "sourceAuthority": self.source_authority,
            "taxonomyAuthority": self.taxonomy_authority,
            "collectionAuthority": self.collection_authority,
            "namespaces": namespace_manifest(),
            "questionRevisionAlgorithm": QUESTION_REVISION_ALGORITHM,
            "clinicalCaseRevisionAlgorithm": CLINICAL_CASE_REVISION_ALGORITHM,
            "temporaryClinicalCaseIdAliases": dict(
                self.temporary_clinical_case_id_aliases
            ),
        }

    def resolve_clinical_case_id(self, value: Any) -> str:
        canonical = canonical_component(value)
        return dict(self.temporary_clinical_case_id_aliases).get(
            canonical,
            canonical,
        )


def _temporary_clinical_case_aliases(
    decoded: dict[str, Any],
) -> tuple[tuple[str, str], ...]:
    raw_aliases = decoded.get("temporaryClinicalCaseIdAliases", {})
    if not isinstance(raw_aliases, dict):
        raise ValueError(
            "temporaryClinicalCaseIdAliases must be a JSON object."
        )
    aliases: list[tuple[str, str]] = []
    for raw_source, raw_target in raw_aliases.items():
        source = canonical_component(raw_source)
        target = canonical_component(raw_target)
        if not source.startswith("temp-master-"):
            raise ValueError(
                "Temporary clinical-case alias sources must start with "
                f"'temp-master-': {source!r}."
            )
        if target.startswith("temp-master-") or source == target:
            raise ValueError(
                "Temporary clinical-case aliases must resolve to a stable, "
                f"non-temporary id: {source!r} -> {target!r}."
            )
        aliases.append((source, target))
    return tuple(sorted(aliases))


def namespace_manifest() -> dict[str, str]:
    return {
        "root": str(ROOT_NAMESPACE),
        "question": str(QUESTION_NAMESPACE),
        "category": str(CATEGORY_NAMESPACE),
        "subcategory": str(SUBCATEGORY_NAMESPACE),
        "clinicalCase": str(CLINICAL_CASE_NAMESPACE),
        "option": str(OPTION_NAMESPACE),
        "sourceQuiz": str(SOURCE_QUIZ_NAMESPACE),
    }


def canonical_component(value: Any) -> str:
    if value is None or isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"Invalid identity component: {value!r}")
    if isinstance(value, int):
        text = str(value)
    else:
        text = str(value)
    text = unicodedata.normalize("NFC", text).strip()
    if not text:
        raise ValueError("Identity component cannot be blank.")
    return text


def canonical_uuid(namespace: uuid.UUID, components: Iterable[Any]) -> str:
    canonical = [
        canonical_component(component)
        for component in components
    ]
    name = json.dumps(
        canonical,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return str(uuid.uuid5(namespace, name))


def question_uuid(source_authority: str, external_question_id: Any) -> str:
    return canonical_uuid(QUESTION_NAMESPACE, [source_authority, external_question_id])


def category_uuid(taxonomy_authority: str, external_category_id: Any) -> str:
    return canonical_uuid(CATEGORY_NAMESPACE, [taxonomy_authority, external_category_id])


def subcategory_uuid(category_source_key: str, external_subcategory_id: Any) -> str:
    return canonical_uuid(
        SUBCATEGORY_NAMESPACE,
        [category_source_key, external_subcategory_id],
    )


def clinical_case_uuid(source_authority: str, external_case_id: Any) -> str:
    return canonical_uuid(CLINICAL_CASE_NAMESPACE, [source_authority, external_case_id])


def source_quiz_uuid(collection_authority: str, external_bundle_id: Any) -> str:
    return canonical_uuid(SOURCE_QUIZ_NAMESPACE, [collection_authority, external_bundle_id])


def is_uuid(value: str | None) -> bool:
    return bool(value and UUID_PATTERN.fullmatch(value))


def is_sha256(value: str | None) -> bool:
    return bool(value and SHA256_PATTERN.fullmatch(value))
