from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from publication_job_runner import PublicationJobError, canonical_json_bytes


class PromotionError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def _read_json(path: Path) -> dict[str, Any]:
    try:
        result = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise PromotionError(f'cannot read required JSON {path}: {error}') from error
    if not isinstance(result, dict):
        raise PromotionError(f'expected JSON object: {path}')
    return result


def _write_atomic(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('wb', delete=False, dir=path.parent, prefix='.pending-') as handle:
        handle.write(canonical_json_bytes(document))
        temporary = Path(handle.name)
    try:
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def _append_audit(audit_root: Path, receipt: dict[str, Any]) -> Path:
    audit_root.mkdir(parents=True, exist_ok=True)
    receipt_path = audit_root / f"{receipt['timestamp'].replace(':', '').replace('-', '')}_{receipt['action']}_{receipt['releaseId']}.json"
    if receipt_path.exists():
        raise PromotionError(f'audit receipt already exists: {receipt_path}')
    _write_atomic(receipt_path, receipt)
    return receipt_path


def _candidate_release_id(job_result: dict[str, Any], explicit_release_id: str | None) -> str:
    if explicit_release_id:
        return explicit_release_id
    release_sha = job_result.get('releaseSha256')
    if not isinstance(release_sha, str) or len(release_sha) != 64:
        raise PromotionError('job result has no valid releaseSha256')
    return f'candidate-{release_sha[:16]}'


def _assert_ready_candidate(job_result: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    if job_result.get('status') != 'ready_for_promotion':
        raise PromotionError('only ready_for_promotion job results may be staged')
    root_raw = job_result.get('releaseRoot')
    if not isinstance(root_raw, str) or not root_raw:
        raise PromotionError('job result has no releaseRoot')
    candidate = Path(root_raw)
    validation = _read_json(candidate / 'publication-validation.json')
    if validation.get('ready') is not True:
        raise PromotionError('candidate publication validation is not ready')
    recorded = job_result.get('validation')
    if not isinstance(recorded, dict) or recorded.get('artifacts') != validation.get('artifacts'):
        raise PromotionError('job result validation does not match candidate validation')
    return candidate, validation


def stage_candidate(*, job_result_path: Path, publication_root: Path, actor: str, release_id: str | None = None) -> dict[str, Any]:
    job_result = _read_json(job_result_path)
    candidate, validation = _assert_ready_candidate(job_result)
    target_id = _candidate_release_id(job_result, release_id)
    if '/' in target_id or '\\' in target_id or target_id in {'.', '..'}:
        raise PromotionError('release id must be a safe single path component')
    releases = publication_root / 'releases'
    destination = releases / target_id
    if destination.exists():
        raise PromotionError(f'immutable staged release already exists: {target_id}')
    releases.mkdir(parents=True, exist_ok=True)
    partial = releases / f'.staging-{target_id}-{os.getpid()}'
    if partial.exists():
        raise PromotionError(f'staging directory already exists: {partial}')
    try:
        shutil.copytree(candidate, partial)
        copied_validation = _read_json(partial / 'publication-validation.json')
        if copied_validation.get('artifacts') != validation.get('artifacts'):
            raise PromotionError('staged candidate validation differs from source candidate')
        release_manifest = {
            'schemaVersion': 1,
            'releaseId': target_id,
            'jobId': job_result.get('jobId'),
            'releaseSha256': job_result.get('releaseSha256'),
            'stagedAt': _now(),
            'sourceCandidate': str(candidate),
            'validation': copied_validation,
        }
        _write_atomic(partial / 'release-manifest.json', release_manifest)
        os.replace(partial, destination)
    finally:
        if partial.exists():
            shutil.rmtree(partial)
    receipt = {
        'schemaVersion': 1,
        'timestamp': _now(),
        'action': 'stage',
        'releaseId': target_id,
        'actor': actor,
        'jobId': job_result.get('jobId'),
        'releaseSha256': job_result.get('releaseSha256'),
    }
    _append_audit(publication_root / 'audit', receipt)
    return {'releaseId': target_id, 'path': str(destination), 'receipt': receipt}


def _load_release(publication_root: Path, release_id: str) -> dict[str, Any]:
    release_root = publication_root / 'releases' / release_id
    manifest = _read_json(release_root / 'release-manifest.json')
    validation = _read_json(release_root / 'publication-validation.json')
    if manifest.get('releaseId') != release_id or validation.get('ready') is not True:
        raise PromotionError(f'invalid staged release: {release_id}')
    return manifest


def promote(*, publication_root: Path, release_id: str, actor: str, expected_current: str | None = None, action: str = 'promote') -> dict[str, Any]:
    manifest = _load_release(publication_root, release_id)
    active_path = publication_root / 'active-release.json'
    current = _read_json(active_path) if active_path.exists() else None
    current_id = current.get('releaseId') if isinstance(current, dict) else None
    if expected_current is not None and current_id != expected_current:
        raise PromotionError(f'active release compare-and-swap failed: expected {expected_current!r}, found {current_id!r}')
    pointer = {
        'schemaVersion': 1,
        'releaseId': release_id,
        'releaseSha256': manifest.get('releaseSha256'),
        'jobId': manifest.get('jobId'),
        'activatedAt': _now(),
        'previousReleaseId': current_id,
    }
    _write_atomic(active_path, pointer)
    receipt = {
        'schemaVersion': 1,
        'timestamp': _now(),
        'action': action,
        'releaseId': release_id,
        'previousReleaseId': current_id,
        'actor': actor,
        'jobId': manifest.get('jobId'),
        'releaseSha256': manifest.get('releaseSha256'),
    }
    _append_audit(publication_root / 'audit', receipt)
    return {'active': pointer, 'receipt': receipt}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Stage and atomically promote immutable Icosion content candidates.')
    parser.add_argument('--publication-root', type=Path, required=True)
    parser.add_argument('--actor', required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    stage = commands.add_parser('stage')
    stage.add_argument('--job-result', type=Path, required=True)
    stage.add_argument('--release-id')
    activate = commands.add_parser('promote')
    activate.add_argument('--release-id', required=True)
    activate.add_argument('--expected-current')
    rollback = commands.add_parser('rollback')
    rollback.add_argument('--release-id', required=True)
    rollback.add_argument('--expected-current')
    args = parser.parse_args(argv)
    try:
        if args.command == 'stage':
            result = stage_candidate(job_result_path=args.job_result, publication_root=args.publication_root, actor=args.actor, release_id=args.release_id)
        else:
            result = promote(publication_root=args.publication_root, release_id=args.release_id, actor=args.actor, expected_current=args.expected_current, action=args.command)
    except (PromotionError, PublicationJobError) as error:
        print(json.dumps({'status': 'failed', 'failure': str(error)}, sort_keys=True))
        return 1
    print(json.dumps({'status': 'ok', **result}, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())