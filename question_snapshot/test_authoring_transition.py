from __future__ import annotations

import copy
import unittest

from authoring_transition import (
    TransitionContractError,
    build_admin_import_package,
    compare_admin_import_packages,
)


def _snapshot() -> dict[str, object]:
    return {
        'schema_version': 1,
        'bank': {'slug': 'transition_pack'},
        'categories': [{'source_id': 'category-1'}],
        'subcategories': [{'source_id': 'subcategory-1', 'category_source_id': 'category-1'}],
        'questions': [
            {
                'source_id': 'question-1',
                'text': 'Question text',
                'extra_data': {'unknown_editor_field': {'preserve': True}},
                'options': [{'label': 'A', 'extra_data': {'unknown_option_field': 7}}],
            }
        ],
        'source_quizzes': [{'local_key': 'quiz-local-1'}],
        'relationships': [
            {
                'source_quiz_local_key': 'quiz-local-1',
                'source_quiz_id': 'quiz-source-1',
                'question_source_id': 'question-1',
                'ordinal': 0,
            }
        ],
        'quarantines': [],
    }


class AuthoringTransitionTests(unittest.TestCase):
    def test_build_preserves_unknown_question_content_and_relationships(self) -> None:
        package = build_admin_import_package(_snapshot())
        self.assertEqual('transition_pack', package['source']['source_key'])
        self.assertEqual('external_json', package['source']['source_kind'])
        self.assertEqual(1, package['counts']['questions'])
        self.assertEqual('draft', package['question_revisions'][0]['state'])
        self.assertEqual(
            {'unknown_editor_field': {'preserve': True}},
            package['question_revisions'][0]['content']['extra_data'],
        )
        self.assertEqual('question-1', package['relationships'][0]['question_key'])

    def test_quarantined_question_is_retained_as_unpublished_review_revision(self) -> None:
        snapshot = _snapshot()
        snapshot['quarantines'] = [
            {'question_source_id': 'question-1', 'reason': 'empty question text'},
        ]
        package = build_admin_import_package(snapshot)
        revision = package['question_revisions'][0]
        self.assertEqual(1, package['counts']['quarantines'])
        self.assertEqual(1, package['counts']['quarantined_questions'])
        self.assertEqual('quarantined', revision['state'])
        self.assertEqual('empty question text', revision['review_reason'])

    def test_rejects_quarantine_for_unknown_question(self) -> None:
        snapshot = _snapshot()
        snapshot['quarantines'] = [
            {'question_source_id': 'missing-question', 'reason': 'invalid source'},
        ]
        with self.assertRaisesRegex(TransitionContractError, 'unknown question'):
            build_admin_import_package(snapshot)

    def test_comparison_reports_changed_identity_and_relationships(self) -> None:
        expected = build_admin_import_package(_snapshot())
        actual = copy.deepcopy(expected)
        actual['question_revisions'][0]['source_revision_sha256'] = 'changed'
        actual['relationships'] = []
        actual['counts']['relationships'] = 0
        report = compare_admin_import_packages(expected, actual)
        self.assertFalse(report['equivalent'])
        self.assertEqual(['question-1'], report['changed_question_keys'])
        self.assertEqual(1, len(report['missing_relationships']))
        self.assertEqual({'expected': 1, 'actual': 0}, report['count_differences']['relationships'])

    def test_rejects_conflicting_duplicate_question_content(self) -> None:
        snapshot = _snapshot()
        duplicate = copy.deepcopy(snapshot['questions'][0])
        duplicate['text'] = 'Changed text'
        snapshot['questions'].append(duplicate)
        with self.assertRaisesRegex(TransitionContractError, 'conflicting source revisions'):
            build_admin_import_package(snapshot)


if __name__ == '__main__':
    unittest.main()