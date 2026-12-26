import os
import uuid
from unittest import skipUnless
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import override_settings
from django.urls import reverse
from rest_framework.test import APITestCase

from django_app.features.identity.models import TelegramMembershipLink
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

link_repository = GraphRepository(TelegramMembershipLink)


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(
    GATEWAY_SECRET='graph-telegram-secret',
    TELEGRAM_MEMBERSHIP_REQUIRED=True,
    TELEGRAM_UPDATE_MODE='webhook',
    TELEGRAM_BOT_TOKEN='test-token',
    TELEGRAM_BOT_USERNAME='TestMembershipBot',
    TELEGRAM_WEBHOOK_SECRET='test-webhook-secret',
)
class GraphTelegramMembershipTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_ids = [uuid.uuid4(), uuid.uuid4()]
        self.emails = [
            f'graph-telegram-{self.suffix}-{index}@example.invalid' for index in range(2)
        ]
        self.headers = [self._headers(index) for index in range(2)]
        self.membership = reverse('telegram-membership')
        self.webhook = reverse('telegram-webhook')
        self.addCleanup(self._cleanup)

    def _headers(self, index):
        return {
            'HTTP_X_USER_ID': str(self.user_ids[index]),
            'HTTP_X_USER_EMAIL': self.emails[index],
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-telegram-secret',
        }

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        for label in ('telegrammembershiplink', 'studentprofile'):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id IN $ids DETACH DELETE n',
                {'ids': [str(user_id) for user_id in self.user_ids]},
            )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u.email STARTS WITH 'graph-telegram-' DETACH DELETE u"
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_telegrammembershiplink', 'django_app_studentprofile'] DELETE s"
        )

    def _challenge(self, index):
        response = self.client.post(self.membership, **self.headers[index])
        self.assertEqual(response.status_code, 200, response.data)
        return parse_qs(urlsplit(response.data['bot_url']).query)['start'][0]

    def _deliver(self, challenge, telegram_user_id=123, secret='test-webhook-secret'):
        return self.client.post(
            self.webhook,
            {'message': {
                'chat': {'type': 'private', 'id': telegram_user_id},
                'from': {'id': telegram_user_id},
                'text': f'/start {challenge}',
            }},
            format='json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret,
        )

    @patch('django_app.features.identity.telegram_membership.telegram_api')
    def test_links_account_in_graph_and_checks_membership(self, telegram_api):
        initial = self.client.get(self.membership, **self.headers[0])
        self.assertEqual(initial.status_code, 200, initial.data)
        self.assertFalse(initial.data['allowed'])

        challenge = self._challenge(0)
        delivered = self._deliver(challenge)
        self.assertEqual(delivered.status_code, 200, delivered.data)
        keyboard = delivered.data['reply_markup']['inline_keyboard']
        self.assertEqual(keyboard[0][0]['url'], 'https://t.me/easyenglishapp')
        self.assertEqual(keyboard[1][0]['callback_data'], 'verify_membership')

        links = link_repository.filter(user_id=self.user_ids[0])
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].telegram_user_id, 123)
        self.assertIsNone(links[0].challenge)
        self.assertEqual(TelegramMembershipLink.objects.count(), 0)

        telegram_api.return_value = {'status': 'member'}
        allowed = self.client.get(self.membership, **self.headers[0])
        self.assertEqual(allowed.status_code, 200, allowed.data)
        self.assertTrue(allowed.data['allowed'])
        self.assertTrue(allowed.data['linked'])
        telegram_api.return_value = {'status': 'left'}
        self.assertFalse(self.client.get(self.membership, **self.headers[0]).data['allowed'])

    def test_telegram_account_cannot_link_to_second_graph_learner(self):
        self.assertEqual(self._deliver(self._challenge(0)).status_code, 200)
        other_challenge = self._challenge(1)
        conflict = self._deliver(other_challenge)
        self.assertEqual(conflict.status_code, 200, conflict.data)
        self.assertIn('already linked', conflict.data['text'])
        other_link = link_repository.first(user_id=self.user_ids[1])
        self.assertIsNone(other_link.telegram_user_id)
