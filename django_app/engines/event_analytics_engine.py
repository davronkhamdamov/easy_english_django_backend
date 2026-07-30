import uuid
from datetime import datetime, date
from django.db import models
from django.utils import timezone
from rest_framework import serializers, viewsets, status
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated

from django_app.models import User, PracticeAttempt

class LearningEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_events')
    event_type = models.CharField(max_length=100, db_index=True)
    module_type = models.CharField(max_length=50, blank=True)
    content_id = models.CharField(max_length=200, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'event_type']),
            models.Index(fields=['user', 'created_at']),
        ]

class AnalyticsDailySummary(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='analytics_summaries')
    date = models.DateField(db_index=True)
    total_practice_attempts = models.IntegerField(default=0)
    total_time_spent_seconds = models.IntegerField(default=0)
    modules_practiced = models.JSONField(default=list)
    skills_practiced = models.JSONField(default=list)
    average_accuracy_rate = models.FloatField(default=0.0)
    best_band_score = models.FloatField(null=True)
    events_count = models.IntegerField(default=0)
    vocabulary_reviewed_count = models.IntegerField(default=0)
    streak_count_snapshot = models.IntegerField(default=0)
    summary_data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        unique_together = ('user', 'date')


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


class EventBus:
    _handlers = {}

    @classmethod
    def register(cls, event_type, handler_fn):
        if event_type not in cls._handlers:
            cls._handlers[event_type] = []
        cls._handlers[event_type].append(handler_fn)

    @classmethod
    def publish(cls, event_type, user, payload=None, module_type='', content_id=''):
        payload = payload or {}
        event = LearningEvent.objects.create(
            user=user,
            event_type=event_type,
            module_type=module_type,
            content_id=content_id,
            payload=payload
        )
        handlers = cls.get_handlers(event_type)
        for handler in handlers:
            try:
                handler(event)
            except Exception as e:
                print(f"Error in EventBus handler for {event_type}: {e}")
        return event

    @classmethod
    def get_handlers(cls, event_type):
        return cls._handlers.get(event_type, [])

# Default Handlers
def on_practice_completed(event):
    AnalyticsService.compute_daily_summary(event.user, event.created_at.date())

def on_vocabulary_reviewed(event):
    summary = AnalyticsService.get_daily_summary(event.user, event.created_at.date())
    summary.vocabulary_reviewed_count += 1
    summary.save()

def on_badge_earned(event):
    pass 

def on_streak_updated(event):
    summary = AnalyticsService.get_daily_summary(event.user, event.created_at.date())
    summary.streak_count_snapshot = event.payload.get('streak_count', summary.streak_count_snapshot)
    summary.save()

EventBus.register('practice_completed', on_practice_completed)
EventBus.register('vocabulary_reviewed', on_vocabulary_reviewed)
EventBus.register('badge_earned', on_badge_earned)
EventBus.register('streak_updated', on_streak_updated)


class LearningEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = LearningEvent
        fields = '__all__'

class AnalyticsDailySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalyticsDailySummary
        fields = '__all__'

class EventAnalyticsViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    basename = 'analytics'

    @action(detail=False, methods=['GET'])
    def events(self, request):
        event_types = request.query_params.getlist('event_type')
        limit = int(request.query_params.get('limit', 50))
        offset = int(request.query_params.get('offset', 0))
        events = AnalyticsService.get_event_feed(request.user, event_types, limit, offset)
        return Response({'events': events})

    @action(detail=False, methods=['GET'])
    def daily(self, request):
        date_str = request.query_params.get('date')
        if date_str:
            date_val = datetime.strptime(date_str, '%Y-%m-%d').date()
        else:
            date_val = timezone.now().date()
            
        summary = AnalyticsService.get_daily_summary(request.user, date_val)
        return Response(AnalyticsDailySummarySerializer(summary).data)

    @action(detail=False, methods=['GET'])
    def weekly(self, request):
        week_start_str = request.query_params.get('week_start')
        if week_start_str:
            week_start = datetime.strptime(week_start_str, '%Y-%m-%d').date()
        else:
            week_start = None
            
        weekly_data = AnalyticsService.get_weekly_summary(request.user, week_start)
        return Response(weekly_data)

    @action(detail=False, methods=['POST'])
    def publish(self, request):
        event_type = request.data.get('event_type')
        module_type = request.data.get('module_type', '')
        content_id = request.data.get('content_id', '')
        payload = request.data.get('payload', {})
        
        if not event_type:
            return Response({'error': 'event_type is required'}, status=status.HTTP_400_BAD_REQUEST)
            
        event = EventBus.publish(
            event_type=event_type,
            user=request.user,
            payload=payload,
            module_type=module_type,
            content_id=content_id
        )
        return Response(LearningEventSerializer(event).data, status=status.HTTP_201_CREATED)
