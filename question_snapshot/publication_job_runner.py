from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any


class PublicationJobError(RuntimeError):
    pass


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def canonical_json_bytes(document: Any) -> bytes:
    return (
        json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
        + b'\n'
    )


def _sha256(path: Path) -> str:
    digest = sha256()
    with path.open('rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise PublicationJobError(f'cannot read JSON artifact {path}: {error}') from error
    if not isinstance(value, dict):
        raise PublicationJobError(f'JSON artifact must be an object: {path}')
    return value


def _catalog_pack_ids(catalog: dict[str, Any]) -> list[str]:
    values = catalog.get('packs')
    if not isinstance(values, list) or not values:
        raise PublicationJobError('catalog must contain a non-empty packs array')
    result: list[str] = []
    for item in values:
        if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id']:
            raise PublicationJobError('each catalog pack must expose a non-empty id')
        result.append(item['id'])
    if len(set(result)) != len(result):
        raise PublicationJobError('catalog pack ids must be unique')
    return sorted(result)


def _require_file(path: Path, label: str) -> Path:
    if not path.is_file():
        raise PublicationJobError(f'required {label} is missing: {path}')
    return path


def _write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(document))


def materialize_web_packs(release_root: Path) -> list[Path]:
    """Build deterministic static web-pack metadata from the compiler candidate.

    Browser-serving paths are generated only beneath the job candidate root; they
    are not copied to active production paths by this runner.
    """
    packs_root = release_root / 'assets' / 'database' / 'packs'
    catalog_path = _require_file(packs_root / 'catalog.json', 'Flutter catalog')
    catalog = _read_json(catalog_path)
    generated: list[Path] = []
    web_root = release_root / 'edge' / 'web-packs'
    for pack_id in _catalog_pack_ids(catalog):
        database = _require_file(packs_root / f'{pack_id}_questions.db', f'{pack_id} database')
        database_hash = _require_file(
            packs_root / f'{pack_id}_questions.db.sha256', f'{pack_id} database checksum'
        ).read_text(encoding='utf-8').strip().split()[0]
        manifest_path = _require_file(
            packs_root / f'{pack_id}_questions.db.manifest.json', f'{pack_id} database manifest'
        )
        database_manifest = _read_json(manifest_path)
        pack_root = web_root / pack_id
        chunks_root = pack_root / 'chunks'
        chunks_root.mkdir(parents=True, exist_ok=True)
        chunk = chunks_root / '0.db'
        shutil.copyfile(database, chunk)
        if _sha256(chunk) != _sha256(database):
            raise PublicationJobError(f'web chunk copy checksum mismatch for {pack_id}')
        manifest = {
            'schemaVersion': 1,
            'packId': pack_id,
            'catalogSha256': _sha256(catalog_path),
            'databaseSha256': database_hash,
            'databaseManifestSha256': _sha256(manifest_path),
            'compilerManifest': database_manifest,
            'chunks': [{'ordinal': 0, 'path': 'chunks/0.db', 'sha256': _sha256(chunk)}],
        }
        media_manifest = {'schemaVersion': 1, 'packId': pack_id, 'media': []}
        validation = {
            'schemaVersion': 1,
            'packId': pack_id,
            'ready': True,
            'databaseSha256': database_hash,
            'chunkSha256': _sha256(chunk),
            'mediaCount': 0,
        }
        for path, document in (
            (pack_root / 'manifest.json', manifest),
            (pack_root / 'media.manifest.json', media_manifest),
            (pack_root / 'reports' / 'validation.json', validation),
        ):
            _write_json(path, document)
            generated.append(path)
        generated.append(chunk)
    shutil.copyfile(catalog_path, web_root / 'catalog.json')
    generated.append(web_root / 'catalog.json')
    return generated


def validate_complete_artifacts(release_root: Path) -> dict[str, Any]:
    packs_root = release_root / 'assets' / 'database' / 'packs'
    catalog_path = _require_file(packs_root / 'catalog.json', 'Flutter catalog')
    pack_ids = _catalog_pack_ids(_read_json(catalog_path))
    required: list[Path] = [catalog_path]
    for pack_id in pack_ids:
        required.extend(
            [
                packs_root / f'{pack_id}_questions.db',
                packs_root / f'{pack_id}_questions.db.sha256',
                packs_root / f'{pack_id}_questions.db.manifest.json',
                packs_root / 'reports' / f'{pack_id}_build_summary.md',
                packs_root / 'reports' / f'{pack_id}_data_quality_report.json',
                release_root / 'edge' / 'web-packs' / pack_id / 'manifest.json',
                release_root / 'edge' / 'web-packs' / pack_id / 'media.manifest.json',
                release_root / 'edge' / 'web-packs' / pack_id / 'chunks' / '0.db',
                release_root / 'edge' / 'web-packs' / pack_id / 'reports' / 'validation.json',
            ]
        )
    required.extend(
        [
            release_root / 'edge' / 'questions.db',
            release_root / 'edge' / 'questions.db.sha256',
            release_root / 'edge' / 'questions.d1.sql',
            release_root / 'edge' / 'questions.d1.sql.sha256',
            release_root / 'edge' / 'edge_manifest.json',
            release_root / 'edge' / 'build_summary.md',
            release_root / 'edge' / 'data_quality_report.json',
            release_root / 'edge' / 'web-packs' / 'catalog.json',
            release_root / 'parity-report.json',
        ]
    )
    for path in required:
        _require_file(path, 'publication artifact')
    hashes = {str(path.relative_to(release_root)).replace('\\', '/'): _sha256(path) for path in sorted(required)}
    report = {
        'schemaVersion': 1,
        'ready': True,
        'packIds': pack_ids,
        'artifactCount': len(hashes),
        'artifacts': hashes,
    }
    _write_json(release_root / 'publication-validation.json', report)
    return report


def _run_build(repo_root: Path, output_root: Path) -> tuple[list[str], str, str]:
    shell = shutil.which('pwsh') or shutil.which('powershell')
    if shell is None:
        raise PublicationJobError('PowerShell is required to invoke build-platform-release.ps1')
    script = repo_root / 'tools' / 'question_snapshot' / 'build-platform-release.ps1'
    _require_file(script, 'platform release script')
    command = [
        shell,
        '-NoProfile',
        '-ExecutionPolicy',
        'Bypass',
        '-File',
        str(script),
        '-OutputRoot',
        str(output_root),
        '-VerifyDeterminism',
    ]
    completed = subprocess.run(command, cwd=repo_root, text=True, capture_output=True, check=False)
    if completed.returncode != 0:
        raise PublicationJobError(f'compiler exited {completed.returncode}\n{completed.stderr[-4000:]}')
    return command, completed.stdout, completed.stderr


def _tool_versions() -> dict[str, str]:
    versions = {'python': sys.version.splitlines()[0]}
    for executable in ('pwsh', 'powershell'):
        path = shutil.which(executable)
        if path is not None:
            completed = subprocess.run([path, '-NoProfile', '-Command', '$PSVersionTable.PSVersion.ToString()'], text=True, capture_output=True, check=False)
            versions[executable] = completed.stdout.strip() or f'exit-{completed.returncode}'
            break
    return versions


def execute_job(*, job_id: str, repo_root: Path, output_root: Path, skip_build: bool = False) -> dict[str, Any]:
    started_at = _utc_now()
    result: dict[str, Any] = {
        'schemaVersion': 1,
        'jobId': job_id,
        'startedAt': started_at,
        'toolVersions': _tool_versions(),
        'releaseRoot': str(output_root),
    }
    stdout = ''
    stderr = ''
    command: list[str] | None = None
    try:
        if skip_build:
            if not output_root.is_dir():
                raise PublicationJobError('--skip-build requires an existing output root')
        else:
            if output_root.exists():
                raise PublicationJobError('output root must not exist before a compiler job starts')
            command, stdout, stderr = _run_build(repo_root, output_root)
        generated = materialize_web_packs(output_root)
        validation = validate_complete_artifacts(output_root)
        result.update(
            {
                'status': 'ready_for_promotion',
                'completedAt': _utc_now(),
                'command': command,
                'stdout': stdout[-16000:],
                'stderr': stderr[-16000:],
                'generatedWebArtifacts': [str(path.relative_to(output_root)).replace('\\', '/') for path in generated],
                'validation': validation,
                'releaseSha256': sha256(canonical_json_bytes(validation)).hexdigest(),
            }
        )
    except Exception as error:
        result.update(
            {
                'status': 'failed',
                'completedAt': _utc_now(),
                'command': command,
                'stdout': stdout[-16000:],
                'stderr': (stderr + '\n' + str(error))[-16000:],
                'failure': str(error),
            }
        )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Execute a deterministic Icosion publication job outside browser request latency.')
    parser.add_argument('--job-id', required=True)
    parser.add_argument('--repo-root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--output-root', type=Path, required=True)
    parser.add_argument('--result-out', type=Path, required=True)
    parser.add_argument('--skip-build', action='store_true')
    args = parser.parse_args(argv)
    result = execute_job(
        job_id=args.job_id,
        repo_root=args.repo_root.resolve(),
        output_root=args.output_root.resolve(),
        skip_build=args.skip_build,
    )
    _write_json(args.result_out, result)
    return 0 if result['status'] == 'ready_for_promotion' else 1


if __name__ == '__main__':
    raise SystemExit(main())