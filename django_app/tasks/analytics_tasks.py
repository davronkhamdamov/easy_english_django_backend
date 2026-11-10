import datetime
from celery import shared_task
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model

from django_app.shared.tasks import BaseTask
from django_app.features.analytics.models import LearningEvent, AnalyticsDailySummary
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyMastery

User = get_user_model()


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.analytics_tasks.async_aggregate_daily_summary')
def async_aggregate_daily_summary(self, user_id: str, date_str: str = None, request_id: str = None):
    """
    Asynchronously aggregates daily practice attempts, study duration, accuracy, and event counts
    into AnalyticsDailySummary. Idempotent & deterministic (prevents double-counting).
    """
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise ValueError(f"User with ID {user_id} does not exist.")

    if date_str:
        target_date = datetime.date.fromisoformat(date_str)
    else:
        target_date = timezone.now().date()

    attempts = PracticeAttempt.objects.filter(user=user, created_at__date=target_date)
    events = LearningEvent.objects.filter(user=user, created_at__date=target_date)

    total_attempts = attempts.count()
    total_time = sum(a.time_spent_seconds for a in attempts)
    modules_practiced = list(set(attempts.values_list('module_type', flat=True)))
    accuracy_list = [a.accuracy_rate for a in attempts if a.accuracy_rate is not None]
    avg_accuracy = (sum(accuracy_list) / len(accuracy_list)) if accuracy_list else 0.0

    bands = [a.score for a in attempts if a.score and a.score <= 9.0]
    best_band = max(bands) if bands else None

    vocab_reviews = VocabularyMastery.objects.filter(user=user, last_reviewed_at__date=target_date).count()

    with transaction.atomic():
        summary, _ = AnalyticsDailySummary.objects.select_for_update().update_or_create(
            user=user,
            date=target_date,
            defaults={
                'total_practice_attempts': total_attempts,
                'total_time_spent_seconds': total_time,
                'modules_practiced': modules_practiced,
                'skills_practiced': modules_practiced,
                'average_accuracy_rate': round(avg_accuracy, 1),
                'best_band_score': best_band,
                'events_count': events.count(),
                'vocabulary_reviewed_count': vocab_reviews,
                'summary_data': {
                    'aggregation_engine': 'Celery Analytics Worker',
                    'updated_at': timezone.now().isoformat(),
                }
            }
        )

    return {
        'status': 'success',
        'user_id': str(user_id),
        'date': target_date.isoformat(),
        'total_attempts': total_attempts,
        'average_accuracy': avg_accuracy,
        'request_id': request_id
    }


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.analytics_tasks.aggregate_all_daily_summaries')
def aggregate_all_daily_summaries(self):
    """
    Periodic Celery Beat task aggregating daily analytics summaries for all users active today.
    """
    today = timezone.now().date()
    active_user_ids = list(PracticeAttempt.objects.filter(created_at__date=today).values_list('user_id', flat=True).distinct())

    enqueued = 0
    for uid in active_user_ids:
        async_aggregate_daily_summary.delay(user_id=str(uid), date_str=today.isoformat())
        enqueued += 1

    return {'status': 'completed', 'active_users_processed': enqueued, 'date': today.isoformat()}
