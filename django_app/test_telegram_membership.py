from datetime import datetime, timedelta, timezone as datetime_timezone
from io import StringIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.identity.models import TelegramMembershipLink
from django_app.features.identity.telegram_membership import TelegramUnavailable


@override_settings(
    TELEGRAM_MEMBERSHIP_REQUIRED=True,
    TELEGRAM_UPDATE_MODE='webhook',
    TELEGRAM_BOT_TOKEN='test-token',
    TELEGRAM_BOT_USERNAME='TestMembershipBot',
    TELEGRAM_WEBHOOK_SECRET='test-webhook-secret',
)
class TelegramMembershipTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='learner', email='learner@example.com')
        self.client.force_authenticate(self.user)
        self.membership = reverse('telegram-membership')
        self.webhook = reverse('telegram-webhook')

    def challenge(self):
        url = self.client.post(self.membership).data['bot_url']
        return parse_qs(urlsplit(url).query)['start'][0]

    def deliver(self, challenge, user_id=123, secret='test-webhook-secret'):
        return self.client.post(
            self.webhook,
            {'message': {
                'chat': {'type': 'private', 'id': user_id},
                'from': {'id': user_id},
                'text': f'/start {challenge}',
            }},
            format='json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN=secret,
        )

    @patch('django_app.features.identity.telegram_membership.telegram_api')
    def test_links_account_and_checks_current_membership(self, telegram_api):
        self.assertFalse(self.client.get(self.membership).data['allowed'])
        challenge = self.challenge()
        response = self.deliver(challenge)
        self.assertEqual(response.status_code, 200)
        keyboard = response.data['reply_markup']['inline_keyboard']
        self.assertEqual(keyboard[0][0]['url'], 'https://t.me/easyenglishapp')
        self.assertEqual(keyboard[1][0]['callback_data'], 'verify_membership')
        self.deliver(challenge, user_id=456)
        telegram_api.return_value = {'status': 'member'}
        self.assertTrue(self.client.get(self.membership).data['allowed'])
        telegram_api.assert_called_once_with('getChatMember', chat_id=-1003742424124, user_id=123)
        telegram_api.return_value = {'status': 'left'}
        self.assertFalse(self.client.get(self.membership).data['allowed'])
        telegram_api.side_effect = TelegramUnavailable
        self.assertEqual(self.client.get(self.membership).status_code, 503)

    def test_rejects_forged_and_expired_links(self):
        challenge = self.challenge()
        self.assertEqual(self.deliver(challenge, secret='wrong').status_code, 403)
        TelegramMembershipLink.objects.filter(user=self.user).update(
            challenge_expires_at=timezone.now() - timedelta(seconds=1),
        )
        self.deliver(challenge)
        self.assertIsNone(TelegramMembershipLink.objects.get(user=self.user).telegram_user_id)

    def test_telegram_account_cannot_link_to_a_second_learner(self):
        self.deliver(self.challenge())
        other = get_user_model().objects.create_user(username='other', email='other@example.com')
        self.client.force_authenticate(other)
        response = self.deliver(self.challenge())
        self.assertIn('already linked', response.data['text'])
        self.assertIsNone(TelegramMembershipLink.objects.get(user=other).telegram_user_id)

    def test_status_requires_app_authentication(self):
        self.client.force_authenticate(None)
        self.assertEqual(self.client.get(self.membership).status_code, 401)

    def test_app_review_access_requires_the_configured_gateway_identity_and_deadline(self):
        review_id = str(self.user.pk)
        tomorrow = timezone.now() + timedelta(days=1)
        with override_settings(APP_REVIEW_USER_ID=review_id, APP_REVIEW_ACCESS_UNTIL=tomorrow):
            self.assertFalse(self.client.get(self.membership).data['allowed'])
            self.client.force_authenticate(self.user, token={'gateway_user_id': 'other-account'})
            self.assertFalse(self.client.get(self.membership).data['allowed'])
            self.client.force_authenticate(self.user, token={'gateway_user_id': review_id})
            self.assertEqual(self.client.get(self.membership).data, {'allowed': True})
            self.assertEqual(self.client.post(self.membership).data, {'allowed': True})

        with override_settings(APP_REVIEW_USER_ID=review_id, APP_REVIEW_ACCESS_UNTIL=timezone.now()):
            self.assertFalse(self.client.get(self.membership).data['allowed'])

    @override_settings(TELEGRAM_MEMBERSHIP_REQUIRED=False)
    def test_disabled_gate_allows_access_without_telegram(self):
        self.assertEqual(self.client.get(self.membership).data, {'allowed': True})


    @override_settings(TELEGRAM_UPDATE_MODE='polling', TELEGRAM_WEBHOOK_SECRET='')
    @patch('django_app.management.commands.run_telegram_bot.telegram_api')
    def test_polling_worker_links_account_and_replies(self, telegram_api):
        challenge = self.challenge()
        telegram_api.side_effect = [
            {'id': 999, 'username': 'TestMembershipBot'},
            {'url': ''},
            {'status': 'administrator'},
            [
                {'update_id': 1, 'message': {
                    'chat': {'type': 'private', 'id': 123},
                    'from': {'id': 123},
                    'text': '/start',
                }},
                {'update_id': 2, 'message': {
                    'chat': {'type': 'private', 'id': 123},
                    'from': {'id': 123},
                    'text': f'/start {challenge}',
                }},
            ],
            True,
            True,
            KeyboardInterrupt,
        ]
        call_command('run_telegram_bot', stdout=StringIO())
        self.assertEqual(TelegramMembershipLink.objects.get(user=self.user).telegram_user_id, 123)
        calls = telegram_api.call_args_list
        self.assertEqual(calls[4].args, ('sendMessage',))
        self.assertIn('Open Telegram bot', calls[4].kwargs['text'])
        self.assertEqual(calls[5].args, ('sendMessage',))
        self.assertIn('Verify subscription', calls[5].kwargs['text'])
        self.assertEqual(calls[6].kwargs['offset'], 3)
        self.assertEqual(self.deliver(challenge).status_code, 403)

    @patch('django_app.features.identity.telegram_membership.telegram_api')
    def test_bot_verifies_subscription_from_inline_button(self, telegram_api):
        self.deliver(self.challenge())
        update = {'callback_query': {'id': 'query', 'from': {'id': 123}, 'data': 'verify_membership'}}
        telegram_api.return_value = {'status': 'left'}
        response = self.client.post(
            self.webhook, update, format='json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-webhook-secret',
        )
        self.assertEqual(response.data['method'], 'answerCallbackQuery')
        self.assertIn('Join @easyenglishapp', response.data['text'])
        telegram_api.return_value = {'status': 'member'}
        response = self.client.post(
            self.webhook, update, format='json',
            HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-webhook-secret',
        )
        self.assertIn('Subscription verified', response.data['text'])

    def test_records_latest_exit_from_the_configured_channel(self):
        self.deliver(self.challenge())
        leave = {
            'chat': {'id': -1003742424124},
            'date': 1700000000,
            'old_chat_member': {'status': 'member'},
            'new_chat_member': {'status': 'left', 'user': {'id': 123}},
        }

        def deliver_change(change):
            response = self.client.post(
                self.webhook, {'chat_member': change}, format='json',
                HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN='test-webhook-secret',
            )
            self.assertEqual(response.status_code, 200)

        link = TelegramMembershipLink.objects.get(user=self.user)
        deliver_change({**leave, 'chat': {'id': -10099999}})
        link.refresh_from_db()
        self.assertIsNone(link.last_left_at)
        deliver_change(leave)
        deliver_change({**leave, 'date': leave['date'] - 1})
        deliver_change({
            **leave, 'date': leave['date'] + 1,
            'new_chat_member': {'status': 'member', 'user': {'id': 123}},
        })
        link.refresh_from_db()
        self.assertEqual(
            link.last_left_at,
            datetime.fromtimestamp(leave['date'], tz=datetime_timezone.utc),
        )
