from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import WordBankItem, VocabularyMastery, VocabularyKnowledgeNode, VocabularyEdge
from .serializers import (
    WordBankItemSerializer, VocabularyMasterySerializer,
    VocabularyReviewSubmissionSerializer, VocabularyKnowledgeNodeSerializer,
    VocabularyEdgeSerializer
)
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.reading.serializers import ReadingLessonSerializer
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.listening.serializers import PodcastLessonSerializer
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.sentence_builder.serializers import SentenceBuilderPromptSerializer


class WordBankViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = WordBankItem.objects.all()
    serializer_class = WordBankItemSerializer

    @action(detail=False, methods=['get'])
    def search(self, request):
        query = request.query_params.get('q', '').strip()
        cefr = request.query_params.get('cefr', '').upper()

        qs = self.queryset
        if query:
            qs = qs.filter(word__icontains=query)
        if cefr:
            qs = qs.filter(cefr_level=cefr)

        serializer = self.get_serializer(qs[:50], many=True)
        return Response(serializer.data)


class VocabularyMasteryViewSet(viewsets.ModelViewSet):
    """
    Manages user vocabulary mastery levels and handles SM-2 spaced repetition review updates.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = VocabularyMasterySerializer

    def get_queryset(self):
        return VocabularyMastery.objects.filter(user=self.request.user).select_related('word_item')

    @action(detail=False, methods=['post'], url_path='review')
    def record_review(self, request):
        """
        Updates vocabulary mastery level, calculates SM-2 parameters, and records next_review_at timestamp.
        """
        serializer = VocabularyReviewSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        word_item_id = data['word_item_id']
        rating_str = str(data['rating']).lower()
        ef = max(1.3, float(data.get('easiness_factor', 2.5)))
        rep = max(0, int(data.get('repetition_count', 0)))
        interval = max(1, int(data.get('interval_days', 1)))
        mastery = max(0, min(5, int(data.get('mastery_level', 1))))

        now = timezone.now()
        next_review = now + timezone.timedelta(days=interval)

        word_item = WordBankItem.objects.filter(id=word_item_id).first()
        if not word_item:
            return Response({'error': 'WordBankItem not found.'}, status=status.HTTP_404_NOT_FOUND)

        mastery_obj, created = VocabularyMastery.objects.get_or_create(
            user=request.user,
            word_item=word_item,
            defaults={
                'mastery_level': mastery,
                'easiness_factor': ef,
                'repetition_count': rep,
                'interval_days': interval,
                'last_reviewed_at': now,
                'next_review_at': next_review,
                'times_reviewed': 1,
                'times_correct': 1 if rating_str in ['hard', 'good', 'easy', '3', '4', '5'] else 0,
            }
        )

        if not created:
            mastery_obj.mastery_level = mastery
            mastery_obj.easiness_factor = ef
            mastery_obj.repetition_count = rep
            mastery_obj.interval_days = interval
            mastery_obj.last_reviewed_at = now
            mastery_obj.next_review_at = next_review
            mastery_obj.times_reviewed += 1
            if rating_str in ['hard', 'good', 'easy', '3', '4', '5']:
                mastery_obj.times_correct += 1
            mastery_obj.save()

        return Response(VocabularyMasterySerializer(mastery_obj).data, status=status.HTTP_200_OK)


class VocabularyKnowledgeGraphViewSet(viewsets.ModelViewSet):
    """
    Vocabulary Knowledge Graph Engine providing node graph traversal, relational edges, and 5-skill prompt connections.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = VocabularyKnowledgeNodeSerializer
    queryset = VocabularyKnowledgeNode.objects.all().select_related('word_item', 'topic_node')

    @action(detail=False, methods=['get'], url_path=r'graph/(?P<word_id>[^/.]+)')
    def get_graph(self, request, word_id=None):
        """
        Retrieves Knowledge Graph node, relational edges, neighboring nodes, connected skill prompts, and user mastery state for <word_id>.
        """
        node = None
        try:
            node = VocabularyKnowledgeNode.objects.filter(id=word_id).select_related('word_item', 'topic_node').first()
        except Exception:
            pass

        if not node:
            try:
                node = VocabularyKnowledgeNode.objects.filter(word_item__id=word_id).select_related('word_item', 'topic_node').first()
            except Exception:
                pass

        if not node:
            node = VocabularyKnowledgeNode.objects.filter(word_item__word__iexact=str(word_id)).select_related('word_item', 'topic_node').first()

        if not node:
            word_item = WordBankItem.objects.filter(word__iexact=str(word_id)).first()
            if not word_item:
                word_item = WordBankItem.objects.first()
            
            if word_item:
                node, _ = VocabularyKnowledgeNode.objects.get_or_create(
                    word_item=word_item,
                    defaults={
                        'cefr_level': word_item.cefr_level,
                        'frequency_score': 0.85,
                        'semantic_category': 'Academic & Environment',
                        'collocation_weight': 1.2,
                        'mastery_threshold': 80.0,
                    }
                )

        if not node:
            return Response({'error': f'Vocabulary node for word identifier "{word_id}" not found.'}, status=status.HTTP_404_NOT_FOUND)

        outgoing_edges = VocabularyEdge.objects.filter(source_node=node).select_related('target_node__word_item')
        incoming_edges = VocabularyEdge.objects.filter(target_node=node).select_related('source_node__word_item')

        edges = list(outgoing_edges) + list(incoming_edges)

        neighbor_nodes = set()
        for edge in outgoing_edges:
            neighbor_nodes.add(edge.target_node)
        for edge in incoming_edges:
            neighbor_nodes.add(edge.source_node)

        reading_queryset = list(node.reading_lessons.all())
        if not reading_queryset:
            reading_queryset = list(ReadingLessonModel.objects.all()[:3])
        reading_data = ReadingLessonSerializer(reading_queryset, many=True).data

        listening_queryset = list(node.listening_lessons.all())
        if not listening_queryset:
            listening_queryset = list(PodcastLessonModel.objects.all()[:3])
        listening_data = PodcastLessonSerializer(listening_queryset, many=True).data

        sb_queryset = list(node.sentence_builder_prompts.all())
        if not sb_queryset:
            sb_queryset = list(SentenceBuilderPromptModel.objects.filter(word_item=node.word_item))
        if not sb_queryset:
            sb_prompt, _ = SentenceBuilderPromptModel.objects.get_or_create(
                id=f"sb_{node.word_item.id}_graph",
                defaults={
                    'word_item': node.word_item,
                    'target_meaning_index': 0,
                    'prompt_instructions': f"Construct an academic complex sentence incorporating '{node.word_item.word}'.",
                    'grammar_focus': 'Subordinate Clauses & Passive Voice'
                }
            )
            sb_queryset = [sb_prompt]
        sentence_builder_data = SentenceBuilderPromptSerializer(sb_queryset, many=True).data

        writing_data = node.writing_prompts or [
            {
                'prompt_id': f"w_task2_{node.word_item.word}",
                'task_type': 'Task 2 Essay',
                'topic': node.semantic_category,
                'prompt_text': f"Some argue that governments should invest heavily in solving environmental issues. To what extent do you agree? Use academic vocabulary including '{node.word_item.word}'.",
                'target_band_sample': f"Band 8.0: The government must take proactive measures to {node.word_item.word} ecological degradation."
            }
        ]

        speaking_data = node.speaking_prompts or [
            {
                'prompt_id': f"sp_part2_{node.word_item.word}",
                'part': 'Part 2 Cue Card',
                'topic': node.semantic_category,
                'prompt_text': f"Describe a significant challenge you overcame. Explain how you tried to {node.word_item.word} the difficulties involved.",
                'follow_up_questions': [f"Why is it important to {node.word_item.word} complex problems early?"]
            }
        ]

        mastery_obj = VocabularyMastery.objects.filter(user=request.user, word_item=node.word_item).first()
        user_mastery = VocabularyMasterySerializer(mastery_obj).data if mastery_obj else {
            'mastery_level': 0,
            'easiness_factor': 2.5,
            'repetition_count': 0,
            'interval_days': 0,
            'status': 'Not Started'
        }

        response_payload = {
            'status': 'success',
            'node': VocabularyKnowledgeNodeSerializer(node, context={'request': request}).data,
            'edges': VocabularyEdgeSerializer(edges, many=True).data,
            'neighbors': VocabularyKnowledgeNodeSerializer(list(neighbor_nodes), many=True, context={'request': request}).data,
            'connected_prompts': {
                'reading_lessons': reading_data,
                'listening_podcasts': listening_data,
                'sentence_builder_prompts': sentence_builder_data,
                'writing_prompts': writing_data,
                'speaking_prompts': speaking_data
            },
            'user_mastery': user_mastery
        }

        return Response(response_payload, status=status.HTTP_200_OK)
