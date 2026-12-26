from django_app.shared.permissions import GatewayAdminOrReadOnly
from django_app.shared.graph_views import GraphModelViewSet
from rest_framework import permissions
from .models import PodcastLessonModel
from .serializers import PodcastLessonSerializer


class PodcastLessonViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated, GatewayAdminOrReadOnly]
    queryset = PodcastLessonModel.objects.all()
    serializer_class = PodcastLessonSerializer
