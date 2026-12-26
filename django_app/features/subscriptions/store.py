"""Backend-neutral subscription state changes."""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import SubscriptionRecord


def using_graph() -> bool:
    return graph_backend_enabled()


def grant_premium(user) -> None:
    if using_graph():
        GraphRepository(user.__class__).update(user, is_premium=True)
        return
    user.is_premium = True
    user.save()


def activate_subscription(*, user, original_transaction_id, receipt_data, now, expires_at):
    if using_graph():
        grant_premium(user)
        repository = GraphRepository(SubscriptionRecord)
        subscription = repository.first(user=user, original_transaction_id=original_transaction_id)
        values = {
            'product_id': 'easy_ielts_premium_monthly',
            'status': 'active',
            'purchase_date': now,
            'expires_date': expires_at,
            'receipt_data': receipt_data,
        }
        if subscription is not None:
            return repository.update(subscription, **values)
        return repository.create(
            user=user,
            original_transaction_id=original_transaction_id,
            **values,
        )

    grant_premium(user)
    subscription, _ = SubscriptionRecord.objects.update_or_create(
        user=user,
        original_transaction_id=original_transaction_id,
        defaults={
            'product_id': 'easy_ielts_premium_monthly',
            'status': 'active',
            'purchase_date': now,
            'expires_date': expires_at,
            'receipt_data': receipt_data,
        },
    )
    return subscription


def active_subscription(user):
    if using_graph():
        return GraphRepository(SubscriptionRecord).first(user=user, status='active')
    return SubscriptionRecord.objects.filter(user=user, status='active').first()
