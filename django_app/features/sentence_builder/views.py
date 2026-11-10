from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .models import SentenceBuilderPromptModel, SentenceBuilderSubmissionModel
from .serializers import SentenceBuilderPromptSerializer, SentenceBuilderSubmissionSerializer
from django_app.features.vocabulary.models import WordBankItem


class SentenceBuilderViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SentenceBuilderSubmissionSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return SentenceBuilderSubmissionModel.objects.none()
        return SentenceBuilderSubmissionModel.objects.filter(user=self.request.user).order_by('-created_at')


    @action(detail=False, methods=['get'])
    def prompt(self, request):
        """
        Gets a target vocabulary prompt for Sentence Builder.
        """
        word = WordBankItem.objects.first()
        if not word:
            return Response({'detail': 'No word items found'}, status=status.HTTP_404_NOT_FOUND)
        
        prompt_obj, _ = SentenceBuilderPromptModel.objects.get_or_create(
            id=f"sb_{word.id}_0",
            defaults={
                'word_item': word,
                'target_meaning_index': 0,
                'prompt_instructions': f"Construct a formal academic sentence using the target word '{word.word}'.",
                'grammar_focus': 'Complex Sentences & Passive Voice'
            }
        )
        return Response(SentenceBuilderPromptSerializer(prompt_obj).data)
