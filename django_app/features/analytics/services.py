import uuid
import logging
from datetime import datetime
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from . import store
from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer


class AnalyticsService:
    @staticmethod
    def schedule_daily_summary(user_id, date_val):
        """Queue summary refresh after the source transaction commits."""
        def enqueue():
            try:
                from django_app.tasks.analytics_tasks import async_aggregate_daily_summary
                async_aggregate_daily_summary.delay(
                    user_id=str(user_id), date_str=date_val.isoformat()
                )
            except Exception:
                logging.getLogger(__name__).exception(
                    'Could not queue analytics summary refresh'
                )

        transaction.on_commit(enqueue, robust=True)

    @staticmethod
    def record_completed_activity(user, activity_type, module_type, duration_seconds=0, client_event_id=None):
        """Persist a completed activity once when the client supplies an idempotency UUID."""
        if client_event_id:
            try:
                client_event_id = uuid.UUID(str(client_event_id))
            except (ValueError, TypeError, AttributeError):
                raise ValidationError({'Idempotency-Key': 'Must be a UUID.'})
        try:
            duration_seconds = int(duration_seconds or 0)
        except (TypeError, ValueError):
            raise ValidationError({'time_spent_seconds': 'Must be a whole number of seconds.'})
        if not 0 <= duration_seconds <= 86400:
            raise ValidationError({'time_spent_seconds': 'Must be between 0 and 86400 seconds.'})
        activity, created = store.get_or_create_activity(
            user,
            activity_type=activity_type,
            module_type=module_type,
            duration_seconds=duration_seconds,
            client_event_id=client_event_id,
        )
        if created:
            AnalyticsService.schedule_daily_summary(user.pk, timezone.localdate())
        return activity, created

    @classmethod
    def get_daily_summary(cls, user, date_val=None):
        if date_val is None:
            date_val = timezone.now().date()
        summary, created = store.get_or_create_daily_summary(user, date_val)
        return summary

    @classmethod
    def get_weekly_summary(cls, user, week_start=None):
        if week_start is None:
            today = timezone.now().date()
            week_start = today - timezone.timedelta(days=today.weekday())

        week_end = week_start + timezone.timedelta(days=6)
        summaries = store.list_weekly_summaries(user, week_start, week_end)

        weekly_data = {
            'total_practice_attempts': sum(s.total_practice_attempts for s in summaries),
            'total_time_spent_seconds': sum(s.total_time_spent_seconds for s in summaries),
            'average_accuracy_rate': sum(s.average_accuracy_rate for s in summaries) / len(summaries) if summaries else 0.0,
            'events_count': sum(s.events_count for s in summaries),
            'vocabulary_reviewed_count': sum(s.vocabulary_reviewed_count for s in summaries),
            'summaries': [AnalyticsDailySummarySerializer(s).data for s in summaries]
        }
        return weekly_data

    @classmethod
    def get_event_feed(cls, user, event_types=None, limit=50, offset=0):
        events = store.list_event_feed(user, event_types, limit, offset)
        return [LearningEventSerializer(e).data for e in events]

    @classmethod
    def compute_daily_summary(cls, user, date_val):
        summary = cls.get_daily_summary(user, date_val)
        start = timezone.make_aware(datetime.combine(date_val, datetime.min.time()))
        end = start + timezone.timedelta(days=1)
        metrics = store.build_daily_summary_metrics(user, start, end)
        summary.total_practice_attempts = metrics['total_practice_attempts']
        summary.total_time_spent_seconds = (
            metrics['attempt_duration'] + metrics['activity_duration'] + metrics['mock_duration']
        )
        summary.modules_practiced = metrics['modules_practiced']
        summary.skills_practiced = metrics['skills_practiced']
        summary.average_accuracy_rate = round(metrics['accuracy'] or 0.0, 1)
        summary.best_band_score = metrics['best_band']
        summary.events_count = (
            summary.total_practice_attempts + metrics['activity_count'] + metrics['mock_exam_count']
        )
        summary.vocabulary_reviewed_count = metrics['vocabulary_reviewed_count']
        store.save_daily_summary(summary)
        return summary
