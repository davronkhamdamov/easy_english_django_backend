import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.personalization.models import UserLearningMemory
from django_app.features.subscriptions.models import SubscriptionRecord
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


class _FakeSynthesisResult:
    def to_dict(self):
        return {
            'predicted_overall_band': 7.1,
            'skill_mastery_vector': {'reading': 7.5, 'writing': 6.5},
            'retention_rate': 0.9,
            'weak_grammar_topics': ['Articles'],
            'vocabulary_gaps': ['Collocations'],
            'critical_weaknesses': ['Cohesion'],
            'scheduled_reviews': [{'topic': 'Articles', 'days': 3}],
            'remediation_plan': {'daily_focus': 'Cohesion'},
            'long_term_memory': {'trend': 'improving'},
            'ai_coach_notes': 'Keep going.',
        }


class _FakeAIClient:
    calls = []

    def synthesize_learning_memory(self, **kwargs):
        self.calls.append(kwargs)
        return _FakeSynthesisResult()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-personalization-test-secret')
class GraphPersonalizationSubscriptionTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-personalization-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-personalization-test-secret',
        }
        self.addCleanup(self._cleanup)
        _FakeAIClient.calls = []

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        for label in ('userlearningmemory', 'subscriptionrecord', 'studentprofile'):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id = $user_id DETACH DELETE n',
                {'user_id': str(self.user_id)},
            )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $key OR u.email STARTS WITH 'graph-personalization-' "
            "OR u.email STARTS WITH 'graph-subscription-' DETACH DELETE u",
            {'key': row_key('django_app_user', [str(self.user_id)])},
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_userlearningmemory', 'django_app_subscriptionrecord', "
            "'django_app_studentprofile'] DELETE s"
        )

    def test_subscription_verify_and_restore_use_graph_user_and_record(self):
        tx_id = 'neo4j-sub-' + self.suffix
        verified = self.client.post(
            '/api/v1/subscription/verify_apple_receipt/',
            {'receipt_data': 'test-receipt', 'original_transaction_id': tx_id},
            format='json',
            **self.headers,
        )
        self.assertEqual(verified.status_code, 200, verified.data)
        self.assertEqual(verified.data['status'], 'success')
        self.assertTrue(verified.data['is_premium'])
        self.assertTrue(verified.data['expires_at'])

        stored_user = GraphRepository(User).get_by_pk(self.user_id)
        self.assertTrue(stored_user.is_premium)
        subscriptions = GraphRepository(SubscriptionRecord).filter(user_id=self.user_id)
        self.assertEqual(len(subscriptions), 1)
        subscription = subscriptions[0]
        self.assertEqual(subscription.original_transaction_id, tx_id)
        self.assertEqual(subscription.status, 'active')
        self.assertEqual(subscription.receipt_data, 'test-receipt')
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())
        self.assertEqual(SubscriptionRecord.objects.count(), 0)

        restored = self.client.post(
            '/api/v1/subscription/restore_purchases/', format='json', **self.headers
        )
        self.assertEqual(restored.status_code, 200, restored.data)
        self.assertEqual(restored.data['status'], 'restored')
        self.assertTrue(restored.data['is_premium'])

    def test_memory_current_and_synthesize_use_graph(self):
        current = self.client.get('/api/v1/memory/current/', **self.headers)
        self.assertEqual(current.status_code, 200, current.data)
        self.assertEqual(current.data['predicted_overall_band'], 6.5)
        self.assertEqual(current.data['weak_grammar_topics'][0], 'Conditionals')
        self.assertEqual(UserLearningMemory.objects.count(), 0)

        with patch(
            'django_app.features.personalization.views.AIEngineClient',
            return_value=_FakeAIClient(),
        ):
            synthesized = self.client.post('/api/v1/memory/synthesize/', format='json', **self.headers)
        self.assertEqual(synthesized.status_code, 200, synthesized.data)
        self.assertEqual(synthesized.data['predicted_overall_band'], 7.1)
        self.assertEqual(synthesized.data['skill_mastery_vector'], {'reading': 7.5, 'writing': 6.5})
        self.assertEqual(synthesized.data['ai_coach_notes'], 'Keep going.')
        self.assertEqual(len(_FakeAIClient.calls), 1)
        call = _FakeAIClient.calls[0]
        self.assertEqual(call['user_profile']['current_level'], 'Intermediate')
        self.assertEqual(call['mistake_history'], [])
        self.assertEqual(call['vocab_mastery'], [])
        self.assertEqual(call['test_results'], [])
        self.assertEqual(call['practice_attempts'], [])

        stored = GraphRepository(UserLearningMemory).first(user_id=self.user_id)
        self.assertEqual(stored.predicted_overall_band, 7.1)
        self.assertEqual(stored.skill_mastery_vector, {'reading': 7.5, 'writing': 6.5})
        self.assertEqual(stored.retention_rate, 0.9)
        self.assertIsNotNone(stored.last_synthesis_at)
        self.assertEqual(len(GraphRepository(UserLearningMemory).filter(user_id=self.user_id)), 1)
