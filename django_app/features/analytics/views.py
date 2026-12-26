from datetime import datetime, time, timedelta
from rest_framework.exceptions import ValidationError
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer
from .services import AnalyticsService
from .skill_progress import RecordedSkillBandSerializer, record_skill_band, skill_progress_for
from . import store
from django_app.shared.events.bus import EventBus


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
        profile, _ = store.get_or_create_profile(user)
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

        recent_mock = store.get_recent_mock_exam(user)
        vocab_count = store.count_mastered_words(user)
        grammar_count = store.count_completed_grammar(user)
        weekly_time = store.learning_time_between(user, week_from, week_until)
        activity_by_day = store.daily_activity_for_year(
            user, year_from, next_year_from, user_tz, offset_minutes
        )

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
