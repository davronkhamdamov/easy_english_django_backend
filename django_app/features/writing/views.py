from rest_framework import viewsets, permissions
from .models import WritingPromptModel
from .serializers import WritingPromptSerializer


class WritingPromptViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = WritingPromptModel.objects.all()
    serializer_class = WritingPromptSerializer
