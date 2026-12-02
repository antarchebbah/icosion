from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from typing import Any

ADMIN_AUTHORING_IMPORT_SCHEMA_VERSION = 1


class TransitionContractError(ValueError):
    pass


def canonical_json_bytes(document: Any) -> bytes:
    return (
        json.dumps(
            document,
            ensure_ascii=False,
            sort_keys=True,
            separators=(',', ':'),
        ).encode('utf-8')
        + b'\n'
    )


def document_sha256(document: Any) -> str:
    return sha256(canonical_json_bytes(document)).hexdigest()


def _require_mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise TransitionContractError(f'{label} must be a JSON object')
    return value


def _require_list(value: Any, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise TransitionContractError(f'{label} must be a JSON list')
    return value


def build_admin_import_package(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Normalize the read-only external JSON export for idempotent ADMIN_DB import.

    The returned document deliberately keeps each unknown content field inside the
    question payload. It is a deterministic import package, not a write command.
    """
    if snapshot.get('schema_version') != 1:
        raise TransitionContractError('unsupported authoring snapshot schema_version')
    bank = _require_mapping(snapshot.get('bank'), 'bank')
    source_key = bank.get('slug')
    if not isinstance(source_key, str) or not source_key:
        raise TransitionContractError('bank.slug must be a non-empty string')

    questions = _require_list(snapshot.get('questions'), 'questions')
    relationships = _require_list(snapshot.get('relationships'), 'relationships')
    quarantines = _require_list(snapshot.get('quarantines'), 'quarantines')
    quarantine_by_question: dict[str, str] = {}
    for raw_quarantine in quarantines:
        quarantine = _require_mapping(raw_quarantine, 'quarantines item')
        question_key = quarantine.get('question_source_id') or quarantine.get('question_key')
        reason = quarantine.get('reason') or quarantine.get('quarantine_reason')
        if not isinstance(question_key, str) or not question_key:
            raise TransitionContractError('quarantine question_source_id must be a non-empty string')
        if not isinstance(reason, str) or not reason.strip():
            raise TransitionContractError(f'quarantine reason for {question_key!r} must be a non-empty string')
        if len(reason.strip()) > 500:
            raise TransitionContractError(f'quarantine reason for {question_key!r} is too long')
        previous_reason = quarantine_by_question.get(question_key)
        if previous_reason is not None and previous_reason != reason.strip():
            raise TransitionContractError(f'question {question_key!r} has conflicting quarantine reasons')
        quarantine_by_question[question_key] = reason.strip()
    revisions: list[dict[str, Any]] = []
    fingerprints: dict[str, str] = {}
    for raw_question in questions:
        question = _require_mapping(raw_question, 'questions item')
        question_key = question.get('source_id')
        if not isinstance(question_key, str) or not question_key:
            raise TransitionContractError('question source_id must be a non-empty string')
        fingerprint = document_sha256(question)
        previous = fingerprints.get(question_key)
        if previous is not None:
            if previous != fingerprint:
                raise TransitionContractError(
                    f'question {question_key!r} has conflicting source revisions'
                )
            continue
        fingerprints[question_key] = fingerprint
        quarantine_reason = quarantine_by_question.get(question_key)
        revision = {
            'question_key': question_key,
            'revision': 1,
            'state': 'quarantined' if quarantine_reason else 'draft',
            'source_revision_sha256': fingerprint,
            'content': question,
        }
        if quarantine_reason:
            revision['review_reason'] = quarantine_reason
        revisions.append(revision)

    unknown_quarantine_questions = sorted(set(quarantine_by_question) - set(fingerprints))
    if unknown_quarantine_questions:
        raise TransitionContractError(
            f'quarantine references unknown question(s): {", ".join(unknown_quarantine_questions)}'
        )

    normalized_relationships: list[dict[str, Any]] = []
    for raw_relationship in relationships:
        relationship = _require_mapping(raw_relationship, 'relationships item')
        question_key = relationship.get('question_source_id')
        quiz_key = relationship.get('source_quiz_local_key')
        ordinal = relationship.get('ordinal')
        if question_key not in fingerprints:
            raise TransitionContractError(
                f'relationship references unknown question {question_key!r}'
            )
        if not isinstance(quiz_key, str) or not quiz_key:
            raise TransitionContractError('relationship source_quiz_local_key must be non-empty')
        if not isinstance(ordinal, int) or ordinal < 0:
            raise TransitionContractError('relationship ordinal must be a non-negative integer')
        normalized_relationships.append(
            {
                'source_quiz_local_key': quiz_key,
                'source_quiz_id': relationship.get('source_quiz_id'),
                'question_key': question_key,
                'ordinal': ordinal,
            }
        )

    counts = {
        'questions': len(revisions),
        'relationships': len(normalized_relationships),
        'categories': len(_require_list(snapshot.get('categories'), 'categories')),
        'subcategories': len(_require_list(snapshot.get('subcategories'), 'subcategories')),
        'source_quizzes': len(_require_list(snapshot.get('source_quizzes'), 'source_quizzes')),
        'quarantines': len(quarantines),
        'quarantined_questions': len(quarantine_by_question),
    }
    snapshot_copy = json.loads(canonical_json_bytes(snapshot).decode('utf-8'))
    return {
        'schema_version': ADMIN_AUTHORING_IMPORT_SCHEMA_VERSION,
        'source': {
            'source_key': source_key,
            'source_kind': 'external_json',
            'authoring_snapshot_sha256': document_sha256(snapshot_copy),
        },
        'counts': counts,
        'question_revisions': sorted(revisions, key=lambda item: item['question_key']),
        'relationships': sorted(
            normalized_relationships,
            key=lambda item: (item['source_quiz_local_key'], item['ordinal'], item['question_key']),
        ),
        'source_snapshot': snapshot_copy,
    }


def compare_admin_import_packages(
    expected: dict[str, Any], actual: dict[str, Any]
) -> dict[str, Any]:
    """Produce a reviewable equivalence report before an authoring-source cutover."""
    expected_revisions = {
        item['question_key']: item['source_revision_sha256']
        for item in _require_list(expected.get('question_revisions'), 'expected.question_revisions')
    }
    actual_revisions = {
        item['question_key']: item['source_revision_sha256']
        for item in _require_list(actual.get('question_revisions'), 'actual.question_revisions')
    }
    expected_relationships = {
        canonical_json_bytes(item).decode('utf-8')
        for item in _require_list(expected.get('relationships'), 'expected.relationships')
    }
    actual_relationships = {
        canonical_json_bytes(item).decode('utf-8')
        for item in _require_list(actual.get('relationships'), 'actual.relationships')
    }
    missing_questions = sorted(set(expected_revisions) - set(actual_revisions))
    unexpected_questions = sorted(set(actual_revisions) - set(expected_revisions))
    changed_questions = sorted(
        key
        for key in set(expected_revisions) & set(actual_revisions)
        if expected_revisions[key] != actual_revisions[key]
    )
    missing_relationships = sorted(expected_relationships - actual_relationships)
    unexpected_relationships = sorted(actual_relationships - expected_relationships)
    expected_counts = _require_mapping(expected.get('counts'), 'expected.counts')
    actual_counts = _require_mapping(actual.get('counts'), 'actual.counts')
    count_differences = {
        key: {'expected': expected_counts.get(key), 'actual': actual_counts.get(key)}
        for key in sorted(set(expected_counts) | set(actual_counts))
        if expected_counts.get(key) != actual_counts.get(key)
    }
    equivalent = not any(
        (
            missing_questions,
            unexpected_questions,
            changed_questions,
            missing_relationships,
            unexpected_relationships,
            count_differences,
        )
    )
    return {
        'equivalent': equivalent,
        'expected_snapshot_sha256': _require_mapping(expected.get('source'), 'expected.source').get(
            'authoring_snapshot_sha256'
        ),
        'actual_snapshot_sha256': _require_mapping(actual.get('source'), 'actual.source').get(
            'authoring_snapshot_sha256'
        ),
        'count_differences': count_differences,
        'missing_question_keys': missing_questions,
        'unexpected_question_keys': unexpected_questions,
        'changed_question_keys': changed_questions,
        'missing_relationships': missing_relationships,
        'unexpected_relationships': unexpected_relationships,
    }


def _read_json(path: Path) -> dict[str, Any]:
    return _require_mapping(json.loads(path.read_text(encoding='utf-8')), str(path))


def _write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(document))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Build and compare ADMIN_DB authoring transition packages.')
    subparsers = parser.add_subparsers(dest='command', required=True)
    build = subparsers.add_parser('build')
    build.add_argument('--snapshot', required=True, type=Path)
    build.add_argument('--out', required=True, type=Path)
    compare = subparsers.add_parser('compare')
    compare.add_argument('--expected', required=True, type=Path)
    compare.add_argument('--actual', required=True, type=Path)
    compare.add_argument('--out', required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == 'build':
        _write_json(args.out, build_admin_import_package(_read_json(args.snapshot)))
        return 0
    report = compare_admin_import_packages(_read_json(args.expected), _read_json(args.actual))
    _write_json(args.out, report)
    return 0 if report['equivalent'] else 2


if __name__ == '__main__':
    raise SystemExit(main())