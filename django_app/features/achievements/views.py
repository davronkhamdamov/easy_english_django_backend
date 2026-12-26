from rest_framework import permissions
from django_app.shared.graph_views import GraphModelViewSet
from .models import UserAchievementModel
from .serializers import UserAchievementSerializer


class AchievementViewSet(GraphModelViewSet):
    http_method_names = ['get', 'head', 'options']
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserAchievementSerializer
    queryset = UserAchievementModel.objects.all()
    graph_select_related = ('achievement',)

    def get_queryset(self):
        if not self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
                return UserAchievementModel.objects.none()
            return UserAchievementModel.objects.filter(user=self.request.user)
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return []
        return self.get_graph_repository().filter(
            user=self.request.user,
            order_by=self.get_graph_ordering(),
            select_related=self.graph_select_related,
        )
