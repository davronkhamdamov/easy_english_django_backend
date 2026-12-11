from django_app.shared.permissions import GatewayAdminOrReadOnly
from rest_framework import viewsets, permissions
from .models import PodcastLessonModel
from .serializers import PodcastLessonSerializer


class PodcastLessonViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated, GatewayAdminOrReadOnly]
    queryset = PodcastLessonModel.objects.all()
    serializer_class = PodcastLessonSerializer
