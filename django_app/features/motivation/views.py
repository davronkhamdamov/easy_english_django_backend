from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .services import AchievementMotivationEngine
from django_app.features.identity.models import StudentProfile


class AchievementMotivationViewSet(viewsets.ViewSet):
    """
    Achievement & Motivation Engine handling milestone badges and encouraging messages.
    URL: /api/v1/motivation/overview
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'])
    def overview(self, request):
        streak_info = AchievementMotivationEngine.process_streak_and_freeze(request.user)
        badges_info = AchievementMotivationEngine.evaluate_milestones(request.user)
        cards = AchievementMotivationEngine.generate_encouraging_messages(request.user, streak_info, badges_info)

        return Response({
            'streak_info': streak_info,
            'unlocked_badges': badges_info['unlocked_badges'],
            'locked_badges': badges_info['locked_badges'],
            'motivational_cards': cards,
        }, status=status.HTTP_200_OK)
