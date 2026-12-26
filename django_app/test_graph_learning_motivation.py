import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.achievements.models import AchievementModel
from django_app.features.identity.models import StudentProfile
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()
BADGE_IDS = [
    'badge_vocab_10', 'badge_vocab_50', 'badge_grammar_3', 'badge_placement', 'badge_mock_1',
]


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-learning-test-secret')
class GraphLearningMotivationTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-learning-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-learning-test-secret',
        }
        self.keys = []
        self.preexisting_badges = {
            row['id']
            for row in get_graph_client().query(
                'MATCH (a:Row:T_django_app_achievementmodel) RETURN a.id AS id'
            )
        }
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        for label in ('userlearningmemory', 'studentprofile'):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id = $user_id DETACH DELETE n',
                {'user_id': str(self.user_id)},
            )
        keys = list(self.keys)
        keys.extend(
            row_key('django_app_achievementmodel', [badge_id])
            for badge_id in BADGE_IDS
            if badge_id not in self.preexisting_badges
        )
        if keys:
            client.query(
                'MATCH (n:Row) WHERE n._key IN $keys DETACH DELETE n',
                {'keys': keys},
            )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $key "
            "OR u.email STARTS WITH 'graph-learning-' DETACH DELETE u",
            {'key': row_key('django_app_user', [str(self.user_id)])},
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_userachievementmodel', 'django_app_studentprofile'] DELETE s"
        )

    def test_learning_path_today_uses_graph_profile_and_attempts(self):
        response = self.client.get('/api/v1/learning_path/today/', **self.headers)

        self.assertEqual(response.status_code, 200, response.data)
        plan = response.data['today']
        self.assertEqual(len(plan['tasks']), 4)
        self.assertEqual(len(response.data['tomorrow']['tasks']), 3)
        self.assertEqual(plan['total_tasks_count'], 4)
        self.assertEqual(plan['completed_tasks_count'], 0)
        self.assertEqual(plan['daily_goal_minutes'], 30)
        self.assertEqual(plan['completion_percentage'], 0.0)
        self.assertTrue(GraphRepository(StudentProfile).exists(user_id=self.user_id))
        self.assertEqual(StudentProfile.objects.count(), 0)
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())

    def test_motivation_overview_reads_and_seeds_badges_in_graph(self):
        response = self.client.get('/api/v1/motivation/overview/', **self.headers)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['streak_info']['weekly_active_days_count'], 0)
        self.assertEqual(len(response.data['streak_info']['weekly_breakdown']), 7)
        self.assertEqual(response.data['unlocked_badges'], [])
        self.assertEqual(len(response.data['locked_badges']), 5)
        self.assertEqual({item['id'] for item in response.data['locked_badges']}, set(BADGE_IDS))
        self.assertEqual(len(response.data['motivational_cards']), 2)
        self.assertEqual(AchievementModel.objects.count(), 0)
        self.assertEqual(StudentProfile.objects.count(), 0)
        for badge_id in BADGE_IDS:
            if badge_id not in self.preexisting_badges:
                self.keys.append(row_key('django_app_achievementmodel', [badge_id]))
