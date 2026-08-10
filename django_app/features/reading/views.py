from rest_framework import viewsets, permissions
from .models import ReadingLessonModel
from .serializers import ReadingLessonSerializer


class ReadingLessonViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = ReadingLessonModel.objects.all()
    serializer_class = ReadingLessonSerializer
