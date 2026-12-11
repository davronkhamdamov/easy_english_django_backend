from django_app.shared.permissions import GatewayAdminOrReadOnly
from rest_framework import viewsets, permissions
from .models import ReadingLessonModel
from .serializers import ReadingLessonSerializer


class ReadingLessonViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated, GatewayAdminOrReadOnly]
    queryset = ReadingLessonModel.objects.all()
    serializer_class = ReadingLessonSerializer
