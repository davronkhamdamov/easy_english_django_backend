import uuid
import logging
from datetime import datetime
from django.db import transaction
from django.db.models import Avg, Count, Max, Sum
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from .models import LearningActivity, LearningEvent, AnalyticsDailySummary
from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer
from django_app.features.practice.models import PracticeAttempt
from django_app.features.assessment.models import MockExamResultModel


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
        defaults = {
            'activity_type': activity_type,
            'module_type': module_type,
            'duration_seconds': duration_seconds,
        }
        if client_event_id:
            activity, created = LearningActivity.objects.get_or_create(
                user=user, client_event_id=client_event_id, defaults=defaults
            )
        else:
            activity = LearningActivity.objects.create(user=user, **defaults)
            created = True
        if created:
            AnalyticsService.schedule_daily_summary(user.pk, timezone.localdate())
        return activity, created

    @classmethod
    def get_daily_summary(cls, user, date_val=None):
        if date_val is None:
            date_val = timezone.now().date()
        summary, created = AnalyticsDailySummary.objects.get_or_create(user=user, date=date_val)
        return summary

    @classmethod
    def get_weekly_summary(cls, user, week_start=None):
        if week_start is None:
            today = timezone.now().date()
            week_start = today - timezone.timedelta(days=today.weekday())
        
        week_end = week_start + timezone.timedelta(days=6)
        summaries = AnalyticsDailySummary.objects.filter(user=user, date__range=[week_start, week_end])
        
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
        qs = LearningEvent.objects.filter(user=user)
        if event_types:
            qs = qs.filter(event_type__in=event_types)
        events = qs[offset:offset+limit]
        return [LearningEventSerializer(e).data for e in events]

    @classmethod
    def compute_daily_summary(cls, user, date_val):
        summary = cls.get_daily_summary(user, date_val)
        start = timezone.make_aware(datetime.combine(date_val, datetime.min.time()))
        end = start + timezone.timedelta(days=1)
        attempts = PracticeAttempt.objects.filter(
            user=user, created_at__gte=start, created_at__lt=end
        )
        aggregates = attempts.aggregate(
            count=Count('id'), duration=Sum('time_spent_seconds'),
            accuracy=Avg('accuracy_rate'), best_band=Max('band_score'),
        )
        summary.total_practice_attempts = aggregates['count'] or 0
        summary.total_time_spent_seconds = (aggregates['duration'] or 0) + (
            LearningActivity.objects.filter(
                user=user, occurred_at__gte=start, occurred_at__lt=end
            ).aggregate(duration=Sum('duration_seconds'))['duration'] or 0
        ) + (
            MockExamResultModel.objects.filter(
                user=user, created_at__gte=start, created_at__lt=end
            ).aggregate(duration=Sum('time_taken_seconds'))['duration'] or 0
        )
        summary.modules_practiced = list(
            attempts.exclude(module_type='').values_list('module_type', flat=True).distinct()
        )
        summary.skills_practiced = list(
            attempts.exclude(skill='').values_list('skill', flat=True).distinct()
        )
        summary.average_accuracy_rate = round(aggregates['accuracy'] or 0.0, 1)
        summary.best_band_score = aggregates['best_band']
        activity_count = LearningActivity.objects.filter(
            user=user, occurred_at__gte=start, occurred_at__lt=end
        ).count()
        mock_exam_count = MockExamResultModel.objects.filter(
            user=user, created_at__gte=start, created_at__lt=end
        ).count()
        summary.events_count = summary.total_practice_attempts + activity_count + mock_exam_count
        summary.vocabulary_reviewed_count = LearningActivity.objects.filter(
            user=user, activity_type='review_completed', module_type='vocabulary',
            occurred_at__gte=start, occurred_at__lt=end,
        ).count()
        summary.save()
        return summary

