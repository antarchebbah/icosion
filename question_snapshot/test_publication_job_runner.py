from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from publication_job_runner import execute_job


class PublicationJobRunnerTests(unittest.TestCase):
    def _candidate(self, root: Path) -> None:
        packs = root / 'assets' / 'database' / 'packs'
        reports = packs / 'reports'
        edge = root / 'edge'
        reports.mkdir(parents=True)
        edge.mkdir(parents=True)
        (packs / 'catalog.json').write_text(json.dumps({'packs': [{'id': 'full'}]}), encoding='utf-8')
        (packs / 'full_questions.db').write_bytes(b'sqlite candidate')
        (packs / 'full_questions.db.sha256').write_text('a' * 64 + '  full_questions.db\n', encoding='utf-8')
        (packs / 'full_questions.db.manifest.json').write_text('{}\n', encoding='utf-8')
        (reports / 'full_build_summary.md').write_text('summary\n', encoding='utf-8')
        (reports / 'full_data_quality_report.json').write_text('{}\n', encoding='utf-8')
        (root / 'parity-report.json').write_text('{}\n', encoding='utf-8')
        for name in ('questions.db', 'questions.db.sha256', 'questions.d1.sql', 'questions.d1.sql.sha256', 'edge_manifest.json', 'build_summary.md', 'data_quality_report.json'):
            (edge / name).write_text('artifact\n', encoding='utf-8')

    def test_existing_candidate_is_materialized_and_validated_without_build(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'candidate'
            self._candidate(root)
            result = execute_job(job_id='job-1', repo_root=Path(directory), output_root=root, skip_build=True)
            self.assertEqual('ready_for_promotion', result['status'])
            self.assertTrue((root / 'edge' / 'web-packs' / 'full' / 'manifest.json').is_file())
            self.assertTrue((root / 'publication-validation.json').is_file())
            self.assertEqual(['full'], result['validation']['packIds'])

    def test_missing_required_artifact_is_reported_without_promotion_state(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'candidate'
            self._candidate(root)
            (root / 'edge' / 'questions.d1.sql').unlink()
            result = execute_job(job_id='job-2', repo_root=Path(directory), output_root=root, skip_build=True)
            self.assertEqual('failed', result['status'])
            self.assertIn('questions.d1.sql', result['failure'])


if __name__ == '__main__':
    unittest.main()