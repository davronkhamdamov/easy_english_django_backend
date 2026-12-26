import datetime
import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from .models import PracticeAttempt, PracticeContent

User = get_user_model()


@override_settings(GATEWAY_SECRET='practice-test-secret')
class PracticeContentApiTests(TestCase):
    route = '/api/v1/practice/content'
    admin = {
        'HTTP_X_GATEWAY_SECRET': 'practice-test-secret',
        'HTTP_X_USER_ID': 'practice-admin',
        'HTTP_X_USER_ROLES': 'admin',
    }

    def setUp(self):
        self.client = APIClient()
        PracticeContent.objects.create(
            id='published', title='Speaking prompt', module='speaking',
            difficulty='band_7_plus', is_published=True,
        )
        PracticeContent.objects.create(
            id='draft', title='Reading prompt', module='reading', difficulty='hard',
        )

    def test_public_collection_filters_only_published_records(self):
        for query in ('', '?module=speaking', '?difficulty=band_7_plus'):
            with self.subTest(query=query):
                response = self.client.get(self.route + query)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item['id'] for item in response.data['items']], ['published'])
        self.assertEqual(self.client.get(self.route + '?module=reading').data['count'], 0)
        self.assertEqual(self.client.get(self.route + '/draft').status_code, 404)

    def test_admin_edits_and_publishes_by_id(self):
        payload = {
            'title': 'Automated Test Cue Card',
            'module': 'speaking',
            'difficulty': 'hard',
            'question_prompt': 'Describe a modern technological breakthrough.',
            'sample_answer': 'Quantum computing and generative foundation models.',
        }
        response = self.client.post(self.route, payload, format='json', **self.admin)
        self.assertEqual(response.status_code, 201, response.data)
        item_id = response.data['id']
        detail = f'{self.route}/{item_id}'
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(detail + '?include_drafts=true').status_code, 401)
        self.assertEqual(self.client.get(detail + '?include_drafts=true', **self.admin).data['id'], item_id)
        self.assertEqual(self.client.get(self.route + '?include_drafts=true', **self.admin).data['count'], 3)

        learner = {**self.admin, 'HTTP_X_USER_ID': 'practice-learner', 'HTTP_X_USER_ROLES': 'student'}
        self.assertEqual(self.client.patch(detail, {'is_published': True}, format='json', **learner).status_code, 403)
        self.assertEqual(self.client.get(detail + '?include_drafts=true', **learner).status_code, 403)

        updated = self.client.patch(
            detail, {'title': 'Edited title', 'is_published': True}, format='json', **self.admin,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        public = self.client.get(detail).data
        self.assertEqual(public['id'], item_id)
        self.assertEqual(public['title'], 'Edited title')
        self.assertEqual(public['sample_answer'], payload['sample_answer'])
        self.assertEqual(PracticeContent.objects.count(), 3)

        self.client.patch(detail, {'is_published': False}, format='json', **self.admin)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.delete(detail, **self.admin).status_code, 200)
        self.assertFalse(PracticeContent.objects.filter(pk=item_id).exists())


class PracticeEngineApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            id=uuid.uuid4(),
            username='practice-engine-user',
            email='practice-engine@example.com',
            password='test-only',
        )
        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def test_log_attempt_idempotency_and_crud_use_orm(self):
        event_id = uuid.uuid4()
        payload = {
            'module_type': 'reading',
            'score': 8,
            'max_score': 10,
            'time_spent_seconds': 120,
            'weakness_tags': ['Conditionals'],
            'metadata': {'content_id': 'content-1'},
        }
        headers = {'HTTP_IDEMPOTENCY_KEY': str(event_id)}
        created = self.client.post('/api/v1/practice/log/', payload, format='json', **headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['accuracy_rate'], 80.0)
        self.assertEqual(created.data['band_score'], 8.0)
        self.assertEqual(created.data['client_event_id'], str(event_id))
        attempt_id = created.data['id']
        self.assertEqual(PracticeAttempt.objects.filter(user=self.user).count(), 1)

        replay = self.client.post(
            '/api/v1/practice/log/',
            {**payload, 'score': 1},
            format='json',
            **headers,
        )
        self.assertEqual(replay.data['id'], attempt_id)
        self.assertEqual(replay.data['score'], 8.0)
        self.assertEqual(PracticeAttempt.objects.filter(user=self.user).count(), 1)

        listed = self.client.get('/api/v1/practice/')
        self.assertEqual(listed.data['count'], 1)
        patched = self.client.patch(
            f'/api/v1/practice/{attempt_id}/',
            {'score': 5},
            format='json',
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['accuracy_rate'], 50.0)
        self.assertEqual(self.client.delete(f'/api/v1/practice/{attempt_id}/').status_code, 204)
        self.assertFalse(PracticeAttempt.objects.filter(pk=attempt_id).exists())

    def test_progress_overview_and_trends_use_orm(self):
        today_noon = timezone.now().replace(hour=12, minute=0, second=0, microsecond=0)
        attempts = [
            PracticeAttempt.objects.create(
                user=self.user, module_type='reading', practice_type='reading', skill='reading',
                score=8, max_score=10, band_score=8.0, time_spent_seconds=120,
                correct_answers=8, total_questions=10, weakness_tags=['Conditionals'],
            ),
            PracticeAttempt.objects.create(
                user=self.user, module_type='reading', practice_type='reading', skill='reading',
                score=6, max_score=10, band_score=7.0, time_spent_seconds=60,
                correct_answers=6, total_questions=5, weakness_tags=['Conditionals', 'Scanning'],
            ),
            PracticeAttempt.objects.create(
                user=self.user, module_type='writing', practice_type='writing', skill='writing',
                score=7, max_score=10, band_score=7.5, time_spent_seconds=180,
                correct_answers=7, total_questions=2, weakness_tags=['Coherence'],
            ),
        ]
        for offset, attempt in enumerate(attempts):
            PracticeAttempt.objects.filter(pk=attempt.pk).update(
                created_at=today_noon + datetime.timedelta(seconds=offset)
            )

        overview = self.client.get('/api/v1/progress/overview/')
        self.assertEqual(overview.status_code, 200, overview.data)
        data = overview.data
        self.assertEqual(data['overall_estimated_band'], 7.0)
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
        self.assertEqual(curves['reading']['status'], 'mastered')
        self.assertEqual(curves['grammar']['status'], 'improving')
        self.assertEqual(data['accuracy_rates']['overall'], 70.0)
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

        trends = self.client.get('/api/v1/progress/trends/', {'timeframe': '7d'})
        self.assertEqual(trends.status_code, 200, trends.data)
        self.assertEqual(len(trends.data['daily_trends']), 7)
        latest = trends.data['daily_trends'][-1]
        self.assertEqual(latest['attempts_count'], 3)
        self.assertEqual(latest['time_spent_seconds'], 360)
        self.assertEqual(latest['accuracy_rate'], 70.0)
        self.assertEqual(latest['overall_band'], 6.0)
        self.assertEqual(latest['reading_band'], 6.5)
        self.assertEqual(trends.data['band_velocity_per_week'], 0.15)
        self.assertEqual(trends.data['estimated_days_to_target'], 46)
