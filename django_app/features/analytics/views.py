from datetime import datetime
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import LearningEvent, AnalyticsDailySummary
from .serializers import LearningEventSerializer, AnalyticsDailySummarySerializer
from .services import AnalyticsService
from django_app.shared.events.bus import EventBus
from django_app.features.identity.models import StudentProfile
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.grammar.models import UserGrammarTopicProgress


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

    @action(detail=False, methods=['get'])
    def overview(self, request):
        user = request.user
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        
        recent_mock = MockExamResultModel.objects.filter(user=user).order_by('-created_at').first()
        vocab_count = VocabularyMastery.objects.filter(user=user, mastery_level__gte=3).count()
        grammar_count = UserGrammarTopicProgress.objects.filter(user=user, status='mastered').count()
        
        mock_band = recent_mock.overall_band if recent_mock else 6.0
        
        return Response({
            'predicted_overall_band': mock_band,
            'target_band': profile.target_overall_band,
            'daily_goal_minutes': profile.daily_goal_minutes,
            'mastered_words_count': vocab_count,
            'mastered_grammar_count': grammar_count,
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
