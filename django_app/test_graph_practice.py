import datetime
import os
import time
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.analytics.models import LearningEvent
from django_app.features.assessment.models import MockExamResultModel, PlacementDiagnosticResult
from django_app.features.grammar.models import GrammarMistakeHistory
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt, PracticeContent
from django_app.shared.graph import (
    get_graph_client,
    graph_backend_enabled,
    graph_time,
    row_key,
)
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()

PREFIX = 'neo4j-practice-'
EMAIL_PREFIX = 'neo4j_practice_'
GATEWAY_SECRET = 'graph-practice-test-secret'


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET=GATEWAY_SECRET)
class GraphPracticeApiTestCase(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.addCleanup(self._cleanup_graph)
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'{EMAIL_PREFIX}{self.suffix}@example.invalid'
        self._ensure_graph_user(self.user_id, self.email)
        self.headers = self._headers(self.user_id, self.email, 'student')
        admin_id = uuid.uuid4()
        admin_email = f'{EMAIL_PREFIX}admin_{self.suffix}@example.invalid'
        self._ensure_graph_user(admin_id, admin_email)
        self.admin_headers = self._headers(admin_id, admin_email, 'admin')

    def _new_explicit_id(self, model):
        repository = GraphRepository(model)
        # Negative IDs never affect max(id)-based Sequence allocation for other
        # rows created concurrently by auto-increment models.
        candidate = -1 - (uuid.uuid4().int % 800_000_000)
        while repository.exists(id=candidate):
            candidate -= 1
        return candidate

    def _ensure_graph_user(self, user_id, email):
        """Create the graph identity with explicit IDs so tests never touch Sequence nodes."""
        user_repository = GraphRepository(User)
        user = user_repository.first(id=user_id)
        if user is None:
            user = user_repository.create(
                id=user_id,
                username=email,
                email=email,
                password='',
                first_name='',
                last_name='',
            )
        profile_repository = GraphRepository(StudentProfile)
        if not profile_repository.exists(user=user):
            profile_repository.create(
                id=self._new_explicit_id(StudentProfile),
                user=user,
            )
        return user

    def _headers(self, user_id, email, role):
        return {
            'HTTP_X_USER_ID': str(user_id),
            'HTTP_X_USER_EMAIL': email,
            'HTTP_X_USER_ROLE': role,
            'HTTP_X_GATEWAY_SECRET': GATEWAY_SECRET,
        }

    def _other_headers(self, role='student'):
        user_id = uuid.uuid4()
        email = f'{EMAIL_PREFIX}other_{uuid.uuid4().hex[:8]}_{self.suffix}@example.invalid'
        self._ensure_graph_user(user_id, email)
        return self._headers(user_id, email, role)

    def _set_attempt_created_at(self, attempt_id, value):
        get_graph_client().query(
            'MATCH (a:Row:T_django_app_practiceattempt {_key: $key}) '
            'SET a.created_at = $created_at',
            {
                'key': row_key('django_app_practiceattempt', [str(attempt_id)]),
                'created_at': graph_time(value),
            },
        )

    def _log_attempt(self, payload, headers=None, event_id=None):
        request_headers = dict(headers or self.headers)
        if event_id:
            request_headers['HTTP_IDEMPOTENCY_KEY'] = str(event_id)
        return self.client.post(
            '/api/v1/practice/log/',
            payload,
            format='json',
            **request_headers,
        )

    def _cleanup_graph(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        client.query(
            "MATCH (c:Row:T_django_app_practicecontent) WHERE c.id STARTS WITH $prefix "
            "DETACH DELETE c",
            {'prefix': PREFIX},
        )
        rows = client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u.email STARTS WITH $prefix "
            "RETURN u.id AS id",
            {'prefix': EMAIL_PREFIX},
        )
        user_ids = [str(row['id']) for row in rows]
        if user_ids:
            for label in (
                'practiceattempt',
                'learningevent',
                'studentprofile',
                'mockexamresultmodel',
                'placementdiagnosticresult',
                'grammarmistakehistory',
            ):
                client.query(
                    f'MATCH (n:Row:T_django_app_{label}) '
                    'WHERE n.user_id IN $user_ids DETACH DELETE n',
                    {'user_ids': user_ids},
                )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u.email STARTS WITH $prefix "
            "DETACH DELETE u",
            {'prefix': EMAIL_PREFIX},
        )


class GraphPracticeContentTests(GraphPracticeApiTestCase):
    route = '/api/v1/practice/content'

    def _create_content(self, item_id, **fields):
        response = self.client.post(
            self.route,
            {'id': item_id, **fields},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data

    def test_content_crud_filters_and_permissions_use_graph(self):
        token = f'Neo4jPractice{self.suffix}'
        difficulty = f'{PREFIX}band-{self.suffix}'
        alpha_id = f'{PREFIX}speaking-a-{self.suffix}'
        beta_id = f'{PREFIX}speaking-b-{self.suffix}'
        draft_id = f'{PREFIX}reading-{self.suffix}'

        alpha = self._create_content(
            alpha_id,
            title=f'{token} Alpha',
            module='speaking',
            difficulty=difficulty,
            is_published=True,
            question_prompt='Describe a graph-backed learning workflow.',
            sample_answer='Rows and relationship edges.',
        )
        self.assertEqual(alpha['id'], alpha_id)
        self.assertEqual(alpha['module'], 'speaking')
        self.assertEqual(alpha['sample_answer'], 'Rows and relationship edges.')
        self._create_content(
            beta_id,
            title=f'{token} Beta',
            module='speaking',
            difficulty=difficulty,
            is_published=True,
        )
        self._create_content(
            draft_id,
            title=f'{token} Draft',
            module='reading',
            difficulty='hard',
            is_published=False,
        )
        self.assertEqual(PracticeContent.objects.filter(id__startswith=PREFIX).count(), 0)

        listed = self.client.get(self.route, {'search': token})
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual([item['id'] for item in listed.data['items']], [alpha_id, beta_id])
        self.assertEqual(listed.data['count'], 2)

        filtered = self.client.get(
            self.route,
            {'module': 'SPEAKING', 'difficulty': difficulty.upper(), 'search': token},
        )
        self.assertEqual([item['id'] for item in filtered.data['items']], [alpha_id, beta_id])
        reading = self.client.get(self.route, {'module': 'reading', 'search': token})
        self.assertEqual(reading.data['count'], 0)

        self.assertEqual(self.client.get(f'{self.route}/{draft_id}').status_code, 404)
        published = self.client.get(f'{self.route}/{alpha_id}')
        self.assertEqual(published.status_code, 200, published.data)
        self.assertEqual(published.data['question_prompt'], 'Describe a graph-backed learning workflow.')

        self.assertEqual(
            self.client.get(f'{self.route}?include_drafts=true').status_code, 401
        )
        learner_drafts = self.client.get(
            f'{self.route}?include_drafts=true', **self.headers
        )
        self.assertEqual(learner_drafts.status_code, 403)
        self.assertEqual(
            self.client.patch(f'{self.route}/{draft_id}', {'is_published': True},
                              format='json', **self.headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(f'{self.route}/{draft_id}?include_drafts=true',
                            **self.admin_headers).status_code,
            200,
        )

        all_items = self.client.get(
            self.route, {'include_drafts': 'true', 'search': token}, **self.admin_headers
        )
        self.assertEqual(all_items.status_code, 200, all_items.data)
        self.assertEqual(
            [item['id'] for item in all_items.data['items']],
            [draft_id, alpha_id, beta_id],
        )

        invalid = self.client.post(
            self.route,
            {'id': f'{PREFIX}invalid-{self.suffix}', 'module': 'speaking'},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(
            PracticeContent.objects.filter(id__startswith=PREFIX).count(), 0
        )

        updated = self.client.patch(
            f'{self.route}/{draft_id}',
            {'title': f'{token} Published', 'is_published': True, 'new_key': 'kept'},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['title'], f'{token} Published')
        self.assertEqual(updated.data['new_key'], 'kept')
        public_draft = self.client.get(f'{self.route}/{draft_id}')
        self.assertEqual(public_draft.status_code, 200, public_draft.data)
        self.assertEqual(public_draft.data['new_key'], 'kept')

        unpublished = self.client.patch(
            f'{self.route}/{alpha_id}',
            {'is_published': False},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(unpublished.status_code, 200, unpublished.data)
        self.assertEqual(self.client.get(f'{self.route}/{alpha_id}').status_code, 404)

        deleted = self.client.delete(f'{self.route}/{alpha_id}', **self.admin_headers)
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertEqual(deleted.data, {'status': 'deleted', 'id': alpha_id})
        self.assertFalse(GraphRepository(PracticeContent).exists(id=alpha_id))
        self.assertEqual(
            self.client.delete(f'{self.route}/{alpha_id}', **self.admin_headers).status_code,
            404,
        )
        self.assertEqual(PracticeContent.objects.filter(id__startswith=PREFIX).count(), 0)


class GraphPracticeAttemptTests(GraphPracticeApiTestCase):
    list_url = '/api/v1/practice/'

    def test_log_attempt_idempotency_events_and_profile_use_graph(self):
        event_id = uuid.uuid4()
        payload = {
            'module_type': 'reading',
            'score': 8,
            'max_score': 10,
            'time_spent_seconds': 120,
            'correct_answers': 8,
            'total_questions': 10,
            'weakness_tags': ['Conditionals'],
            'metadata': {'content_id': f'{PREFIX}content-1'},
        }
        created = self._log_attempt(payload, event_id=event_id)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(str(created.data['user']), str(self.user_id))
        self.assertEqual(created.data['module_type'], 'reading')
        self.assertEqual(created.data['practice_type'], 'reading')
        self.assertEqual(created.data['skill'], 'reading')
        self.assertEqual(created.data['accuracy_rate'], 80.0)
        self.assertEqual(created.data['band_score'], 8.0)
        self.assertEqual(created.data['client_event_id'], str(event_id))
        self.assertEqual(created.data['weakness_tags'], ['Conditionals'])
        self.assertEqual(created.data['metadata'], {'content_id': f'{PREFIX}content-1'})
        attempt_id = created.data['id']

        stored = GraphRepository(PracticeAttempt).get_by_pk(attempt_id)
        self.assertEqual(stored.user_id, self.user_id)
        self.assertEqual(stored.score, 8.0)
        self.assertEqual(stored.accuracy_rate, 80.0)
        self.assertEqual(stored.client_event_id, event_id)
        self.assertIsNotNone(stored.created_at)

        # The graph path must not write practice/profile/event rows to SQL.
        self.assertEqual(PracticeAttempt.objects.filter(user_id=self.user_id).count(), 0)
        self.assertEqual(LearningEvent.objects.filter(user_id=self.user_id).count(), 0)
        self.assertEqual(StudentProfile.objects.filter(user_id=self.user_id).count(), 0)

        events = GraphRepository(LearningEvent).filter(user_id=self.user_id)
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.event_type, 'practice_completed')
        self.assertEqual(event.module_type, 'reading')
        self.assertEqual(event.content_id, f'{PREFIX}content-1')
        self.assertEqual(event.payload['attempt_id'], attempt_id)
        self.assertEqual(event.payload['accuracy_rate'], 80.0)

        profile = GraphRepository(StudentProfile).first(user_id=self.user_id)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.last_active_date, timezone.now().date())

        replay = self._log_attempt(payload, event_id=event_id)
        self.assertEqual(replay.status_code, 201, replay.data)
        self.assertEqual(replay.data['id'], attempt_id)
        changed_replay = self._log_attempt(
            {**payload, 'score': 1, 'metadata': {'content_id': 'different'}},
            event_id=event_id,
        )
        self.assertEqual(changed_replay.data['id'], attempt_id)
        self.assertEqual(changed_replay.data['score'], 8.0)
        self.assertEqual(len(GraphRepository(PracticeAttempt).filter(user_id=self.user_id)), 1)
        self.assertEqual(len(GraphRepository(LearningEvent).filter(user_id=self.user_id)), 1)

        invalid_key = self._log_attempt(payload, event_id='not-a-uuid')
        self.assertEqual(invalid_key.status_code, 400)
        self.assertEqual(len(GraphRepository(PracticeAttempt).filter(user_id=self.user_id)), 1)

        time.sleep(0.01)
        aliased = self._log_attempt({'module_type': 'vocab', 'score': 9, 'max_score': 10})
        self.assertEqual(aliased.status_code, 201, aliased.data)
        self.assertEqual(aliased.data['module_type'], 'flashcard')
        self.assertEqual(aliased.data['practice_type'], 'flashcard')
        self.assertEqual(aliased.data['skill'], 'vocabulary')
        self.assertEqual(aliased.data['accuracy_rate'], 90.0)
        self.assertIsNone(aliased.data['band_score'])

        listed = self.client.get(self.list_url, **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data['count'], 2)
        self.assertEqual(
            [item['id'] for item in listed.data['results']],
            [aliased.data['id'], attempt_id],
        )
        self.assertTrue(all(str(item['user']) == str(self.user_id) for item in listed.data['results']))
        self.assertEqual(PracticeAttempt.objects.filter(user_id=self.user_id).count(), 0)

        detail_url = f'{self.list_url}{attempt_id}/'
        other_headers = self._other_headers()
        self.assertEqual(self.client.get(detail_url, **other_headers).status_code, 404)
        self.assertEqual(
            self.client.get(self.list_url, **other_headers).data['count'], 0
        )
        self.assertEqual(
            self.client.patch(detail_url, {'score': 5}, format='json', **other_headers).status_code,
            404,
        )

        collected = self.client.get(detail_url, **self.headers)
        self.assertEqual(collected.status_code, 200, collected.data)
        self.assertEqual(collected.data['id'], attempt_id)

        patched = self.client.patch(
            detail_url,
            {'score': 5, 'weakness_tags': ['Conditionals', 'Scanning']},
            format='json',
            **self.headers,
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['accuracy_rate'], 50.0)
        self.assertEqual(patched.data['weakness_tags'], ['Conditionals', 'Scanning'])
        updated = GraphRepository(PracticeAttempt).get_by_pk(attempt_id)
        self.assertEqual(updated.score, 5.0)
        self.assertEqual(updated.accuracy_rate, 50.0)
        self.assertEqual(updated.weakness_tags, ['Conditionals', 'Scanning'])

        direct = self.client.post(
            self.list_url,
            {
                'module_type': 'grammar',
                'practice_type': 'grammar',
                'skill': 'grammar',
                'score': 7,
                'max_score': 10,
                'time_spent_seconds': 30,
                'weakness_tags': ['Articles'],
                'metadata': {'source': 'direct'},
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(direct.status_code, 201, direct.data)
        self.assertEqual(direct.data['accuracy_rate'], 70.0)
        self.assertEqual(str(direct.data['user']), str(self.user_id))
        direct_id = direct.data['id']
        self.assertTrue(GraphRepository(PracticeAttempt).exists(pk=direct_id))
        self.assertEqual(PracticeAttempt.objects.filter(user_id=self.user_id).count(), 0)

        direct_url = f'{self.list_url}{direct_id}/'
        self.assertEqual(self.client.delete(direct_url, **other_headers).status_code, 404)
        self.assertEqual(self.client.delete(direct_url, **self.headers).status_code, 204)
        self.assertFalse(GraphRepository(PracticeAttempt).exists(pk=direct_id))
        self.assertEqual(self.client.get(direct_url, **self.headers).status_code, 404)


class GraphPracticeProgressTests(GraphPracticeApiTestCase):
    overview_url = '/api/v1/progress/overview/'
    trends_url = '/api/v1/progress/trends/'

    def _authenticate(self):
        response = self.client.get(self.overview_url, **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        return response, GraphRepository(User).get_by_pk(self.user_id)

    def test_overview_and_trends_use_graph_attempts(self):
        today_noon = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        first_id = self._log_attempt({
            'module_type': 'reading', 'score': 8, 'max_score': 10,
            'time_spent_seconds': 120, 'correct_answers': 8, 'total_questions': 10,
            'weakness_tags': ['Conditionals'],
        }).data['id']
        time.sleep(0.01)
        second_id = self._log_attempt({
            'module_type': 'reading', 'score': 6, 'max_score': 10,
            'time_spent_seconds': 60, 'correct_answers': 6, 'total_questions': 5,
            'weakness_tags': ['Conditionals', 'Scanning'],
        }).data['id']
        time.sleep(0.01)
        third_id = self._log_attempt({
            'module_type': 'writing', 'score': 7, 'max_score': 10,
            'time_spent_seconds': 180, 'correct_answers': 7, 'total_questions': 2,
            'weakness_tags': ['Coherence'],
        }).data['id']
        self._set_attempt_created_at(first_id, today_noon)
        self._set_attempt_created_at(second_id, today_noon + datetime.timedelta(seconds=1))
        self._set_attempt_created_at(third_id, today_noon + datetime.timedelta(seconds=2))

        overview = self.client.get(self.overview_url, **self.headers)
        self.assertEqual(overview.status_code, 200, overview.data)
        data = overview.data
        self.assertEqual(data['overall_estimated_band'], 7.0)
        self.assertEqual(data['target_overall_band'], 7.0)
        self.assertEqual(data['band_breakdown'], {
            'reading': 7.5,
            'listening': 6.5,
            'writing': 7.5,
            'speaking': 6.0,
            'grammar': 6.0,
            'vocabulary': 6.5,
        })
        curves = {curve['skill']: curve for curve in data['skill_growth_curves']}
        self.assertEqual(curves['reading']['baseline_band'], 8.0)
        self.assertEqual(curves['reading']['current_band'], 7.5)
        self.assertEqual(curves['reading']['status'], 'mastered')
        self.assertEqual(curves['writing']['baseline_band'], 7.5)
        self.assertEqual(curves['writing']['status'], 'mastered')
        self.assertEqual(curves['listening']['baseline_band'], 6.0)
        self.assertEqual(curves['listening']['status'], 'improving')
        self.assertEqual(curves['grammar']['baseline_band'], 5.5)
        self.assertEqual(curves['grammar']['status'], 'improving')
        self.assertEqual(curves['vocabulary']['status'], 'improving')

        module_defaults = {
            code: 70.0 for code, _label in PracticeAttempt.PRACTICE_TYPES
        }
        self.assertEqual(data['accuracy_rates']['overall'], 70.0)
        self.assertEqual(data['accuracy_rates']['skills'], {
            'reading': 70.0,
            'listening': 70.0,
            'writing': 70.0,
            'speaking': 70.0,
            'grammar': 70.0,
            'vocabulary': 70.0,
        })
        self.assertEqual(data['accuracy_rates']['modules'], module_defaults)
        self.assertEqual(
            [
                (item['topic'], item['error_count'], item['severity'], item['skill'])
                for item in data['weakness_matrix']
            ],
            [
                ('Conditionals', 2, 'Medium', 'grammar'),
                ('Scanning', 1, 'Low', 'reading'),
                ('Coherence', 1, 'Low', 'writing'),
            ],
        )
        self.assertEqual(data['study_stats'], {
            'total_practice_attempts': 3,
            'total_time_spent_seconds': 360,
            'total_time_spent_hours': 0.1,
            'total_questions_answered': 17,
            'daily_goal_minutes': 30,
            'today_time_spent_minutes': 6,
            'daily_goal_completion_pct': 20.0,
        })

        trends = self.client.get(self.trends_url, {'timeframe': '7d'}, **self.headers)
        self.assertEqual(trends.status_code, 200, trends.data)
        trend_data = trends.data
        self.assertEqual(trend_data['timeframe'], '7d')
        self.assertEqual(len(trend_data['daily_trends']), 7)
        latest = trend_data['daily_trends'][-1]
        self.assertEqual(latest['date'], timezone.now().date().strftime('%Y-%m-%d'))
        self.assertEqual(latest['attempts_count'], 3)
        self.assertEqual(latest['time_spent_seconds'], 360)
        self.assertEqual(latest['accuracy_rate'], 70.0)
        self.assertEqual(latest['overall_band'], 6.0)
        self.assertEqual(latest['reading_band'], 6.5)
        self.assertEqual(latest['listening_band'], 6.0)
        self.assertEqual(latest['writing_band'], 6.0)
        self.assertEqual(latest['speaking_band'], 5.5)
        self.assertEqual(trend_data['band_velocity_per_week'], 0.15)
        self.assertEqual(trend_data['estimated_days_to_target'], 46)
        self.assertEqual(PracticeAttempt.objects.filter(user_id=self.user_id).count(), 0)
        self.assertEqual(LearningEvent.objects.filter(user_id=self.user_id).count(), 0)

    def test_overview_uses_graph_mock_diagnostic_and_mistakes(self):
        empty_overview, graph_user = self._authenticate()
        self.assertEqual(empty_overview.data['accuracy_rates']['overall'], 72.5)
        self.assertEqual(empty_overview.data['study_stats']['total_practice_attempts'], 0)
        self.assertEqual(
            len(empty_overview.data['weakness_matrix']), 4
        )

        GraphRepository(MockExamResultModel).create(
            user=graph_user,
            exam_paper_id=f'{PREFIX}paper-{self.suffix}',
            exam_title='Graph Mock Exam',
            overall_band=7.0,
            reading_band=7.5,
            listening_band=7.0,
            writing_band=6.5,
            speaking_band=6.0,
        )
        GraphRepository(PlacementDiagnosticResult).create(
            user=graph_user,
            overall_band=6.5,
            grammar_band=6.5,
            vocabulary_band=7.0,
            reading_band=6.0,
            listening_band=6.0,
            cefr_equivalent='B2',
            skill_breakdown={'Reading': 5.5},
            weaknesses=['Graph Weakness'],
        )
        GraphRepository(GrammarMistakeHistory).create(
            id=self._new_explicit_id(GrammarMistakeHistory),
            user=graph_user,
            category='Articles',
            source_module='writing',
            original_text='a articles',
            corrected_text='an article',
            explanation='Graph-backed mistake.',
            occurrence_count=3,
            is_resolved=False,
        )
        GraphRepository(GrammarMistakeHistory).create(
            id=self._new_explicit_id(GrammarMistakeHistory),
            user=graph_user,
            category='Resolved Mistake',
            source_module='writing',
            original_text='resolved',
            corrected_text='resolved',
            explanation='Should be ignored.',
            occurrence_count=10,
            is_resolved=True,
        )

        overview = self.client.get(self.overview_url, **self.headers)
        self.assertEqual(overview.status_code, 200, overview.data)
        data = overview.data
        self.assertEqual(data['band_breakdown'], {
            'reading': 7.5,
            'listening': 7.0,
            'writing': 6.5,
            'speaking': 6.0,
            'grammar': 6.5,
            'vocabulary': 7.0,
        })
        self.assertEqual(data['overall_estimated_band'], 7.0)
        self.assertEqual(data['accuracy_rates']['overall'], 72.5)
        curves = {curve['skill']: curve for curve in data['skill_growth_curves']}
        self.assertEqual(curves['reading']['baseline_band'], 6.0)
        self.assertEqual(curves['reading']['status'], 'improving')
        self.assertEqual(curves['speaking']['baseline_band'], 5.5)
        self.assertEqual(curves['speaking']['status'], 'improving')
        self.assertEqual(curves['grammar']['baseline_band'], 6.5)
        self.assertEqual(curves['grammar']['status'], 'stable')
        self.assertEqual(curves['vocabulary']['status'], 'stable')
        self.assertEqual(
            [
                (item['topic'], item['error_count'], item['severity'], item['skill'])
                for item in data['weakness_matrix']
            ],
            [
                ('Articles', 3, 'Medium', 'speaking'),
                ('Graph Weakness', 2, 'Medium', 'speaking'),
            ],
        )
        self.assertEqual(data['study_stats']['total_practice_attempts'], 0)
        self.assertEqual(data['study_stats']['today_time_spent_minutes'], 0)

        trends = self.client.get(self.trends_url, {'timeframe': '7d'}, **self.headers)
        self.assertEqual(trends.status_code, 200, trends.data)
        self.assertEqual(len(trends.data['daily_trends']), 7)
        self.assertTrue(
            all(point['attempts_count'] == 0 for point in trends.data['daily_trends'])
        )
        self.assertEqual(trends.data['daily_trends'][-1]['accuracy_rate'], 71.5)
        self.assertEqual(trends.data['daily_trends'][-1]['overall_band'], 6.0)

    def test_overview_diagnostic_skill_breakdown_and_resolved_mistakes(self):
        _, graph_user = self._authenticate()
        GraphRepository(PlacementDiagnosticResult).create(
            user=graph_user,
            overall_band=6.5,
            grammar_band=7.0,
            vocabulary_band=6.0,
            reading_band=5.0,
            listening_band=5.0,
            cefr_equivalent='B2',
            skill_breakdown={
                'Reading': 7.0,
                'Listening': 6.5,
                'Writing': 6.0,
                'Speaking': 6.5,
            },
            weaknesses=['Vocabulary Gap'],
        )
        GraphRepository(GrammarMistakeHistory).create(
            id=self._new_explicit_id(GrammarMistakeHistory),
            user=graph_user,
            category='Resolved Mistake',
            source_module='writing',
            original_text='resolved',
            corrected_text='resolved',
            explanation='Should be ignored.',
            occurrence_count=10,
            is_resolved=True,
        )

        overview = self.client.get(self.overview_url, **self.headers)
        self.assertEqual(overview.status_code, 200, overview.data)
        data = overview.data
        self.assertEqual(data['band_breakdown'], {
            'reading': 7.0,
            'listening': 6.5,
            'writing': 6.0,
            'speaking': 6.5,
            'grammar': 7.0,
            'vocabulary': 6.0,
        })
        self.assertEqual(data['overall_estimated_band'], 6.5)
        curves = {curve['skill']: curve for curve in data['skill_growth_curves']}
        self.assertEqual(curves['reading']['baseline_band'], 5.0)
        self.assertEqual(curves['reading']['status'], 'improving')
        self.assertEqual(
            [
                (item['topic'], item['error_count'], item['severity'], item['skill'])
                for item in data['weakness_matrix']
            ],
            [('Vocabulary Gap', 2, 'Medium', 'vocabulary')],
        )

    def test_trends_window_filters_graph_attempt_dates(self):
        today = timezone.now().date()
        today_noon = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        today_id = self._log_attempt({
            'module_type': 'writing', 'score': 7, 'max_score': 10,
            'time_spent_seconds': 60, 'correct_answers': 7, 'total_questions': 2,
        }).data['id']
        old_id = self._log_attempt({
            'module_type': 'reading', 'score': 8, 'max_score': 10,
            'time_spent_seconds': 120, 'correct_answers': 8, 'total_questions': 10,
        }).data['id']
        self._set_attempt_created_at(today_id, today_noon)
        old_day = today - datetime.timedelta(days=10)
        old_midday = timezone.make_aware(
            datetime.datetime.combine(old_day, datetime.time(12, 0)),
            timezone.get_current_timezone(),
        )
        self._set_attempt_created_at(old_id, old_midday)

        week = self.client.get(self.trends_url, {'timeframe': '7d'}, **self.headers)
        self.assertEqual(week.status_code, 200, week.data)
        self.assertEqual(len(week.data['daily_trends']), 7)
        self.assertEqual(
            sum(point['attempts_count'] for point in week.data['daily_trends']), 1
        )
        self.assertEqual(week.data['daily_trends'][-1]['attempts_count'], 1)
        self.assertEqual(week.data['daily_trends'][-1]['time_spent_seconds'], 60)
        self.assertEqual(week.data['daily_trends'][-1]['accuracy_rate'], 70.0)

        month = self.client.get(self.trends_url, {'timeframe': '30d'}, **self.headers)
        self.assertEqual(month.status_code, 200, month.data)
        self.assertEqual(len(month.data['daily_trends']), 30)
        self.assertEqual(
            sum(point['attempts_count'] for point in month.data['daily_trends']), 2
        )
        by_date = {point['date']: point for point in month.data['daily_trends']}
        self.assertEqual(by_date[old_day.strftime('%Y-%m-%d')]['attempts_count'], 1)
        self.assertEqual(by_date[old_day.strftime('%Y-%m-%d')]['time_spent_seconds'], 120)
        self.assertEqual(by_date[today.strftime('%Y-%m-%d')]['attempts_count'], 1)
        self.assertEqual(by_date[today.strftime('%Y-%m-%d')]['time_spent_seconds'], 60)

        all_time = self.client.get(self.trends_url, {'timeframe': 'all'}, **self.headers)
        self.assertEqual(all_time.status_code, 200, all_time.data)
        self.assertEqual(all_time.data['timeframe'], 'all')
        self.assertEqual(len(all_time.data['daily_trends']), 180)
        self.assertEqual(
            sum(point['attempts_count'] for point in all_time.data['daily_trends']), 2
        )

        overview = self.client.get(self.overview_url, **self.headers)
        self.assertEqual(overview.status_code, 200, overview.data)
        stats = overview.data['study_stats']
        self.assertEqual(stats['total_practice_attempts'], 2)
        self.assertEqual(stats['total_time_spent_seconds'], 180)
        self.assertEqual(stats['total_questions_answered'], 12)
        self.assertEqual(stats['today_time_spent_minutes'], 1)
        self.assertEqual(stats['daily_goal_completion_pct'], 3.3)
        self.assertEqual(overview.data['accuracy_rates']['overall'], 75.0)
        self.assertEqual(overview.data['band_breakdown']['reading'], 8.0)
        self.assertEqual(overview.data['band_breakdown']['writing'], 7.5)
