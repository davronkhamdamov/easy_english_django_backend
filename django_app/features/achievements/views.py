from rest_framework import viewsets, permissions
from .models import UserAchievementModel
from .serializers import UserAchievementSerializer


class AchievementViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserAchievementSerializer

    def get_queryset(self):
        return UserAchievementModel.objects.filter(user=self.request.user)
