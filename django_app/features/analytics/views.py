from datetime import datetime, time, timedelta, timezone as datetime_timezone
from django.db import connection
from django.db.models import Count, DateTimeField, ExpressionWrapper, F, Sum
from django.db.models.functions import TruncDate
from rest_framework.exceptions import ValidationError
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import LearningActivity, LearningEvent, AnalyticsDailySummary
from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer
from .services import AnalyticsService
from .skill_progress import RecordedSkillBandSerializer, record_skill_band, skill_progress_for
from django_app.shared.events.bus import EventBus
from django_app.features.identity.models import StudentProfile
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.grammar.models import UserGrammarTopicProgress
from django_app.features.practice.models import PracticeAttempt


class EventAnalyticsViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]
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


class DashboardAnalyticsViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['post'], url_path='skill-band')
    def skill_band(self, request):
        serializer = RecordedSkillBandSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        record_skill_band(request.user, **serializer.validated_data)
        return Response(skill_progress_for(request.user), status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def overview(self, request):
        user = request.user
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        try:
            offset_minutes = int(request.query_params.get('timezone_offset_minutes', '0'))
        except (TypeError, ValueError):
            raise ValidationError({'timezone_offset_minutes': 'Must be an integer offset in minutes.'})
        if not -840 <= offset_minutes <= 840:
            raise ValidationError({'timezone_offset_minutes': 'Must be between -840 and 840.'})
        user_tz = timezone.get_fixed_timezone(offset_minutes)
        today = timezone.localtime(timezone.now(), user_tz).date()
        week_start = today - timedelta(days=today.weekday())
        year_start = today.replace(month=1, day=1)
        next_year = year_start.replace(year=year_start.year + 1)
        week_from = timezone.make_aware(datetime.combine(week_start, time.min), user_tz)
        week_until = week_from + timedelta(days=7)
        year_from = timezone.make_aware(datetime.combine(year_start, time.min), user_tz)
        next_year_from = timezone.make_aware(datetime.combine(next_year, time.min), user_tz)

        recent_mock = MockExamResultModel.objects.filter(user=user).order_by('-created_at').first()
        vocab_count = VocabularyMastery.objects.filter(
            user=user, mastery_level__gte=3
        ).values('word_item_id').distinct().count()
        grammar_count = UserGrammarTopicProgress.objects.filter(
            user=user, status__in=['mastered', 'completed']
        ).count()

        week_attempts = PracticeAttempt.objects.filter(user=user, created_at__gte=week_from, created_at__lt=week_until)
        week_activities = LearningActivity.objects.filter(user=user, occurred_at__gte=week_from, occurred_at__lt=week_until)
        week_mock_exams = MockExamResultModel.objects.filter(user=user, created_at__gte=week_from, created_at__lt=week_until)
        weekly_time = (week_attempts.aggregate(total=Sum('time_spent_seconds'))['total'] or 0) + (
            week_activities.aggregate(total=Sum('duration_seconds'))['total'] or 0
        ) + (week_mock_exams.aggregate(total=Sum('time_taken_seconds'))['total'] or 0)

        activity_by_day = {}
        attempt_days = PracticeAttempt.objects.filter(
            user=user, created_at__gte=year_from, created_at__lt=next_year_from
        )
        other_days = LearningActivity.objects.filter(
            user=user, occurred_at__gte=year_from, occurred_at__lt=next_year_from
        )
        exam_days = MockExamResultModel.objects.filter(
            user=user, created_at__gte=year_from, created_at__lt=next_year_from
        )

        def accumulate_days(queryset, date_field, duration_field):
            if connection.vendor == 'sqlite':
                # SQLite's timezone UDF cannot resolve Django's fixed-offset names.
                for occurred_at, duration in queryset.values_list(date_field, duration_field):
                    local_day = timezone.localtime(occurred_at, user_tz).date().isoformat()
                    current = activity_by_day.setdefault(
                        local_day, {'duration_seconds': 0, 'activity_count': 0}
                    )
                    current['duration_seconds'] += duration or 0
                    current['activity_count'] += 1
                return
            # PostgreSQL rejects Django's fixed-offset timezone names (e.g. +0500)
            # in AT TIME ZONE. Shift the timestamp by the requested offset first,
            # then truncate in UTC, which PostgreSQL accepts consistently.
            local_timestamp = ExpressionWrapper(
                F(date_field) + timedelta(minutes=offset_minutes),
                output_field=DateTimeField(),
            )
            rows = queryset.annotate(
                local_timestamp=local_timestamp,
            ).annotate(
                day=TruncDate('local_timestamp', tzinfo=datetime_timezone.utc)
            ).values('day').annotate(
                duration=Sum(duration_field), count=Count('id')
            )
            for row in rows:
                key = row['day'].isoformat()
                current = activity_by_day.setdefault(
                    key, {'duration_seconds': 0, 'activity_count': 0}
                )
                current['duration_seconds'] += row['duration'] or 0
                current['activity_count'] += row['count']

        accumulate_days(attempt_days, 'created_at', 'time_spent_seconds')
        accumulate_days(other_days, 'occurred_at', 'duration_seconds')
        accumulate_days(exam_days, 'created_at', 'time_taken_seconds')
        
        mock_band = recent_mock.overall_band if recent_mock else 6.0
        
        return Response({
            'predicted_overall_band': mock_band,
            'target_band': profile.target_overall_band,
            'daily_goal_minutes': profile.daily_goal_minutes,
            'mastered_words_count': vocab_count,
            'mastered_grammar_count': grammar_count,
            'learning_time_week_seconds': weekly_time,
            'activity_year': today.year,
            'skill_progress': skill_progress_for(user),
            'daily_activity': [
                {'date': day, **values} for day, values in sorted(activity_by_day.items())
            ],
            'skill_pyramid': {
                'reading': round(recent_mock.reading_band, 1) if recent_mock else 6.5,
                'listening': round(recent_mock.listening_band, 1) if recent_mock else 6.5,
                'writing': round(recent_mock.writing_band, 1) if recent_mock else 6.0,
                'speaking': round(recent_mock.speaking_band, 1) if recent_mock else 6.0,
            },
            'weakness_summary': [
                'Task 2 Complex Grammatical Range',
                'Listening Section 3 Academic Multiple Choice',
                'Advanced Vocabulary Synonyms in Context'
            ]
        })
