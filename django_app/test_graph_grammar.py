import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.analytics.models import LearningActivity
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import (
    GrammarBreakdown,
    GrammarBreakdownRevision,
    GrammarLessonBreakdown,
    GrammarLessonCategoryModel,
    GrammarMistakeHistory,
    GrammarTopicModel,
    UserGrammarTopicProgress,
)
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()

ADMIN = '/api/v1/grammar/admin/breakdowns/'
PUBLIC = '/api/v1/grammar/breakdowns/'
LESSONS = '/api/v1/grammar/topics/'

SEQUENCE_TABLES = [
    'django_app_grammarmistakehistory',
    'django_app_usergrammartopicprogress',
    'django_app_grammarbreakdownrevision',
    'django_app_grammarlessonbreakdown',
    'django_app_studentprofile',
]


def directive(key, attrs='mode="compact"'):
    return f':::grammar{{id="{key}" {attrs}}}\n:::'


def breakdown_payload(suffix, title=None):
    sentence = 'I have finished my work.'
    spans = [
        ('subject', 'pronoun', 0, 1, 'I is the first-person singular subject.'),
        ('auxiliary', 'auxiliary_verb', 2, 6, 'Have combines with the past participle.'),
        ('main_verb', 'verb', 7, 15, 'Finished is the past participle of finish.'),
        ('possessive_determiner', 'determiner', 16, 18, 'My identifies whose work it is.'),
        ('head_noun', 'noun', 19, 23, 'Work is the head of the direct-object noun phrase.'),
        ('', 'punctuation', 23, 24, ''),
    ]
    tokens = [
        {
            'id': f'token_{index + 1}',
            'text': sentence[start:end],
            'position': index,
            'start': start,
            'end': end,
            'role': role,
            'part_of_speech': part_of_speech,
            'short_explanation': explanation,
        }
        for index, (role, part_of_speech, start, end, explanation) in enumerate(spans)
    ]
    return {
        'title': title or f'neo4j grammar {suffix} breakdown',
        'language': 'en',
        'cefr_level': 'B1',
        'sentence': sentence,
        'topic': 'Present Perfect',
        'tense': 'present_perfect',
        'aspect': 'perfect',
        'voice': 'active',
        'sentence_type': 'declarative',
        'short_explanation': 'The work is complete now. The speaker leaves the time unspecified.',
        'detailed_explanation': 'Have and the past participle finished connect a completed action to the present.',
        'sentence_structure': 'Subject + have/has + past participle + direct object',
        'tokens': tokens,
        'constituents': [{
            'id': 'phrase_object',
            'token_ids': ['token_4', 'token_5'],
            'role': 'direct_object',
            'short_explanation': 'My work is the noun phrase that serves as the direct object of finished.',
        }],
        'timeline': {'events': [
            {'position': -45, 'label': 'Work completed'},
            {'position': 0, 'label': 'Result now', 'description': 'The work is ready.'},
        ]},
        'transformations': [
            {'label': 'Affirmative', 'sentence': sentence},
            {'label': 'Question', 'sentence': 'Have I finished my work?'},
        ],
        'quiz': {
            'question': 'Which sentence correctly uses the present perfect?',
            'options': ['I have finish my work.', sentence, 'I has finished my work.'],
            'correct_index': 1,
            'explanation': 'Use have with I, followed by the past participle finished.',
        },
    }


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-grammar-test-secret')
class GraphGrammarTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-grammar-{self.suffix}@example.invalid'
        self.secret = 'graph-grammar-test-secret'
        self.topic_prefix = f'neo4j-gt-{self.suffix}'
        self.breakdown_prefix = f'neo4j-gb-{self.suffix}'
        self.category_prefix = f'neo4j-grammar-{self.suffix}'
        self.auto_topic_prefix = f'g_neo4j_grammar_{self.suffix}_auto'
        self.title_prefix = f'neo4j grammar {self.suffix}'
        self.student_headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': self.secret,
        }
        self.admin_headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLES': 'admin',
            'HTTP_X_GATEWAY_SECRET': self.secret,
        }
        self.keys = []
        self.addCleanup(self._cleanup)
        self.user = GraphRepository(User).create(
            id=self.user_id,
            email=self.email,
            username=f'graph_grammar_{self.suffix}',
            password='test-only',
        )
        self.keys.append(row_key('django_app_user', [str(self.user_id)]))

    # -- helpers ---------------------------------------------------------

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        breakdown_match = (
            'WHERE b.title STARTS WITH $title_prefix '
            'OR b.id STARTS WITH $breakdown_prefix '
            'OR b._key IN $keys'
        )
        params = {
            'title_prefix': self.title_prefix,
            'breakdown_prefix': self.breakdown_prefix,
            'keys': self.keys,
        }
        client.query(
            'MATCH (r:Row:T_django_app_grammarbreakdownrevision)'
            '-[:FK {column: "breakdown_id"}]->'
            f'(b:Row:T_django_app_grammarbreakdown) {breakdown_match} '
            'DETACH DELETE r',
            params,
        )
        client.query(
            'MATCH (l:Row:T_django_app_grammarlessonbreakdown)'
            '-[:FK {column: "breakdown_id"}]->'
            f'(b:Row:T_django_app_grammarbreakdown) {breakdown_match} '
            'DETACH DELETE l',
            params,
        )
        client.query(
            f'MATCH (b:Row:T_django_app_grammarbreakdown) {breakdown_match} '
            'DETACH DELETE b',
            params,
        )
        client.query(
            'MATCH (n:Row) WHERE n._key IN $keys '
            'OR n.id STARTS WITH $topic_prefix '
            'OR n.id STARTS WITH $breakdown_prefix '
            'OR n.id STARTS WITH $category_prefix '
            'OR n.id STARTS WITH $auto_topic_prefix '
            'OR n.name STARTS WITH $title_prefix '
            'OR n.title STARTS WITH $title_prefix '
            'OR n.breakdown_id STARTS WITH $breakdown_prefix '
            'OR n.lesson_id STARTS WITH $topic_prefix '
            'OR n.user_id = $user_id '
            'DETACH DELETE n',
            {
                **params,
                'topic_prefix': self.topic_prefix,
                'category_prefix': self.category_prefix,
                'auto_topic_prefix': self.auto_topic_prefix,
                'user_id': str(self.user_id),
            },
        )
        client.query(
            'MATCH (s:Sequence) WHERE s.table IN $tables DELETE s',
            {'tables': SEQUENCE_TABLES},
        )

    def _get(self, path, params=None, headers=None):
        return self.client.get(path, data=params or {}, **(headers or {}))

    def _send(self, method, path, data=None, headers=None):
        kwargs = dict(headers or {})
        if data is None:
            return getattr(self.client, method)(path, **kwargs)
        return getattr(self.client, method)(path, data, format='json', **kwargs)

    def _create_category(self):
        response = self._send('post', '/api/v1/grammar/categories/', {
            'name': f'{self.title_prefix} category',
            'description': 'Graph grammar category',
            'icon_name': 'book',
            'order_index': 7,
        }, headers=self.admin_headers)
        self.assertEqual(response.status_code, 201, response.data)
        self.keys.append(row_key('django_app_grammarlessoncategorymodel', [response.data['id']]))
        return response.data['id']

    def _create_topic(self, category_id, *, key_suffix='a', title_suffix='topic',
                      markdown_content='Plain Markdown', **overrides):
        topic_id = f'{self.topic_prefix}-{key_suffix}'
        payload = {
            'id': topic_id,
            'type': category_id,
            'title': f'{self.title_prefix} {title_suffix}',
            'description': 'Graph grammar topic',
            'category': f'Graph Category {self.suffix}',
            'cefr_level': 'B1',
            'order_index': 5,
            'markdown_content': markdown_content,
            'rules_data': [{'id': 'rule_1', 'title': 'Graph rule'}],
            'exercises_data': [],
        }
        payload.update(overrides)
        response = self._send('post', LESSONS, payload, headers=self.admin_headers)
        self.assertEqual(response.status_code, 201, response.data)
        self.keys.append(row_key('django_app_grammartopicmodel', [topic_id]))
        return response.data['id']

    # -- tests -----------------------------------------------------------

    def test_categories_and_topics_use_graph(self):
        category_id = self._create_category()
        self.assertEqual(category_id, f'{self.category_prefix}-category')
        self.assertFalse(GrammarLessonCategoryModel.objects.filter(id=category_id).exists())

        category_patch = self._send('patch', f'/api/v1/grammar/categories/{category_id}/', {
            'description': 'Updated graph category',
            'order_index': 9,
        }, headers=self.admin_headers)
        self.assertEqual(category_patch.status_code, 200, category_patch.data)
        self.assertEqual(category_patch.data['description'], 'Updated graph category')
        self.assertEqual(category_patch.data['order_index'], 9)

        duplicate = self._send('post', '/api/v1/grammar/categories/', {
            'name': f'{self.title_prefix} category',
        }, headers=self.admin_headers)
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        self.assertEqual(
            self._send('post', '/api/v1/grammar/categories/', {
                'name': f'{self.title_prefix} denied',
            }, headers=self.student_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.post('/api/v1/grammar/categories/', {'name': 'no-auth'}, format='json').status_code,
            401,
        )

        categories = self._get('/api/v1/grammar/categories/', {'paginate': 'false'})
        self.assertEqual(categories.status_code, 200, categories.data)
        self.assertIn(category_id, [item['id'] for item in categories.data])

        topic_id = self._create_topic(category_id, key_suffix='a', title_suffix='topic A')
        self.assertFalse(GrammarTopicModel.objects.filter(id=topic_id).exists())

        filtered = self._get('/api/v1/grammar/topics/', {
            'paginate': 'false',
            'cefr_level': 'B1',
            'category': f'Graph Category {self.suffix}',
            'type': category_id,
            'search': f'{self.title_prefix} topic A',
        }, headers=self.student_headers)
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertEqual([item['id'] for item in filtered.data], [topic_id])
        self.assertEqual(filtered.data[0]['markdown_content'], 'Plain Markdown')

        summary = self._get('/api/v1/grammar/topics/', {
            'paginate': 'false',
            'summary': 'true',
            'search': f'{self.title_prefix} topic A',
        }, headers=self.student_headers)
        self.assertEqual(summary.status_code, 200, summary.data)
        self.assertEqual(len(summary.data), 1)
        summary_item = summary.data[0]
        self.assertEqual(summary_item['id'], topic_id)
        self.assertNotIn('markdown_content', summary_item)
        self.assertIsNone(summary_item['mastery_percentage'])
        self.assertIsNone(summary_item['status'])
        self.assertEqual(summary_item['chatgpt_progress'], {
            'progress_percent': 0,
            'status': 'learning',
            'distinct_correct_uses': 0,
            'correct_uses_required': 10,
        })

        lesson = self._get(f'{LESSONS}{topic_id}/', {'view': 'lesson'}, headers=self.student_headers)
        self.assertEqual(lesson.status_code, 200, lesson.data)
        self.assertEqual(lesson.data['markdown_content'], 'Plain Markdown')
        self.assertEqual(lesson.data['exercises'], [])

        articles = self._get(f'{LESSONS}articles/', {
            'cefr_level': 'B1',
            'category': f'Graph Category {self.suffix}',
            'search': f'{self.title_prefix} topic A',
        }, headers=self.student_headers)
        self.assertEqual(articles.status_code, 200, articles.data)
        self.assertEqual(articles.data['count'], 1)
        self.assertEqual(articles.data['articles'][0]['id'], topic_id)

        auto = self._send('post', LESSONS, {
            'title': f'{self.title_prefix} auto',
            'type': category_id,
            'cefr_level': 'A2',
        }, headers=self.admin_headers)
        self.assertEqual(auto.status_code, 201, auto.data)
        self.assertTrue(auto.data['id'].startswith(self.auto_topic_prefix), auto.data['id'])
        self.keys.append(row_key('django_app_grammartopicmodel', [auto.data['id']]))

        patched = self._send('patch', f'{LESSONS}{topic_id}/', {
            'title': f'{self.title_prefix} topic A updated',
        }, headers=self.admin_headers)
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['title'], f'{self.title_prefix} topic A updated')

        conflict = self._send('delete', f'/api/v1/grammar/categories/{category_id}/', headers=self.admin_headers)
        self.assertEqual(conflict.status_code, 409, conflict.data)
        self.assertEqual(
            self._send('delete', f'{LESSONS}{topic_id}/', headers=self.admin_headers).status_code, 204
        )
        self.assertEqual(
            self._send('delete', f'{LESSONS}{auto.data["id"]}/', headers=self.admin_headers).status_code, 204
        )
        self.assertFalse(GraphRepository(GrammarTopicModel).exists(id=topic_id))
        self.assertFalse(GraphRepository(GrammarTopicModel).exists(id=auto.data['id']))
        self.assertEqual(
            self._send('delete', f'/api/v1/grammar/categories/{category_id}/', headers=self.admin_headers).status_code,
            204,
        )
        self.assertFalse(GraphRepository(GrammarLessonCategoryModel).exists(id=category_id))
        self.assertFalse(GrammarTopicModel.objects.filter(pk__in=[topic_id, auto.data['id']]).exists())
        self.assertFalse(GrammarLessonCategoryModel.objects.filter(id=category_id).exists())

    def test_breakdown_admin_publication_and_lesson_binding_use_graph(self):
        category_id = self._create_category()
        breakdown_id = f'{self.breakdown_prefix}-main'
        payload = breakdown_payload(self.suffix)

        created = self._send('post', ADMIN, {**payload, 'id': breakdown_id}, headers=self.admin_headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['status'], 'draft')
        self.assertEqual(created.data['version'], 1)
        self.assertFalse(GrammarBreakdown.objects.filter(pk=breakdown_id).exists())
        self.assertFalse(GrammarBreakdownRevision.objects.filter(breakdown_id=breakdown_id).exists())

        duplicate = self._send('post', ADMIN, {**payload, 'id': breakdown_id}, headers=self.admin_headers)
        self.assertEqual(duplicate.status_code, 400, duplicate.data)

        self.assertEqual(self._get(f'{PUBLIC}{breakdown_id}/').status_code, 404)

        listed = self._get(ADMIN, {
            'search': self.suffix,
            'topic': 'Present Perfect',
            'tense': 'present_perfect',
            'cefr_level': 'B1',
            'status': 'draft',
        }, headers=self.admin_headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual([item['id'] for item in listed.data['results']], [breakdown_id])
        self.assertNotIn('content', listed.data['results'][0])

        sentence_search = self._get(ADMIN, {'search': 'finished my work'}, headers=self.admin_headers)
        self.assertEqual(sentence_search.status_code, 200, sentence_search.data)
        self.assertIn(breakdown_id, [item['id'] for item in sentence_search.data['results']])

        updated_title = f'{self.title_prefix} breakdown updated'
        patched = self._send('patch', f'{ADMIN}{breakdown_id}/', {
            'title': updated_title, 'expected_version': 1,
        }, headers=self.admin_headers)
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['version'], 2)
        self.assertEqual(patched.data['content']['title'], updated_title)
        self.assertEqual(
            self._send('patch', f'{ADMIN}{breakdown_id}/', {
                'title': 'stale', 'expected_version': 1,
            }, headers=self.admin_headers).status_code,
            409,
        )
        self.assertEqual(
            self._send('post', f'{ADMIN}{breakdown_id}/publish/', {
                'expected_version': 1,
            }, headers=self.admin_headers).status_code,
            409,
        )

        for _ in range(2):
            published = self._send('post', f'{ADMIN}{breakdown_id}/publish/', {
                'expected_version': 2,
            }, headers=self.admin_headers)
            self.assertEqual(published.status_code, 200, published.data)
            self.assertEqual(published.data['status'], 'published')
            self.assertEqual(published.data['published_version'], 2)
        self.assertEqual(GraphRepository(GrammarBreakdownRevision).count(breakdown_id=breakdown_id), 1)
        self.assertFalse(GrammarBreakdownRevision.objects.filter(breakdown_id=breakdown_id).exists())

        public = self._get(f'{PUBLIC}{breakdown_id}/')
        self.assertEqual(public.status_code, 200, public.data)
        self.assertEqual(set(public.data), {'id', 'version', 'published_at', 'content'})
        self.assertEqual(public.data['id'], breakdown_id)
        self.assertEqual(public.data['version'], 2)
        self.assertEqual(public.data['content']['title'], updated_title)
        self.assertEqual(public.data['content']['transformations'], payload['transformations'])
        self.assertEqual(public.data['content']['quiz'], payload['quiz'])

        available = self._get(ADMIN, {'search': self.suffix, 'available': 'true'}, headers=self.admin_headers)
        self.assertEqual(available.status_code, 200, available.data)
        self.assertIn(breakdown_id, [item['id'] for item in available.data['results']])

        copied = self._send('post', f'{ADMIN}{breakdown_id}/duplicate/', {}, headers=self.admin_headers)
        self.assertEqual(copied.status_code, 201, copied.data)
        self.assertNotEqual(copied.data['id'], breakdown_id)
        self.assertIsNone(copied.data['published_version'])
        self.assertTrue(copied.data['content']['title'].endswith(' (copy)'))
        self.keys.append(row_key('django_app_grammarbreakdown', [copied.data['id']]))
        self.assertEqual(
            self._send('delete', f'{ADMIN}{copied.data["id"]}/', headers=self.admin_headers).status_code,
            204,
        )

        markdown = f'# Lesson\n\n{directive(breakdown_id)}\n\n{directive(breakdown_id)}\n'
        topic_id = self._create_topic(
            category_id, key_suffix='lesson', title_suffix='lesson', markdown_content=markdown,
        )
        missing_preview = self._send('post', f'{LESSONS}preview-grammar/', {
            'markdown_content': markdown,
            'lesson_id': f'{self.topic_prefix}-missing',
        }, headers=self.admin_headers)
        self.assertEqual(missing_preview.status_code, 404)

        links = GraphRepository(GrammarLessonBreakdown).filter(lesson_id=topic_id)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].breakdown_id, breakdown_id)
        self.assertEqual(links[0].revision_id, GraphRepository(GrammarBreakdownRevision).get(
            breakdown_id=breakdown_id, version=2
        ).pk)
        self.assertFalse(GrammarLessonBreakdown.objects.filter(lesson_id=topic_id).exists())

        batch = self._get(f'{LESSONS}{topic_id}/grammar-breakdowns/', headers=self.student_headers)
        self.assertEqual(batch.status_code, 200, batch.data)
        self.assertEqual([ref['id'] for ref in batch.data['references']], [breakdown_id, breakdown_id])
        self.assertEqual(batch.data['breakdowns'][breakdown_id]['version'], 2)
        self.assertEqual(batch.data['issues'], [])

        draft_patch = self._send('patch', f'{ADMIN}{breakdown_id}/', {
            'short_explanation': 'Draft-only wording.',
        }, headers=self.admin_headers)
        self.assertEqual(draft_patch.status_code, 200, draft_patch.data)
        self.assertEqual(draft_patch.data['version'], 3)
        self.assertEqual(draft_patch.data['published_version'], 2)
        self.assertEqual(
            self._get(f'{LESSONS}{topic_id}/grammar-breakdowns/', headers=self.student_headers)
            .data['breakdowns'][breakdown_id]['version'],
            2,
        )
        self.assertEqual(
            self._get(f'{PUBLIC}{breakdown_id}/').data['version'], 2,
        )

        republished = self._send('post', f'{ADMIN}{breakdown_id}/publish/', {
            'expected_version': 3,
        }, headers=self.admin_headers)
        self.assertEqual(republished.status_code, 200, republished.data)
        self.assertEqual(republished.data['published_version'], 3)
        self.assertEqual(
            self._get(f'{LESSONS}{topic_id}/grammar-breakdowns/', headers=self.student_headers)
            .data['breakdowns'][breakdown_id]['version'],
            2,
        )
        self.assertEqual(self._get(f'{PUBLIC}{breakdown_id}/').data['version'], 3)

        preview = self._send('post', f'{LESSONS}preview-grammar/', {
            'markdown_content': markdown,
            'lesson_id': topic_id,
            'refresh': True,
        }, headers=self.admin_headers)
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data['breakdowns'][breakdown_id]['version'], 3)
        self.assertEqual(
            self._get(f'{LESSONS}{topic_id}/grammar-breakdowns/', headers=self.student_headers)
            .data['breakdowns'][breakdown_id]['version'],
            2,
        )

        lessons = self._get(f'{ADMIN}{breakdown_id}/lessons/', headers=self.admin_headers)
        self.assertEqual(lessons.status_code, 200, lessons.data)
        self.assertEqual(
            [(item['id'], item['version']) for item in lessons.data['results']],
            [(topic_id, 2)],
        )

        refreshed = self._send('patch', f'{LESSONS}{topic_id}/', {
            'refresh_grammar_breakdowns': True,
        }, headers=self.admin_headers)
        self.assertEqual(refreshed.status_code, 200, refreshed.data)
        self.assertEqual(
            self._get(f'{LESSONS}{topic_id}/grammar-breakdowns/', headers=self.student_headers)
            .data['breakdowns'][breakdown_id]['version'],
            3,
        )
        self.assertEqual(
            GraphRepository(GrammarLessonBreakdown).get(lesson_id=topic_id).revision_id,
            GraphRepository(GrammarBreakdownRevision).get(breakdown_id=breakdown_id, version=3).pk,
        )

        self.assertEqual(
            self._send('post', f'{ADMIN}{breakdown_id}/archive/', headers=self.admin_headers).status_code,
            409,
        )

        before = GraphRepository(GrammarTopicModel).get_by_pk(topic_id)
        invalid = self._send('patch', f'{LESSONS}{topic_id}/', {
            'markdown_content': directive(f'missing-{self.suffix}'),
            'title': f'{self.title_prefix} changed',
        }, headers=self.admin_headers)
        self.assertEqual(invalid.status_code, 400, invalid.data)
        after = GraphRepository(GrammarTopicModel).get_by_pk(topic_id)
        self.assertEqual(after.title, before.title)
        self.assertEqual(after.markdown_content, before.markdown_content)
        self.assertEqual(GraphRepository(GrammarLessonBreakdown).count(lesson_id=topic_id), 1)

        unbound = self._send('patch', f'{LESSONS}{topic_id}/', {
            'markdown_content': 'Plain Markdown',
        }, headers=self.admin_headers)
        self.assertEqual(unbound.status_code, 200, unbound.data)
        self.assertEqual(GraphRepository(GrammarLessonBreakdown).count(lesson_id=topic_id), 0)

        archived = self._send('post', f'{ADMIN}{breakdown_id}/archive/', headers=self.admin_headers)
        self.assertEqual(archived.status_code, 200, archived.data)
        self.assertEqual(archived.data['status'], 'archived')
        self.assertEqual(self._get(f'{PUBLIC}{breakdown_id}/').status_code, 404)
        self.assertEqual(
            self._send('delete', f'{ADMIN}{breakdown_id}/', headers=self.admin_headers).status_code,
            409,
        )

    def test_evaluation_exercise_mistakes_progress_and_recommendations_use_graph(self):
        category_id = self._create_category()
        exercises = [
            {
                'id': 'ex_1', 'prompt': 'Choose the article',
                'sentence_with_blank': 'She is _____ honest worker.',
                'options': ['a', 'an', 'the'], 'correct_answer': 'an',
                'explanation': 'Silent H uses an.',
            },
            {
                'id': 'ex_2', 'prompt': 'Choose the article',
                'sentence_with_blank': 'He studies at _____ university.',
                'options': ['a', 'an'], 'correct_answer': 'a',
                'explanation': 'University begins with a consonant sound.',
            },
        ]
        topic_id = self._create_topic(
            category_id, key_suffix='practice', title_suffix='practice',
            exercises_data=exercises,
        )

        first_key = str(uuid.uuid4())
        first_payload = {
            'topic_id': topic_id,
            'answers': {'ex_1': 'an', 'ex_2': 'an'},
            'time_spent_seconds': 15,
        }
        first = self._send('post', '/api/v1/grammar/exercise/submit/', first_payload, headers={
            **self.student_headers, 'HTTP_IDEMPOTENCY_KEY': first_key,
        })
        self.assertEqual(first.status_code, 200, first.data)
        self.assertEqual(first.data['score_percentage'], 50.0)
        self.assertEqual(first.data['correct_count'], 1)
        self.assertEqual(first.data['total_questions'], 2)
        self.assertEqual(first.data['new_mastery_percentage'], 30.0)
        self.assertEqual(first.data['new_topic_status'], 'current')
        self.assertEqual(first.data['mistakes_logged'], 1)

        progress = GraphRepository(UserGrammarTopicProgress).first(user=self.user, topic=topic_id)
        self.assertIsNotNone(progress)
        self.assertEqual(progress.mastery_percentage, 30.0)
        self.assertEqual(progress.status, 'current')
        mistakes = GraphRepository(GrammarMistakeHistory).filter(user=self.user)
        self.assertEqual(len(mistakes), 1)
        self.assertEqual(mistakes[0].occurrence_count, 1)
        self.assertEqual(mistakes[0].original_text, 'He studies at "an" university.')
        activities = GraphRepository(LearningActivity).filter(
            user=self.user, client_event_id=uuid.UUID(first_key)
        )
        self.assertEqual(len(activities), 1)
        self.assertFalse(UserGrammarTopicProgress.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(GrammarMistakeHistory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(LearningActivity.objects.filter(user_id=self.user_id).exists())

        recommendations = self._get(
            '/api/v1/grammar/topics/recommendations/', headers=self.student_headers,
        )
        self.assertEqual(recommendations.status_code, 200, recommendations.data)
        self.assertEqual(
            [item['id'] for item in recommendations.data['weak_topics']], [topic_id],
        )
        self.assertEqual(
            recommendations.data['weak_topics'][0]['mastery_percentage'], 30.0,
        )
        self.assertEqual(recommendations.data['primary_focus_topic'], f'{self.title_prefix} practice')
        self.assertEqual(recommendations.data['total_mistakes_tracked'], 1)

        retry = self._send('post', '/api/v1/grammar/exercise/submit/', first_payload, headers={
            **self.student_headers, 'HTTP_IDEMPOTENCY_KEY': first_key,
        })
        self.assertEqual(retry.status_code, 200, retry.data)
        self.assertEqual(retry.data['message'], 'Exercise submission was already recorded.')
        self.assertEqual(retry.data['new_mastery_percentage'], 30.0)
        self.assertEqual(retry.data['new_topic_status'], 'current')
        self.assertEqual(GraphRepository(GrammarMistakeHistory).count(user=self.user), 1)
        self.assertEqual(GraphRepository(LearningActivity).count(user=self.user), 1)

        second_key = str(uuid.uuid4())
        second = self._send('post', '/api/v1/grammar/exercise/submit/', {
            'topic_id': topic_id,
            'answers': {'ex_1': 'an', 'ex_2': 'a'},
            'time_spent_seconds': 20,
        }, headers={**self.student_headers, 'HTTP_IDEMPOTENCY_KEY': second_key})
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(second.data['score_percentage'], 100.0)
        self.assertEqual(second.data['correct_count'], 2)
        self.assertEqual(second.data['new_mastery_percentage'], 72.0)
        self.assertEqual(second.data['new_topic_status'], 'current')
        self.assertEqual(second.data['mistakes_logged'], 0)
        progress = GraphRepository(UserGrammarTopicProgress).first(user=self.user, topic=topic_id)
        self.assertEqual(progress.mastery_percentage, 72.0)
        self.assertEqual(GraphRepository(LearningActivity).count(user=self.user), 2)

        evaluated = self._send('post', '/api/v1/grammar/evaluate/', {
            'user_sentence': "She don't like playing tennis.",
        }, headers=self.student_headers)
        self.assertEqual(evaluated.status_code, 200, evaluated.data)
        self.assertFalse(evaluated.data['is_correct'])
        self.assertEqual(evaluated.data['error_type'], 'Subject-Verb Agreement')
        self.assertEqual(evaluated.data['data']['corrected_sentence'], "She doesn't like playing tennis.")
        self.assertIn('> [!IMPORTANT]', evaluated.data['explanation'])
        self.assertIn('[badge:success:Required]', evaluated.data['explanation'])

        evaluated_again = self._send('post', '/api/v1/grammar/evaluate/', {
            'user_sentence': "She don't like playing tennis.",
        }, headers=self.student_headers)
        self.assertEqual(evaluated_again.status_code, 200, evaluated_again.data)
        eval_mistake = GraphRepository(GrammarMistakeHistory).get(
            user=self.user, category='Subject-Verb Agreement',
            original_text="She don't like playing tennis.",
        )
        self.assertEqual(eval_mistake.occurrence_count, 2)
        self.assertEqual(GraphRepository(GrammarMistakeHistory).count(user=self.user), 2)
        self.assertFalse(GrammarMistakeHistory.objects.filter(user_id=self.user_id).exists())

        clean = self._send('post', '/api/v1/grammar/evaluate/', {
            'user_sentence': 'The government allocated substantial funds to renewable energy.',
        }, headers=self.student_headers)
        self.assertEqual(clean.status_code, 200, clean.data)
        self.assertTrue(clean.data['is_correct'])
        self.assertEqual(clean.data['score'], 100)
        self.assertEqual(GraphRepository(GrammarMistakeHistory).count(user=self.user), 2)

        listed = self._get('/api/v1/grammar/mistakes/', headers=self.student_headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        results = listed.data['results']
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0]['category'], 'Subject-Verb Agreement')
        self.assertEqual(results[0]['occurrence_count'], 2)
        self.assertEqual(str(results[0]['user']), str(self.user_id))
        mistake_id = results[0]['id']

        resolved = self._send('patch', f'/api/v1/grammar/mistakes/{mistake_id}/', {
            'is_resolved': True,
        }, headers=self.student_headers)
        self.assertEqual(resolved.status_code, 200, resolved.data)
        self.assertTrue(resolved.data['is_resolved'])
        self.assertTrue(GraphRepository(GrammarMistakeHistory).get_by_pk(mistake_id).is_resolved)

        log_payload = {
            'topic_category': f'Graph Log {self.suffix}',
            'original_sentence': f"She don't like graph logging {self.suffix}.",
            'corrected_sentence': f"She doesn't like graph logging {self.suffix}.",
            'explanation': 'Third-person singular uses does not.',
        }
        logged = self._send('post', '/api/v1/grammar/mistakes/log/', log_payload, headers=self.student_headers)
        self.assertEqual(logged.status_code, 200, logged.data)
        self.assertEqual(logged.data['mistake']['occurrence_count'], 1)
        logged_again = self._send('post', '/api/v1/grammar/mistakes/log/', log_payload, headers=self.student_headers)
        self.assertEqual(logged_again.status_code, 200, logged_again.data)
        self.assertEqual(logged_again.data['mistake']['occurrence_count'], 2)
        self.assertEqual(logged_again.data['mistake']['id'], logged.data['mistake']['id'])
        self.assertEqual(GraphRepository(GrammarMistakeHistory).count(user=self.user), 3)
        self.assertFalse(GrammarMistakeHistory.objects.filter(user_id=self.user_id).exists())

        self.assertEqual(
            self._send('delete', f'/api/v1/grammar/mistakes/{mistake_id}/', headers=self.student_headers).status_code,
            204,
        )
        self.assertFalse(GraphRepository(GrammarMistakeHistory).exists(id=mistake_id))

        created = self._send('post', '/api/v1/grammar/mistakes/', {
            'category': f'Graph CRUD {self.suffix}',
            'source_module': 'grammar',
            'original_text': f'He go to school {self.suffix}.',
            'corrected_text': f'He goes to school {self.suffix}.',
            'explanation': 'Third-person singular adds -es.',
        }, headers=self.student_headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(str(created.data['user']), str(self.user_id))
        self.assertEqual(created.data['category'], f'Graph CRUD {self.suffix}')
        self.assertEqual(created.data['occurrence_count'], 1)
        stored = GraphRepository(GrammarMistakeHistory).get_by_pk(created.data['id'])
        self.assertEqual(stored.user_id, self.user_id)

    def test_summary_progress_annotations_and_chatgpt_progress_use_graph(self):
        category_id = self._create_category()
        topic_id = self._create_topic(category_id, key_suffix='summary', title_suffix='summary')

        GraphRepository(UserGrammarTopicProgress).create(
            user=self.user, topic_id=topic_id, status='completed', mastery_percentage=85.0,
        )
        GraphRepository(ChatGPTPracticeSession).create(
            user=self.user,
            content=[],
            prompt='Graph grammar progress prompt.',
            report={
                'schema_version': 1,
                'session_id': f'neo4j-summary-{self.suffix}',
                'items': [{
                    'kind': 'grammar',
                    'content_id': topic_id,
                    'label': f'{self.title_prefix} summary',
                    'status': 'learning',
                    'usages': [
                        {
                            'original_text': 'I have finished my work.',
                            'is_correct': True,
                            'corrected_text': '',
                            'explanation': '',
                        },
                        {
                            'original_text': 'i have finished my work!',
                            'is_correct': True,
                            'corrected_text': '',
                            'explanation': '',
                        },
                        {
                            'original_text': 'I has finished my work.',
                            'is_correct': False,
                            'corrected_text': 'I have finished my work.',
                            'explanation': 'Use have with I.',
                        },
                    ],
                }],
            },
            imported_at=timezone.now(),
        )
        self.assertFalse(ChatGPTPracticeSession.objects.filter(user_id=self.user_id).exists())

        response = self._get('/api/v1/grammar/topics/', {
            'paginate': 'false',
            'summary': 'true',
            'search': f'{self.title_prefix} summary',
        }, headers=self.student_headers)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(len(response.data), 1)
        item = response.data[0]
        self.assertEqual(item['id'], topic_id)
        self.assertEqual(item['mastery_percentage'], 85.0)
        self.assertEqual(item['status'], 'completed')
        self.assertEqual(item['chatgpt_progress'], {
            'progress_percent': 10,
            'status': 'learning',
            'distinct_correct_uses': 1,
            'correct_uses_required': 10,
        })
        self.assertNotIn('markdown_content', item)
