import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.identity.models import StudentProfile
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-identity-test-secret')
class GraphIdentityAuthTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')

        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-identity-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-identity-test-secret',
        }
        self.addCleanup(self._cleanup_graph)

    def _cleanup_graph(self):
        if not graph_backend_enabled():
            return
        get_graph_client().query(
            "MATCH (p:Row:T_django_app_studentprofile) WHERE p.user_id = $user_id "
            "DETACH DELETE p",
            {'user_id': str(self.user_id)},
        )
        get_graph_client().query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $user_key "
            "OR u.email STARTS WITH 'graph-identity-' DETACH DELETE u",
            {'user_key': row_key('django_app_user', [str(self.user_id)])},
        )
        get_graph_client().query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_studentprofile'] DELETE s"
        )

    def test_first_request_creates_graph_user_and_profile_only_in_aura(self):
        response = self.client.get('/api/v1/profile/', **self.headers)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 1)
        profile = response.data['results'][0]
        self.assertEqual(profile['user']['id'], str(self.user_id))
        self.assertEqual(profile['user']['email'], self.email)
        self.assertEqual(profile['weekly_active_days'], [])
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())
        self.assertEqual(StudentProfile.objects.count(), 0)

        stored_user = GraphRepository(User).get_by_pk(self.user_id)
        self.assertEqual(stored_user.email, self.email)
        stored_profile = GraphRepository(StudentProfile).get_by_pk(profile['id'])
        self.assertEqual(stored_profile.user_id, self.user_id)

        detail_url = f"/api/v1/profile/{profile['id']}/"
        patched = self.client.patch(
            detail_url,
            {'target_overall_band': 7.5, 'daily_goal_minutes': 45},
            format='json',
            **self.headers,
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['target_overall_band'], 7.5)
        self.assertEqual(patched.data['daily_goal_minutes'], 45)
        self.assertEqual(patched.data['user']['email'], self.email)
        refreshed = GraphRepository(StudentProfile).get_by_pk(profile['id'])
        self.assertEqual(refreshed.target_overall_band, 7.5)
        self.assertEqual(refreshed.daily_goal_minutes, 45)

        deleted = self.client.delete(
            f'/internal/accounts/{self.user_id}/',
            HTTP_X_GATEWAY_SECRET='graph-identity-test-secret',
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(GraphRepository(User).exists(id=self.user_id))
        self.assertEqual(GraphRepository(StudentProfile).filter(user_id=self.user_id), [])
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())
