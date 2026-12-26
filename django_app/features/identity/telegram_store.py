"""Backend-neutral Telegram membership persistence."""

from django.db import IntegrityError, transaction
from django.db.models import Q

from django_app.shared.graph import (
    encode_value,
    get_graph_client,
    graph_backend_enabled,
    graph_time,
    row_key,
)
from django_app.shared.graph_repository import GraphRepository

from .models import TelegramMembershipLink

_TABLE = 'django_app_telegrammembershiplink'


def using_graph() -> bool:
    return graph_backend_enabled()


def get_link(user):
    if using_graph():
        return GraphRepository(TelegramMembershipLink).first(user=user)
    return TelegramMembershipLink.objects.filter(user=user).first()


def get_or_create_link(user):
    if using_graph():
        repository = GraphRepository(TelegramMembershipLink)
        link = repository.first(user=user)
        if link is not None:
            return link, False
        return repository.create(user=user), True
    return TelegramMembershipLink.objects.get_or_create(user=user)


def set_link_challenge(link, challenge, expires_at) -> bool:
    if using_graph():
        rows = get_graph_client().query(
            "MATCH (l:Row:T_django_app_telegrammembershiplink {_key: $key}) "
            "WHERE l.telegram_user_id IS NULL "
            "SET l.challenge = $challenge, l.challenge_expires_at = $expires, l._hash = null "
            "RETURN count(l) AS changed",
            {
                'key': row_key(_TABLE, [encode_value(link.pk)]),
                'challenge': challenge,
                'expires': graph_time(expires_at),
            },
        )
        return bool(rows and int(rows[0]['changed']) > 0)
    return TelegramMembershipLink.objects.filter(
        pk=link.pk, telegram_user_id__isnull=True
    ).update(challenge=challenge, challenge_expires_at=expires_at)


def record_exit(telegram_user_id, left_at) -> int:
    if using_graph():
        repository = GraphRepository(TelegramMembershipLink)
        changed = 0
        for link in repository.filter(telegram_user_id=telegram_user_id):
            if link.last_left_at is None or link.last_left_at < left_at:
                repository.update(link, last_left_at=left_at)
                changed += 1
        return changed
    return TelegramMembershipLink.objects.filter(
        Q(last_left_at__isnull=True) | Q(last_left_at__lt=left_at),
        telegram_user_id=telegram_user_id,
    ).update(last_left_at=left_at)


def telegram_account_linked(telegram_user_id) -> bool:
    if using_graph():
        return GraphRepository(TelegramMembershipLink).exists(
            telegram_user_id=telegram_user_id
        )
    return TelegramMembershipLink.objects.filter(telegram_user_id=telegram_user_id).exists()


def link_telegram_user(challenge, telegram_user_id, now) -> str:
    """Return 'linked', 'conflict', or 'stale' for a bot start challenge."""
    if using_graph():
        repository = GraphRepository(TelegramMembershipLink)
        if repository.exists(telegram_user_id=telegram_user_id):
            return 'conflict'
        candidates = repository.filter(
            challenge=challenge,
            challenge_expires_at__gt=now,
            telegram_user_id__isnull=True,
            limit=1,
        )
        if not candidates:
            return 'stale'
        if repository.exists(telegram_user_id=telegram_user_id):
            return 'conflict'
        repository.update(
            candidates[0],
            telegram_user_id=telegram_user_id,
            challenge=None,
            challenge_expires_at=None,
        )
        return 'linked'

    try:
        with transaction.atomic():
            linked = TelegramMembershipLink.objects.filter(
                challenge=challenge,
                challenge_expires_at__gt=now,
                telegram_user_id__isnull=True,
            ).update(
                telegram_user_id=telegram_user_id,
                challenge=None,
                challenge_expires_at=None,
            )
    except IntegrityError:
        return 'conflict'
    return 'linked' if linked else 'stale'
