#!/usr/bin/env python3
"""Export one compiler-validated Flutter SQLite pack to the Edge D1 artifact set."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import tempfile
from typing import Sequence

import import_questions_db_to_hono as hono


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(allow_abbrev=False)
    value.add_argument('--sqlite', required=True)
    value.add_argument('--compiler-manifest', required=True)
    value.add_argument('--compiler-sha256', required=True)
    value.add_argument('--build-summary', required=True)
    value.add_argument('--quality-report', required=True)
    value.add_argument('--pack-id', required=True)
    value.add_argument('--pack-label', required=True)
    value.add_argument('--sqlite-out', required=True)
    value.add_argument('--d1-sql-out', required=True)
    value.add_argument('--manifest-out', required=True)
    value.add_argument('--build-summary-out', required=True)
    value.add_argument('--quality-report-out', required=True)
    value.add_argument('--imported-at')
    value.add_argument('--overwrite', action='store_true')
    value.add_argument('--no-roundtrip-check', action='store_true')
    value.add_argument(
        '--allow-quarantined-questions',
        action='store_true',
        help=('Export an explicitly not-ready local preview when the validated Flutter pack '
              'contains compiler-quarantined rows.'),
    )
    return value


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    source = Path(args.sqlite).resolve()
    compiler_manifest_path = Path(args.compiler_manifest).resolve()
    compiler_hash_path = Path(args.compiler_sha256).resolve()
    summary = Path(args.build_summary).resolve()
    quality_path = Path(args.quality_report).resolve()
    required = [source, compiler_manifest_path, compiler_hash_path, summary, quality_path]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise hono.HonoSnapshotImportError('Missing validated input: ' + ', '.join(missing))

    outputs = {
        'sqlite': Path(args.sqlite_out).resolve(),
        'sqlite_hash': Path(args.sqlite_out).resolve().with_suffix('.db.sha256'),
        'd1_sql': Path(args.d1_sql_out).resolve(),
        'd1_sql_hash': Path(args.d1_sql_out).resolve().with_suffix('.sql.sha256'),
        'manifest': Path(args.manifest_out).resolve(),
        'build_summary': Path(args.build_summary_out).resolve(),
        'quality_report': Path(args.quality_report_out).resolve(),
    }
    existing = [str(path) for path in outputs.values() if path.exists()]
    if existing and not args.overwrite:
        raise hono.HonoSnapshotImportError('Outputs exist; pass --overwrite: ' + ', '.join(existing))

    compiler_manifest = hono._read_json(compiler_manifest_path)
    quality = hono._read_json(quality_path)
    source_hash = hono._sha256_file(source)
    if compiler_hash_path.read_text(encoding='utf-8').strip() != source_hash:
        raise hono.HonoSnapshotImportError('Compiler SQLite hash sidecar does not match the database.')
    explanation_profile = str(compiler_manifest.get('explanationProfile', ''))
    allow_missing = bool(compiler_manifest.get('allowMissingExamOccurrences'))
    validation_manifest = dict(compiler_manifest)
    compiler_version = validation_manifest.get('compilerVersion')
    if compiler_version == hono.EXPECTED_COMPILER_VERSION + '+packmerge':
        validation_manifest['compilerVersion'] = hono.EXPECTED_COMPILER_VERSION
    elif compiler_version != hono.EXPECTED_COMPILER_VERSION:
        raise hono.HonoSnapshotImportError(
            f'Unsupported validated-pack compiler version: {compiler_version!r}.'
        )
    hono._validate_compiler_contract(
        source,
        compiler_manifest=validation_manifest,
        quality_report=quality,
        source_database_sha256=source_hash,
        pack_id=args.pack_id,
        pack_label=args.pack_label,
        explanation_profile=explanation_profile,
        allow_missing_exam_occurrences=allow_missing,
    )
    hono._enforce_quarantine_policy(
        compiler_manifest,
        allow_quarantined_questions=args.allow_quarantined_questions,
        quality_report=quality,
    )

    timestamp = hono._deterministic_timestamp(args.imported_at)
    outputs['sqlite'].parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=outputs['sqlite'].parent, prefix='.platform-edge-') as temp:
        root = Path(temp)
        database = root / 'questions.db'
        sql = root / 'questions.d1.sql'
        shutil.copyfile(source, database)
        counts, schema_version = hono._extend_and_audit_database(
            database,
            pack_id=args.pack_id,
            pack_label=args.pack_label,
            compiler_manifest=compiler_manifest,
            source_database_sha256=source_hash,
            deterministic_timestamp=timestamp,
        )
        edge_hash = hono._sha256_file(database)
        sql_stats = hono._export_d1_sql(database, sql, pack_id=args.pack_id, database_sha256=edge_hash)
        if not args.no_roundtrip_check:
            hono._roundtrip_check(database, sql, root)
        sql_hash = hono._sha256_file(sql)
        manifest = hono._build_edge_manifest(
            outputs=outputs,
            compiler_manifest=compiler_manifest,
            pack_id=args.pack_id,
            pack_label=args.pack_label,
            counts=counts,
            content_schema_version=schema_version,
            source_database_sha256=source_hash,
            edge_database_sha256=edge_hash,
            d1_sql_sha256=sql_hash,
            staged_db=database,
            staged_sql=sql,
            sql_stats=sql_stats,
            deterministic_timestamp=timestamp,
        )
        staged = {
            'sqlite': database,
            'sqlite_hash': root / 'questions.db.sha256',
            'd1_sql': sql,
            'd1_sql_hash': root / 'questions.d1.sql.sha256',
            'manifest': root / 'questions.db.manifest.json',
            'build_summary': root / 'build_summary.md',
            'quality_report': root / 'data_quality_report.json',
        }
        staged['sqlite_hash'].write_text(edge_hash + '\n', encoding='utf-8')
        staged['d1_sql_hash'].write_text(sql_hash + '\n', encoding='utf-8')
        staged['manifest'].write_bytes(hono._json_bytes(manifest))
        shutil.copyfile(summary, staged['build_summary'])
        shutil.copyfile(quality_path, staged['quality_report'])
        hono._publish(staged, outputs)

    print(json.dumps({'packId': args.pack_id, 'counts': counts, 'sqliteSha256': edge_hash, 'd1SqlSha256': sql_hash}, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
