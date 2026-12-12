import json
import re
import secrets
from datetime import datetime, timedelta, timezone as datetime_timezone
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.urls import path
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .models import TelegramMembershipLink

CHANNEL = '@easyenglishapp'
CHANNEL_CHAT_ID = -1003742424124
CHANNEL_URL = 'https://t.me/easyenglishapp'


class TelegramUnavailable(Exception):
    pass


def telegram_api(method, *, request_timeout=5, **params):
    url = f'https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/{method}'
    try:
        form = {
            key: json.dumps(value) if isinstance(value, (dict, bool)) else value
            for key, value in params.items()
        }
        with urlopen(url, data=urlencode(form).encode(), timeout=request_timeout) as response:
            payload = json.load(response)
        if payload['ok'] is True:
            return payload['result']
    except (URLError, OSError, KeyError, TypeError, ValueError):
        pass
    raise TelegramUnavailable


def telegram_ready():
    return bool(
        settings.TELEGRAM_BOT_TOKEN
        and re.fullmatch(r'[A-Za-z0-9_]{5,32}', settings.TELEGRAM_BOT_USERNAME)
        and (
            settings.TELEGRAM_UPDATE_MODE == 'polling'
            or (
                settings.TELEGRAM_UPDATE_MODE == 'webhook'
                and re.fullmatch(r'[A-Za-z0-9_-]{1,256}', settings.TELEGRAM_WEBHOOK_SECRET)
            )
        )
    )


@api_view(['GET', 'POST'])
def membership(request):
    if not settings.TELEGRAM_MEMBERSHIP_REQUIRED:
        return Response({'allowed': True})
    review_until = settings.APP_REVIEW_ACCESS_UNTIL
    if (
        settings.APP_REVIEW_USER_ID
        and review_until is not None
        and timezone.is_aware(review_until)
        and timezone.now() < review_until
        and isinstance(request.auth, dict)
        and request.auth.get('gateway_user_id') == settings.APP_REVIEW_USER_ID
    ):
        return Response({'allowed': True})
    if not telegram_ready():
        return Response({'detail': 'Telegram verification is unavailable.'}, status=503)

    link = TelegramMembershipLink.objects.filter(user=request.user).first()
    if link and link.telegram_user_id:
        try:
            allowed = is_channel_member(link.telegram_user_id)
        except TelegramUnavailable:
            return Response({'detail': 'Telegram verification is unavailable.'}, status=503)
        return Response({
            'allowed': allowed,
            'linked': True,
            'channel_url': CHANNEL_URL,
            'bot_url': (
                f'https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=join'
                if request.method == 'POST' else None
            ),
        })

    result = {'allowed': False, 'linked': False, 'channel_url': CHANNEL_URL}
    if request.method == 'POST':
        link, _ = TelegramMembershipLink.objects.get_or_create(user=request.user)
        challenge = secrets.token_urlsafe(24)
        changed = TelegramMembershipLink.objects.filter(pk=link.pk, telegram_user_id__isnull=True).update(
            challenge=challenge,
            challenge_expires_at=timezone.now() + timedelta(minutes=10),
        )
        if changed:
            result['bot_url'] = f'https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start={challenge}'
        else:
            result['bot_url'] = f'https://t.me/{settings.TELEGRAM_BOT_USERNAME}?start=join'
    return Response(result)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def telegram_webhook(request):
    expected = settings.TELEGRAM_WEBHOOK_SECRET
    supplied = request.headers.get('X-Telegram-Bot-Api-Secret-Token', '')
    if (
        not settings.TELEGRAM_MEMBERSHIP_REQUIRED
        or settings.TELEGRAM_UPDATE_MODE != 'webhook'
        or not expected
        or not secrets.compare_digest(supplied.encode(), expected.encode())
    ):
        return Response(status=403)

    reply = handle_telegram_update(request.data)
    return Response(reply or {'ok': True})


def is_channel_member(user_id):
    member = telegram_api('getChatMember', chat_id=CHANNEL_CHAT_ID, user_id=user_id)
    if not isinstance(member, dict) or not isinstance(member.get('status'), str):
        raise TelegramUnavailable
    return has_membership(member)


def has_membership(member):
    return member['status'] in {'creator', 'administrator', 'member'} or (
        member['status'] == 'restricted' and member.get('is_member') is True
    )


def record_membership_exit(change):
    if not isinstance(change, dict) or change.get('chat', {}).get('id') != CHANNEL_CHAT_ID:
        return

    previous = change.get('old_chat_member', {})
    current = change.get('new_chat_member', {})
    if not has_membership(previous) or has_membership(current):
        return

    telegram_user_id = current['user']['id']
    left_at = datetime.fromtimestamp(change['date'], tz=datetime_timezone.utc)
    TelegramMembershipLink.objects.filter(
        Q(last_left_at__isnull=True) | Q(last_left_at__lt=left_at),
        telegram_user_id=telegram_user_id,
    ).update(last_left_at=left_at)


def membership_prompt(user_id):
    return {
        'method': 'sendMessage',
        'chat_id': user_id,
        'text': f'Join {CHANNEL}, then tap Verify subscription. After verification, return to Easy English.',
        'reply_markup': {'inline_keyboard': [
            [{'text': f'Join {CHANNEL}', 'url': CHANNEL_URL}],
            [{'text': 'Verify subscription', 'callback_data': 'verify_membership'}],
        ]},
    }


def handle_telegram_update(update):
    if not isinstance(update, dict):
        return None

    if 'chat_member' in update:
        record_membership_exit(update['chat_member'])
        return None

    callback = update.get('callback_query')
    if isinstance(callback, dict) and callback.get('data') == 'verify_membership':
        sender = callback.get('from', {})
        user_id = sender.get('id') if isinstance(sender, dict) else None
        callback_id = callback.get('id')
        if type(user_id) is not int or not 0 < user_id < 2**52 or not isinstance(callback_id, str):
            return None

        if not TelegramMembershipLink.objects.filter(telegram_user_id=user_id).exists():
            text = 'Open the bot from Easy English to connect your account first.'
        else:
            try:
                verified = is_channel_member(user_id)
                text = (
                    'Subscription verified. Return to Easy English to continue.'
                    if verified else f'Join {CHANNEL}, then tap Verify subscription again.'
                )
            except TelegramUnavailable:
                text = 'Telegram verification is unavailable. Please try again.'
        return {
            'method': 'answerCallbackQuery',
            'callback_query_id': callback_id,
            'text': text,
            'show_alert': True,
        }

    message = update.get('message')

    if not isinstance(message, dict):
        return None
    sender = message.get('from', {})
    chat = message.get('chat', {})
    text = message.get('text')
    if not isinstance(sender, dict) or not isinstance(chat, dict) or not isinstance(text, str):
        return None
    user_id = sender.get('id')
    if chat.get('type') != 'private' or sender.get('is_bot') or type(user_id) is not int:
        return None
    if not 0 < user_id < 2**52 or chat.get('id') != user_id:
        return None
    if text in ('/start', '/start join'):
        if TelegramMembershipLink.objects.filter(telegram_user_id=user_id).exists():
            return membership_prompt(user_id)
        return {
            'method': 'sendMessage',
            'chat_id': user_id,
            'text': 'Open Easy English and tap Open Telegram bot to link this account.',
        }
    match = re.fullmatch(r'/start ([A-Za-z0-9_-]{32})', text)
    if not match:
        return None

    try:
        with transaction.atomic():
            linked = TelegramMembershipLink.objects.filter(
                challenge=match[1],
                challenge_expires_at__gt=timezone.now(),
                telegram_user_id__isnull=True,
            ).update(telegram_user_id=user_id, challenge=None, challenge_expires_at=None)
    except IntegrityError:
        return {
            'method': 'sendMessage',
            'chat_id': user_id,
            'text': 'This Telegram account is already linked to another Easy English account.',
        }
    if linked or TelegramMembershipLink.objects.filter(telegram_user_id=user_id).exists():
        return membership_prompt(user_id)
    return {
        'method': 'sendMessage',
        'chat_id': user_id,
        'text': 'This link has expired or was already used. Return to Easy English to get a new link.',
    }


urlpatterns = [
    path('', membership, name='telegram-membership'),
    path('webhook/', telegram_webhook, name='telegram-webhook'),
]
