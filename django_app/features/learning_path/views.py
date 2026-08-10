from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .services import LearningPathEngine
from .serializers import LearningPathTodaySerializer


class LearningPathViewSet(viewsets.ViewSet):
    """
    Learning Path Engine endpoint generating personalized Today & Tomorrow daily study plans.
    URL: /api/v1/learning_path/today
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'])
    def today(self, request):
        plans = LearningPathEngine.generate_plans(request.user)
        return Response(plans, status=status.HTTP_200_OK)
