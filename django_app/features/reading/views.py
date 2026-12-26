from django_app.shared.permissions import GatewayAdminOrReadOnly
from django_app.shared.graph_views import GraphModelViewSet
from rest_framework import permissions
from .models import ReadingLessonModel
from .serializers import ReadingLessonSerializer


class ReadingLessonViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated, GatewayAdminOrReadOnly]
    queryset = ReadingLessonModel.objects.all()
    serializer_class = ReadingLessonSerializer
