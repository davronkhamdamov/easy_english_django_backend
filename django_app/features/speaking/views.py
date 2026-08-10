from rest_framework import viewsets, permissions
from .models import SpeakingPromptModel
from .serializers import SpeakingPromptSerializer


class SpeakingPromptViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = SpeakingPromptModel.objects.all()
    serializer_class = SpeakingPromptSerializer
