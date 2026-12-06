from rest_framework import viewsets, permissions, serializers, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django_app.shared.ai.exceptions import AIEngineError

from .models import SentenceBuilderSubmissionModel
from .serializers import FreeSentenceSerializer, SentenceBuilderSubmissionSerializer
from .services import check_free_sentence, select_sentence_word, sentence_prompt


class SentenceBuilderViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = SentenceBuilderSubmissionSerializer

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    @action(detail=False, methods=['post'], url_path='free-check')
    def free_check(self, request):
        serializer = FreeSentenceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            return Response(check_free_sentence(serializer.validated_data['sentence']))
        except AIEngineError:
            return Response(
                {'detail': 'Sentence checking is temporarily unavailable.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return SentenceBuilderSubmissionModel.objects.none()
        return SentenceBuilderSubmissionModel.objects.filter(user=self.request.user).order_by('-created_at')


    @action(detail=False, methods=['get'])
    def prompt(self, request):
        """
        Gets a target vocabulary prompt for Sentence Builder.
        """
        after_word_id = request.query_params.get('after_word_id')
        if after_word_id is not None:
            after_word_id = serializers.UUIDField().run_validation(after_word_id)
        word = select_sentence_word(after_word_id=after_word_id)
        if not word:
            return Response({'detail': 'No word items found'}, status=status.HTTP_404_NOT_FOUND)
        return Response(sentence_prompt(word))
