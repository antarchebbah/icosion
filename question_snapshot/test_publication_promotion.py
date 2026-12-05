from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from publication_promotion import PromotionError, promote, stage_candidate


class PublicationPromotionTests(unittest.TestCase):
    def _job_result(self, directory: Path, job_id: str = 'job-1') -> Path:
        candidate = directory / 'candidate'
        candidate.mkdir(parents=True)
        artifacts = {'edge/questions.db': 'a' * 64}
        validation = {'schemaVersion': 1, 'ready': True, 'artifacts': artifacts}
        (candidate / 'publication-validation.json').write_text(json.dumps(validation), encoding='utf-8')
        result = {
            'schemaVersion': 1,
            'jobId': job_id,
            'status': 'ready_for_promotion',
            'releaseRoot': str(candidate),
            'validation': validation,
            'releaseSha256': sha256(json.dumps(validation, sort_keys=True, separators=(',', ':')).encode('utf-8') + b'\n').hexdigest(),
        }
        result_path = directory / 'job-result.json'
        result_path.write_text(json.dumps(result), encoding='utf-8')
        return result_path

    def test_stage_promote_and_rollback_update_only_atomic_pointer(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            publication = root / 'publication'
            job = self._job_result(root)
            staged = stage_candidate(job_result_path=job, publication_root=publication, actor='runner', release_id='release-a')
            self.assertTrue((Path(staged['path']) / 'release-manifest.json').is_file())
            first = promote(publication_root=publication, release_id='release-a', actor='admin')
            self.assertEqual('release-a', first['active']['releaseId'])
            second_job = self._job_result(root / 'next', job_id='job-2')
            staged_two = stage_candidate(job_result_path=second_job, publication_root=publication, actor='runner', release_id='release-b')
            self.assertEqual('release-b', staged_two['releaseId'])
            second = promote(publication_root=publication, release_id='release-b', actor='admin', expected_current='release-a')
            self.assertEqual('release-a', second['active']['previousReleaseId'])
            rolled = promote(publication_root=publication, release_id='release-a', actor='admin', expected_current='release-b', action='rollback')
            self.assertEqual('release-a', rolled['active']['releaseId'])
            self.assertGreaterEqual(len(list((publication / 'audit').glob('*.json'))), 4)

    def test_compare_and_swap_refuses_stale_promotion(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            publication = root / 'publication'
            job = self._job_result(root)
            stage_candidate(job_result_path=job, publication_root=publication, actor='runner', release_id='release-a')
            promote(publication_root=publication, release_id='release-a', actor='admin')
            with self.assertRaises(PromotionError):
                promote(publication_root=publication, release_id='release-a', actor='admin', expected_current='other')


if __name__ == '__main__':
    unittest.main()