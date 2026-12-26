from django_app.shared.graph_views import GraphModelViewSet
from rest_framework import permissions
from .models import SpeakingPromptModel
from .serializers import SpeakingPromptSerializer


class SpeakingPromptViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = SpeakingPromptModel.objects.all()
    serializer_class = SpeakingPromptSerializer
