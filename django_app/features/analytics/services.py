from django.utils import timezone
from .models import LearningEvent, AnalyticsDailySummary
from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer
from django_app.features.practice.models import PracticeAttempt
from django_app.shared.events.bus import EventBus


class AnalyticsService:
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
        
        attempts = PracticeAttempt.objects.filter(user=user, created_at__date=date_val)
        summary.total_practice_attempts = attempts.count()
        summary.total_time_spent_seconds = sum(a.time_spent_seconds for a in attempts)
        
        modules = set(a.module_type for a in attempts if a.module_type)
        summary.modules_practiced = list(modules)
        
        skills = set(a.skill for a in attempts if a.skill)
        summary.skills_practiced = list(skills)
        
        if attempts:
            summary.average_accuracy_rate = sum(a.accuracy_rate for a in attempts) / len(attempts)
            band_scores = [a.band_score for a in attempts if a.band_score is not None]
            if band_scores:
                summary.best_band_score = max(band_scores)
                
        events_count = LearningEvent.objects.filter(user=user, created_at__date=date_val).count()
        summary.events_count = events_count
        
        summary.save()
        return summary


# Default EventBus Handlers
def on_practice_completed(event):
    AnalyticsService.compute_daily_summary(event.user, event.created_at.date())

def on_vocabulary_reviewed(event):
    summary = AnalyticsService.get_daily_summary(event.user, event.created_at.date())
    summary.vocabulary_reviewed_count += 1
    summary.save()

def on_badge_earned(event):
    pass 

EventBus.register('practice_completed', on_practice_completed)
EventBus.register('vocabulary_reviewed', on_vocabulary_reviewed)
EventBus.register('badge_earned', on_badge_earned)
