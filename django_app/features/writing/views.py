from django_app.shared.graph_views import GraphModelViewSet
from rest_framework import permissions
from .models import WritingPromptModel
from .serializers import WritingPromptSerializer


class WritingPromptViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = WritingPromptModel.objects.all()
    serializer_class = WritingPromptSerializer
