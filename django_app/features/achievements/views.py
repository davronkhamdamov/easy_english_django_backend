from rest_framework import viewsets, permissions
from .models import UserAchievementModel
from .serializers import UserAchievementSerializer


class AchievementViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserAchievementSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return UserAchievementModel.objects.none()
        return UserAchievementModel.objects.filter(user=self.request.user)

