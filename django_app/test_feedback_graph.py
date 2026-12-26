import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.feedback.models import FeedbackSubmission
from django_app.shared.graph import get_graph_client, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='feedback-graph-test-secret')
class FeedbackGraphPathTests(APITestCase):
    submit_url = '/api/v1/feedback/'
    admin_url = '/api/v1/feedback/admin/'
    report = {'category': 'report', 'title': 'Audio issue', 'message': 'Playback stops early.'}

    def setUp(self):
        client = get_graph_client()
        if not client.enabled:
            self.skipTest('NEO4J_URI is not configured')

        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.admin_id = uuid.uuid4()
        self.username = 'neo4j_fb_' + self.suffix
        self.email = f'neo4j-fb-{self.suffix}@example.invalid'
        self.graph_user_repo = GraphRepository(User)
        self.feedback_repo = GraphRepository(FeedbackSubmission)

        self.sql_user = User.objects.create_user(
            id=self.user_id,
            username=self.username,
            email=self.email,
            password='test-only',
        )
        self.addCleanup(lambda: User.objects.filter(pk__in=[self.user_id, self.admin_id]).delete())
        self.graph_user_repo.create(
            id=self.user_id,
            username=self.username,
            email=self.email,
            password='test-only',
        )
        self.addCleanup(self._cleanup_graph)

        self.learner = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_GATEWAY_SECRET': 'feedback-graph-test-secret',
        }
        self.admin = {
            **self.learner,
            'HTTP_X_USER_ID': str(self.admin_id),
            'HTTP_X_USER_ROLE': 'admin',
            'HTTP_X_USER_EMAIL': f'neo4j-fb-admin-{self.suffix}@example.invalid',
        }

    def _cleanup_graph(self):
        for submission in self.feedback_repo.filter(user_id=self.user_id):
            self.feedback_repo.delete(submission)
        get_graph_client().query(
            'MATCH (n:Row {_key: $key}) DETACH DELETE n',
            {'key': row_key('django_app_user', [str(self.user_id)])},
        )

    def test_feedback_uses_graph_when_configured(self):
        key = uuid.uuid4().hex
        headers = {**self.learner, 'HTTP_IDEMPOTENCY_KEY': key}
        created = self.client.post(self.submit_url, self.report, format='json', **headers)

        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['status'], 'new')
        self.assertEqual(created.data['title'], self.report['title'])
        submission_id = created.data['id']
        stored = self.feedback_repo.get_by_pk(submission_id)
        self.assertEqual(stored.user_id, self.user_id)
        self.assertEqual(stored.gateway_user_id, str(self.user_id))
        self.assertEqual(stored.status, 'new')
        self.assertEqual(FeedbackSubmission.objects.count(), 0)

        replay = self.client.post(self.submit_url, self.report, format='json', **headers)
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(replay.data['id'], submission_id)
        conflict = self.client.post(
            self.submit_url,
            {**self.report, 'title': 'Different title'},
            format='json',
            **headers,
        )
        self.assertEqual(conflict.status_code, 409)
        invalid = self.client.post(
            self.submit_url,
            self.report,
            format='json',
            **{**headers, 'HTTP_IDEMPOTENCY_KEY': 'invalid'},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(len(self.feedback_repo.filter(user_id=self.user_id)), 1)

        page = self.client.get(self.admin_url, {'page_size': 100}, **self.admin)
        self.assertEqual(page.status_code, 200, page.data)
        listed = next(item for item in page.data['results'] if item['id'] == submission_id)
        self.assertEqual(listed['gateway_user_id'], str(self.user_id))

        detail_url = f'{self.admin_url}{submission_id}/'
        updated = self.client.patch(
            detail_url, {'status': 'resolved', 'message': 'Overwrite'}, format='json', **self.admin
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['status'], 'resolved')
        refreshed = self.feedback_repo.get_by_pk(submission_id)
        self.assertEqual(refreshed.status, 'resolved')
        self.assertEqual(refreshed.message, self.report['message'])

        filtered = self.client.get(
            self.admin_url, {'status': 'resolved', 'category': 'report', 'page_size': 100}, **self.admin
        )
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertIn(submission_id, [item['id'] for item in filtered.data['results']])
