from copy import deepcopy
from io import StringIO

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import SimpleTestCase, TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from django_app.features.grammar.directives import parse_grammar_directives
from django_app.features.grammar.models import (
    GrammarBreakdown, GrammarBreakdownRevision, GrammarLessonBreakdown, GrammarTopicModel,
)


ADMIN = '/api/v1/grammar/admin/breakdowns/'
PUBLIC = '/api/v1/grammar/breakdowns/'
LESSONS = '/api/v1/grammar/topics/'
EXAMPLE = 'grammar_present_perfect_example'


def directive(key=EXAMPLE, attrs='mode="compact"'):
    return f':::grammar{{id="{key}" {attrs}}}\n:::'


class DirectiveTests(SimpleTestCase):
    def test_source_ranges_and_fences(self):
        block = directive()
        markdown = (
            f'📖\r\n\r\n````md\r\n```\r\n{block}\r\n````\r\n'
            f'~~~~\n{block}\n~~~~~\n<pre>\n{block}\n</pre>\n'
            f'<!--\n{block}\n-->\n    {block}\n\n  {block}\n\n{directive("example-2", "")}'
        )
        references, errors = parse_grammar_directives(markdown)
        self.assertEqual(errors, [])
        self.assertEqual([ref.id for ref in references], [EXAMPLE, 'example-2'])
        self.assertEqual(markdown[references[0].start:references[0].end], f'  {block}')
        self.assertEqual(markdown[references[1].start:references[1].end], directive('example-2', ''))

    def test_invalid_syntax_is_reported(self):
        markdown = '\n\n'.join([
            directive(attrs='mode="expanded"'), directive(attrs='width="wide"'),
            directive(attrs='id="duplicate"'), directive(attrs='"unterminated'),
            directive(key='../unsafe'), ':::grammar{id="valid"}\nBody\n:::',
        ])
        refs, issues = parse_grammar_directives(markdown)
        self.assertEqual(refs, [])
        self.assertEqual([issue['code'] for issue in issues], ['invalid_attributes'] * 5 + ['invalid_block'])

    def test_limits_and_non_directive_markdown(self):
        _, issues = parse_grammar_directives((directive() + '\n') * 51)
        self.assertEqual(issues[0]['code'], 'too_many')
        _, issues = parse_grammar_directives('a' * 200_000 + '\n' + directive())
        self.assertEqual(issues[0]['code'], 'too_long')
        self.assertEqual(parse_grammar_directives('a' * 200_001), ([], []))


@override_settings(GATEWAY_SECRET='grammar-test-secret')
class GrammarBreakdownTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command('seed_grammar_breakdown', stdout=StringIO())
        cls.sample = GrammarBreakdown.objects.get(pk=EXAMPLE).draft

    def setUp(self):
        self.admin = APIClient()
        self.admin.credentials(HTTP_X_USER_ID='grammar-admin', HTTP_X_USER_ROLES='admin',
                               HTTP_X_GATEWAY_SECRET='grammar-test-secret')
        self.student = APIClient()
        self.student.credentials(HTTP_X_USER_ID='grammar-student', HTTP_X_USER_ROLE='student',
                                 HTTP_X_GATEWAY_SECRET='grammar-test-secret')
        self.public = APIClient()

    def create_lesson(self, key, markdown):
        return self.admin.post(LESSONS, {'id': key, 'title': key, 'markdown_content': markdown}, format='json')

    def test_create_list_filter_duplicate_and_delete(self):
        draft = self.admin.post(ADMIN, {**self.sample, 'id': 'library-item'}, format='json')
        self.assertEqual(draft.status_code, 201, draft.data)
        self.assertEqual(draft.data['status'], 'draft')
        self.assertEqual(draft.data['version'], 1)
        self.assertEqual(self.public.get(PUBLIC + 'library-item/').status_code, 404)
        response = self.admin.get(ADMIN, {'topic': 'present perfect', 'tense': 'present_perfect',
                                          'cefr_level': 'B1', 'status': 'draft', 'search': 'finished'})
        self.assertEqual([item['id'] for item in response.data['results']], ['library-item'])
        self.assertNotIn('content', response.data['results'][0])
        self.assertEqual(self.admin.get(ADMIN + 'library-item/').data['content'], self.sample)
        self.assertEqual(self.admin.post(ADMIN, {'id': 'library-item', 'title': 'Duplicate'}, format='json').status_code, 400)
        copied = self.admin.post(ADMIN + 'library-item/duplicate/', {}, format='json')
        self.assertEqual(copied.status_code, 201)
        self.assertNotEqual(copied.data['id'], 'library-item')
        self.assertEqual(copied.data['content']['tokens'], self.sample['tokens'])
        self.assertIsNone(copied.data['published_version'])
        self.assertEqual(self.admin.delete(f'{ADMIN}{copied.data["id"]}/').status_code, 204)
        self.assertEqual(self.admin.delete(PUBLIC + EXAMPLE + '/').status_code, 405)

    def test_auth_and_public_shapes(self):
        endpoint = ADMIN + EXAMPLE + '/'
        self.assertEqual(self.public.get(ADMIN).status_code, 401)
        self.assertEqual(self.student.get(ADMIN).status_code, 403)
        self.assertEqual(self.student.get(endpoint).status_code, 403)
        self.assertEqual(self.student.post(ADMIN, {'title': 'No'}, format='json').status_code, 403)
        self.assertEqual(self.student.patch(endpoint, {'title': 'No'}, format='json').status_code, 403)
        self.assertEqual(self.student.post(endpoint + 'publish/', {}, format='json').status_code, 403)
        self.assertEqual(self.student.post(endpoint + 'archive/', {}, format='json').status_code, 403)
        self.assertEqual(self.student.post(LESSONS + 'preview-grammar/', {'markdown_content': directive()}, format='json').status_code, 403)
        forged = self.public.post(endpoint + 'archive/', HTTP_X_USER_ID='forged', HTTP_X_USER_ROLES='admin')
        self.assertEqual(forged.status_code, 401)
        self.assertEqual(self.student.get(PUBLIC + EXAMPLE + '/').data, self.public.get(PUBLIC + EXAMPLE + '/').data)
        self.assertEqual(set(self.public.get(PUBLIC + EXAMPLE + '/').data), {'id', 'version', 'content', 'published_at'})

    def test_optional_learning_content_is_returned_in_pinned_snapshots(self):
        self.assertEqual(self.create_lesson('learning-content', directive()).status_code, 201)
        batch = self.student.get(f'{LESSONS}learning-content/grammar-breakdowns/').data
        snapshot = batch['breakdowns'][EXAMPLE]['content']
        self.assertEqual(snapshot['transformations'], self.sample['transformations'])
        self.assertEqual(snapshot['quiz'], self.sample['quiz'])

        old_content = {key: value for key, value in self.sample.items()
                       if key not in ('transformations', 'quiz')}
        response = self.admin.post(ADMIN, {'id': 'older-content', **old_content}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        published = self.admin.post(f'{ADMIN}older-content/publish/', {}, format='json')
        self.assertEqual(published.status_code, 200, published.data)
        snapshot = self.student.get(f'{PUBLIC}older-content/').data['content']
        self.assertFalse(snapshot.get('transformations'))
        self.assertIsNone(snapshot.get('quiz'))

    def test_draft_validation(self):
        invalid_cases = [
            ('id', '../bad'), ('title', 'x' * 201), ('language', 'en_US'), ('tense', 'present perfect'),
            ('cefr_level', 'C3'), ('timeline', {'events': [{'position': -101, 'label': 'Invalid'}]}),
            ('timeline', {'events': [{'position': 0, 'label': 'first'}, {'position': 0, 'label': 'duplicate'}]}),
            ('constituents', [{'id': 'phrase', 'token_ids': ['token_2', 'token_4']}]),
            ('constituents', [{'id': 'phrase', 'token_ids': ['unknown']}]),
            ('transformations', [{'label': 'Question', 'sentence': ''}]),
            ('quiz', {**self.sample['quiz'], 'correct_index': len(self.sample['quiz']['options'])}),
        ]
        for field, value in invalid_cases:
            with self.subTest(field=field, value=value):
                response = self.admin.post(ADMIN, {**self.sample, field: value}, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn(field, response.data)

        for field, value in [('position', 10), ('start', 1), ('id', 'token_2'), ('text', 'wrong'), ('end', 50),
                             ('part_of_speech', 'bad tag'), ('morphology', {'Voice!': 'active'})]:
            with self.subTest(token_field=field):
                content = deepcopy(self.sample)
                content['tokens'][0][field] = value
                response = self.admin.post(ADMIN, content, format='json')
                self.assertEqual(response.status_code, 400, response.data)
                self.assertIn('tokens', response.data)

        response = self.admin.post(ADMIN, {**self.sample, 'tokens': self.sample['tokens'][:-1]}, format='json')
        self.assertEqual(response.status_code, 400)
        partial = self.admin.patch(ADMIN + EXAMPLE + '/', {'tokens': [{'id': 'invalid'}]}, format='json')
        self.assertEqual(partial.status_code, 400)
        self.assertIn('text', partial.data['tokens'][0])

    def test_publication_requires_explanations_and_is_idempotent(self):
        payload = deepcopy(self.sample)
        payload['tokens'][0]['short_explanation'] = ''
        payload['detailed_explanation'] = ''
        response = self.admin.post(ADMIN, payload, format='json')
        self.assertEqual(response.status_code, 201)
        key = response.data['id']
        endpoint = f'{ADMIN}{key}/'
        failed = self.admin.post(endpoint + 'publish/', {}, format='json')
        self.assertEqual(failed.status_code, 400)
        self.assertIn('tokens', failed.data)
        self.assertIn('detailed_explanation', failed.data)
        self.assertFalse(GrammarBreakdownRevision.objects.filter(breakdown_id=key).exists())
        patch = self.admin.patch(endpoint, {'tokens': self.sample['tokens'],
                                           'detailed_explanation': self.sample['detailed_explanation'],
                                           'expected_version': 1}, format='json')
        self.assertEqual(patch.data['version'], 2)
        self.assertEqual(self.admin.post(endpoint + 'publish/', {'expected_version': 1}, format='json').status_code, 409)
        for _ in range(2):
            published = self.admin.post(endpoint + 'publish/', {'expected_version': 2}, format='json')
            self.assertEqual(published.data['published_version'], 2)
        self.assertEqual(GrammarBreakdownRevision.objects.filter(breakdown_id=key).count(), 1)
        self.assertEqual(self.admin.patch(endpoint, {'title': 'stale', 'expected_version': 1}, format='json').status_code, 409)
        self.assertEqual(self.admin.delete(endpoint).status_code, 409)

    def test_pin_reuse_multiple_blocks_and_refresh(self):
        endpoint = f'{ADMIN}{EXAMPLE}/'
        second = self.admin.post(endpoint + 'duplicate/', {}, format='json').data['id']
        self.admin.post(f'{ADMIN}{second}/publish/')
        markdown = f'# 📖 Lesson\n\n{directive()}\n\n{directive(second)}\n\n{directive()}'
        self.assertEqual(self.create_lesson('first-lesson', markdown).status_code, 201)
        self.assertEqual(self.create_lesson('second-lesson', directive()).status_code, 201)
        self.assertEqual(GrammarLessonBreakdown.objects.count(), 3)

        def get_batch(lesson_id):
            return self.student.get(f'{LESSONS}{lesson_id}/grammar-breakdowns/').data

        original = get_batch('first-lesson')
        self.assertEqual(list(original['breakdowns']), [EXAMPLE, second])
        self.assertEqual([ref['id'] for ref in original['references']], [EXAMPLE, second, EXAMPLE])
        self.assertEqual(original['issues'], [])
        with self.assertNumQueries(3):
            self.public.get(f'{LESSONS}first-lesson/grammar-breakdowns/')

        patch = self.admin.patch(endpoint, {'short_explanation': 'Draft-only wording.'}, format='json')
        self.assertEqual(patch.data['published_version'], 1)
        self.assertEqual(get_batch('first-lesson'), original)
        self.assertEqual(self.student.get(f'{PUBLIC}{EXAMPLE}/').data['content'], self.sample)

        self.admin.post(endpoint + 'publish/')
        self.assertEqual(get_batch('first-lesson'), original)
        self.assertEqual(self.student.get(f'{PUBLIC}{EXAMPLE}/').data['version'], 2)
        self.assertEqual(self.create_lesson('third-lesson', directive()).status_code, 201)
        self.assertEqual(get_batch('third-lesson')['breakdowns'][EXAMPLE]['version'], 2)
        pinned = self.admin.get(endpoint + 'lessons/').data['results']
        self.assertEqual([(item['id'], item['version']) for item in pinned],
                         [('first-lesson', 1), ('second-lesson', 1), ('third-lesson', 2)])
        preview = self.admin.post(LESSONS + 'preview-grammar/', {
            'markdown_content': markdown, 'lesson_id': 'first-lesson', 'refresh': True,
        }, format='json')
        self.assertEqual(preview.data['breakdowns'][EXAMPLE]['version'], 2)
        self.assertEqual(get_batch('first-lesson'), original)
        lesson = self.admin.patch(LESSONS + 'first-lesson/', {'refresh_grammar_breakdowns': True}, format='json')
        self.assertEqual(lesson.status_code, 200, lesson.data)
        self.assertEqual(get_batch('first-lesson')['breakdowns'][EXAMPLE]['version'], 2)
        self.assertEqual(get_batch('second-lesson')['breakdowns'][EXAMPLE]['version'], 1)

    def test_archived_missing_and_atomic_lesson_writes(self):
        endpoint = f'{ADMIN}{EXAMPLE}/'
        self.assertEqual(self.create_lesson('pinned', directive()).status_code, 201)
        self.assertEqual(self.admin.post(endpoint + 'archive/').status_code, 409)
        for block in (directive('missing'), directive(attrs='width="wide"')):
            invalid = self.admin.patch(LESSONS + 'pinned/', {'markdown_content': block, 'title': 'Changed'}, format='json')
            self.assertEqual(invalid.status_code, 400)
        lesson = GrammarTopicModel.objects.get(pk='pinned')
        self.assertEqual(lesson.markdown_content, directive())
        self.assertEqual(lesson.title, 'pinned')
        self.assertEqual(lesson.grammar_references.count(), 1)
        self.assertEqual(self.admin.patch(LESSONS + 'pinned/', {'markdown_content': 'Plain Markdown'}, format='json').status_code, 200)
        self.assertFalse(lesson.grammar_references.exists())
        self.assertEqual(self.admin.post(endpoint + 'archive/').status_code, 200)
        self.assertEqual(self.student.get(f'{PUBLIC}{EXAMPLE}/').status_code, 404)
        failed = self.create_lesson('unavailable', directive())
        self.assertEqual(failed.status_code, 400)
        self.assertIn('archived', failed.data['markdown_content'][0])
        self.assertFalse(GrammarTopicModel.objects.filter(pk='unavailable').exists())

        draft = self.admin.post(ADMIN, {'id': 'draft-example', 'title': 'Draft'}, format='json')
        self.assertEqual(draft.status_code, 201)
        failed = self.create_lesson('draft-reference', directive('draft-example'))
        self.assertIn('unpublished', failed.data['markdown_content'][0])
        legacy = GrammarTopicModel.objects.create(
            pk='old-ref', title='Imported Markdown',
            markdown_content='\n\n'.join([directive(), directive('missing'), directive('draft-example')]),
        )
        response = self.student.get(f'{LESSONS}{legacy.pk}/grammar-breakdowns/')
        self.assertEqual([issue['code'] for issue in response.data['issues']], ['unavailable'] * 3)
        self.assertEqual(response.data['breakdowns'], {})
        self.assertEqual([ref['version'] for ref in response.data['references']], [None] * 3)
        self.assertEqual(self.admin.post(endpoint + 'publish/').status_code, 200)
        self.assertEqual(self.student.get(f'{PUBLIC}{EXAMPLE}/').data['version'], 1)

    def test_lesson_detail_remains_compatible_and_seed_is_idempotent(self):
        markdown = '# Legacy\n\n    Indented code\n'
        response = self.create_lesson('legacy-format', markdown)
        self.assertEqual(response.status_code, 201)
        response = self.public.get(f'{LESSONS}legacy-format/?view=lesson')
        self.assertEqual(set(response.data), {'id', 'type', 'title', 'description', 'category',
                                              'cefr_level', 'markdown_content', 'exercises'})
        self.assertEqual(response.data['markdown_content'], markdown)
        self.assertEqual(self.public.get(f'{LESSONS}legacy-format/grammar-breakdowns/').data,
                         {'references': [], 'breakdowns': {}, 'issues': []})
        call_command('seed_grammar_breakdown', stdout=StringIO())
        self.assertEqual(GrammarBreakdownRevision.objects.filter(breakdown_id=EXAMPLE).count(), 1)


class GrammarBreakdownMigrationTests(TransactionTestCase):
    previous = [('django_app', '0025_feedback_submission')]
    current = [('django_app', '0026_grammar_breakdowns')]

    def test_up_and_down_preserve_legacy_lessons(self):
        executor = MigrationExecutor(connection)
        self.addCleanup(lambda: MigrationExecutor(connection).migrate(self.current))
        executor.migrate(self.previous)
        lessons = executor.loader.project_state(self.previous).apps.get_model('django_app', 'GrammarTopicModel')
        markdown = '# Existing lesson\n\n```md\n' + directive() + '\n```\n'
        lessons.objects.create(pk='pre-migration-article', title='Existing', markdown_content=markdown)
        MigrationExecutor(connection).migrate(self.current)
        self.assertEqual(GrammarTopicModel.objects.get(pk='pre-migration-article').markdown_content, markdown)
        self.assertFalse(GrammarLessonBreakdown.objects.exists())
        MigrationExecutor(connection).migrate(self.previous)
        self.assertEqual(lessons.objects.get(pk='pre-migration-article').markdown_content, markdown)
