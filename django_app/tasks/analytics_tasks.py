import datetime
from datetime import time
from celery import shared_task
from django.utils import timezone
from django.contrib.auth import get_user_model

from django_app.shared.tasks import BaseTask
from django_app.features.analytics.models import LearningActivity
from django_app.features.analytics.services import AnalyticsService
from django_app.features.practice.models import PracticeAttempt
from django_app.features.assessment.models import MockExamResultModel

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

    summary = AnalyticsService.compute_daily_summary(user, target_date)
    summary.summary_data = {
        'aggregation_engine': 'Celery Analytics Worker',
        'updated_at': timezone.now().isoformat(),
    }
    summary.save(update_fields=['summary_data', 'updated_at'])

    return {
        'status': 'success',
        'user_id': str(user_id),
        'date': target_date.isoformat(),
        'total_attempts': summary.total_practice_attempts,
        'average_accuracy': summary.average_accuracy_rate,
        'request_id': request_id
    }


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.analytics_tasks.aggregate_all_daily_summaries')
def aggregate_all_daily_summaries(self):
    """
    Periodic Celery Beat task aggregating daily analytics summaries for all users active today.
    """
    today = timezone.now().date()
    day_start = timezone.make_aware(datetime.datetime.combine(today, time.min))
    day_end = day_start + timezone.timedelta(days=1)
    active_user_ids = set(PracticeAttempt.objects.filter(
        created_at__gte=day_start, created_at__lt=day_end
    ).values_list('user_id', flat=True).distinct())
    active_user_ids.update(LearningActivity.objects.filter(
        occurred_at__gte=day_start, occurred_at__lt=day_end
    ).values_list('user_id', flat=True).distinct())
    active_user_ids.update(MockExamResultModel.objects.filter(
        created_at__gte=day_start, created_at__lt=day_end
    ).values_list('user_id', flat=True).distinct())

    enqueued = 0
    for uid in active_user_ids:
        async_aggregate_daily_summary.delay(user_id=str(uid), date_str=today.isoformat())
        enqueued += 1

    return {'status': 'completed', 'active_users_processed': enqueued, 'date': today.isoformat()}
