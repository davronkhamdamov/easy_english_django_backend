from rest_framework import viewsets, permissions
from .models import PodcastLessonModel
from .serializers import PodcastLessonSerializer


class PodcastLessonViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = PodcastLessonModel.objects.all()
    serializer_class = PodcastLessonSerializer
