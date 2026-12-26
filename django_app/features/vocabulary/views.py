import uuid
from django.http import Http404
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone
from django.db import transaction
from django.db.models import OuterRef, Subquery
from rest_framework.exceptions import ValidationError

from django_app.shared.graph_views import GraphModelViewSet
from .models import WordBankItem, VocabularyMastery, VocabularyKnowledgeNode, VocabularyEdge
from .serializers import (
    WordBankItemSerializer, VocabularyMasterySerializer,
    VocabularyReviewSubmissionSerializer, VocabularyKnowledgeNodeSerializer,
    VocabularyEdgeSerializer, GraphVocabularyKnowledgeNodeSerializer,
)
from . import store
from django_app.features.analytics.services import AnalyticsService
from django_app.features.chatgpt_practice.services import vocabulary_histories
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.reading.serializers import ReadingLessonSerializer
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.listening.serializers import PodcastLessonSerializer
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.sentence_builder.serializers import SentenceBuilderPromptSerializer


class WordBankViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    queryset = WordBankItem.objects.all()
    serializer_class = WordBankItemSerializer

    http_method_names = ['get', 'post', 'delete', 'head', 'options']

    def get_queryset(self):
        if not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return self.queryset.none()
        if self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False):
                return []
            return store.list_saved_words(self.request.user)
        mastery = VocabularyMastery.objects.filter(
            user=self.request.user, word_item=OuterRef('pk'), meaning_index=0,
        )
        fields = ['mastery_level', 'interval_days', 'easiness_factor',
                  'repetition_count', 'last_reviewed_at', 'next_review_at']
        return WordBankItem.visible_to(self.request.user).filter(
            vocabularymastery__user=self.request.user,
            vocabularymastery__meaning_index=0,
        ).annotate(**{
            f'personal_{field}': Subquery(mastery.values(field)[:1])
            for field in fields
        }).order_by('word', 'id')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        item, _ = store.saved_word_for_user(self.request.user, lookup)
        if item is None:
            raise Http404
        self.check_object_permissions(self.request, item)
        return item

    def _word_data(self, item):
        if self.graph_enabled():
            saved, _ = store.saved_word_for_user(self.request.user, item.pk)
            return self.get_serializer(saved or item).data
        return self.get_serializer(self.get_queryset().get(pk=item.pk)).data

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        """
        Create or save a vocabulary flashcard item in the Word Bank.
        Handles mobile app payload structure (e.g. definition, example, id).
        """
        data = request.data.copy() if hasattr(request.data, 'copy') else dict(request.data)

        # 1. Clean and normalize headword
        raw_word = str(data.get('word', '')).strip()
        if not raw_word or len(raw_word) > 100:
            return Response({'error': 'Provide a word of 1 to 100 characters.'}, status=status.HTTP_400_BAD_REQUEST)

        if self.graph_enabled():
            try:
                item_id = uuid.UUID(str(data.get('id')))
            except (TypeError, ValueError):
                item_id = None
            meanings = data.get('meanings')
            if not isinstance(meanings, list) or not meanings:
                forms = data.get('grammatical_forms')
                part_of_speech = forms[0] if isinstance(forms, list) and forms else ''
                meanings = [{'definition': str(data['definition']), 'part_of_speech': part_of_speech}] if data.get('definition') else []
            examples = data.get('examples')
            if not isinstance(examples, list) or not examples:
                examples = [str(data['example'])] if data.get('example') else []
            item, _mastery = store.save_word(
                request.user,
                raw_word=raw_word,
                item_id=item_id,
                meanings=meanings,
                examples=examples,
                data=data,
            )
            return Response(self.get_serializer(item).data, status=status.HTTP_201_CREATED)

        visible = WordBankItem.visible_to(request.user).filter(word__iexact=raw_word)
        try:
            item_id = uuid.UUID(str(data.get('id')))
        except (TypeError, ValueError):
            item_id = None

        meanings = data.get('meanings')
        if not isinstance(meanings, list) or not meanings:
            forms = data.get('grammatical_forms')
            part_of_speech = forms[0] if isinstance(forms, list) and forms else ''
            meanings = [{'definition': str(data['definition']), 'part_of_speech': part_of_speech}] if data.get('definition') else []
        examples = data.get('examples')
        if not isinstance(examples, list) or not examples:
            examples = [str(data['example'])] if data.get('example') else []

        curated = visible.filter(owner__isnull=True)
        item = curated.filter(pk=item_id).first() if item_id else None
        if item is not None:
            definitions = [meaning.get('definition') for meaning in item.meanings if isinstance(meaning, dict)]
            if any(not isinstance(meaning, dict) or meaning.get('definition') not in definitions for meaning in meanings):
                item = None
            elif any(example not in item.examples for example in examples):
                item = None

        if item is None and not (meanings or examples):
            item = visible.filter(owner=request.user).first() or curated.first()
        if item is None:
            fields = {
                key: data[key] for key in (
                    'collocations', 'synonyms', 'antonyms', 'grammatical_forms', 'idioms', 'phrasal_verbs',
                ) if isinstance(data.get(key), list)
            }
            item, created = WordBankItem.objects.select_for_update().get_or_create(
                owner=request.user,
                word__iexact=raw_word,
                defaults={
                    **fields,
                    'word': raw_word,
                    'phonetic': data.get('phonetic') or data.get('ipa_pronunciation') or '',
                    'cefr_level': data.get('cefr_level') or 'B2',
                    'meanings': meanings,
                    'examples': examples,
                    'audio_url': data.get('audio_url') or None,
                },
            )
            if not created:
                new_meanings = [meaning for meaning in meanings if meaning not in item.meanings]
                new_examples = [example for example in examples if example not in item.examples]
                if new_meanings or new_examples:
                    item.meanings.extend(new_meanings)
                    item.examples.extend(new_examples)
                    item.save(update_fields=['meanings', 'examples'])

        VocabularyMastery.objects.get_or_create(user=request.user, word_item=item, meaning_index=0)
        return Response(self._word_data(item), status=status.HTTP_201_CREATED)

    def destroy(self, request, *args, **kwargs):
        if self.graph_enabled():
            item = self.get_object()
            store.delete_saved_word(request.user, item)
            return Response(status=status.HTTP_204_NO_CONTENT)
        item = self.get_object()
        VocabularyMastery.objects.filter(user=request.user, word_item=item).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=['get'])
    def due(self, request):
        """
        Returns cards due for SM-2 Spaced Repetition review.
        """
        if self.graph_enabled():
            items = store.list_saved_words(request.user, due_before=timezone.now())
            cards = self.get_serializer(items, many=True).data
            histories = store.vocabulary_histories_graph(request.user, items)
            for card in cards:
                card['sentence_history'] = histories[str(card['id'])]
            return Response(cards)
        items = self.get_queryset().filter(personal_next_review_at__lte=timezone.now())
        cards = self.get_serializer(items, many=True).data
        histories = vocabulary_histories(request.user, items)
        for card in cards:
            card['sentence_history'] = histories[str(card['id'])]
        return Response(cards)

    @action(detail=True, methods=['post'])
    @transaction.atomic
    def review(self, request, pk=None):
        """
        Submits review rating and advances SM-2 spaced repetition parameters.
        """
        item = self.get_object()
        rating_str = str(request.data.get('rating', '')).lower()
        if rating_str not in ['again', 'hard', 'good', 'easy']:
            raise ValidationError({'rating': 'Choose again, hard, good, or easy.'})
        if self.graph_enabled():
            mastery = store.get_mastery_for_item(request.user, item)
            if mastery is None:
                raise Http404
            activity, created = store.record_review_activity_graph(
                request.user,
                request.data.get('time_spent_seconds', 0),
                request.headers.get('Idempotency-Key'),
            )
            if not created:
                return Response(self._word_data(item))
            now = timezone.now()

            ef = mastery.easiness_factor
            rep = mastery.repetition_count
            interval = mastery.interval_days
            level = mastery.mastery_level

            if rating_str in ['again', '0', '1']:
                rep = 0
                interval = 1
                level = max(0, level - 1)
                ef = max(1.3, ef - 0.2)
            elif rating_str in ['hard', '2', '3']:
                interval = max(1, int(interval * 1.2))
                ef = max(1.3, ef - 0.15)
            elif rating_str in ['good', '4']:
                rep += 1
                level = min(5, level + 1)
                if rep == 1:
                    interval = 1
                elif rep == 2:
                    interval = 6
                else:
                    interval = max(1, int(interval * ef))
            elif rating_str in ['easy', '5']:
                rep += 1
                level = min(5, level + 2)
                ef += 0.15
                interval = max(4, int(interval * ef * 1.3))

            store.update_mastery(
                mastery,
                easiness_factor=ef,
                repetition_count=rep,
                interval_days=interval,
                mastery_level=level,
                last_reviewed_at=now,
                next_review_at=now + timezone.timedelta(days=interval),
                times_reviewed=mastery.times_reviewed + 1,
            )
            return Response(self._word_data(item), status=status.HTTP_200_OK)

        mastery = VocabularyMastery.objects.select_for_update().get(
            user=request.user, word_item=item, meaning_index=0,
        )

        activity, created = AnalyticsService.record_completed_activity(
            request.user, 'review_completed', 'vocabulary',
            request.data.get('time_spent_seconds', 0), request.headers.get('Idempotency-Key'),
        )
        if not created:
            return Response(self._word_data(item))
        now = timezone.now()

        ef = mastery.easiness_factor
        rep = mastery.repetition_count
        interval = mastery.interval_days
        level = mastery.mastery_level

        if rating_str in ['again', '0', '1']:
            rep = 0
            interval = 1
            level = max(0, level - 1)
            ef = max(1.3, ef - 0.2)
        elif rating_str in ['hard', '2', '3']:
            interval = max(1, int(interval * 1.2))
            ef = max(1.3, ef - 0.15)
        elif rating_str in ['good', '4']:
            rep += 1
            level = min(5, level + 1)
            if rep == 1:
                interval = 1
            elif rep == 2:
                interval = 6
            else:
                interval = max(1, int(interval * ef))
        elif rating_str in ['easy', '5']:
            rep += 1
            level = min(5, level + 2)
            ef += 0.15
            interval = max(4, int(interval * ef * 1.3))

        mastery.easiness_factor = ef
        mastery.repetition_count = rep
        mastery.interval_days = interval
        mastery.mastery_level = level
        mastery.last_reviewed_at = now
        mastery.next_review_at = now + timezone.timedelta(days=interval)
        mastery.times_reviewed += 1
        mastery.save()

        return Response(self._word_data(item), status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def search(self, request):
        query = request.query_params.get('q', '').strip()
        cefr = request.query_params.get('cefr', '').upper()

        if self.graph_enabled():
            rows = store.search_words_graph(
                request.user, query=query, cefr=cefr, limit=50,
            )
            return Response(self.get_serializer(rows, many=True).data)

        qs = WordBankItem.visible_to(request.user)
        if query:
            qs = qs.filter(word__icontains=query)
        if cefr:
            qs = qs.filter(cefr_level=cefr)

        serializer = self.get_serializer(qs[:50], many=True)
        return Response(serializer.data)


class VocabularyMasteryViewSet(GraphModelViewSet):
    """
    Manages user vocabulary mastery levels and handles SM-2 spaced repetition review updates.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = VocabularyMasterySerializer
    queryset = VocabularyMastery.objects.all()

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return VocabularyMastery.objects.none()
        if self.graph_enabled():
            return store.list_masteries_for_user(self.request.user)
        return VocabularyMastery.objects.filter(
            user=self.request.user, word_item__in=WordBankItem.visible_to(self.request.user),
        ).select_related('word_item').order_by('-last_reviewed_at', '-id')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        mastery = store.find_mastery_for_user(self.request.user, lookup)
        if mastery is None:
            raise Http404
        self.check_object_permissions(self.request, mastery)
        return mastery

    def perform_create(self, serializer):
        if not self.graph_enabled():
            return super().perform_create(serializer)
        data = dict(serializer.validated_data)
        data['user'] = self.request.user
        serializer.instance = self.get_graph_repository().create(**data)
        word_item = data.get('word_item')
        if word_item is not None:
            serializer.instance._state.fields_cache['word_item'] = word_item

    def perform_update(self, serializer):
        if not self.graph_enabled():
            return super().perform_update(serializer)
        has_word_item = 'word_item' in serializer.validated_data
        word_item = serializer.validated_data.get('word_item')
        super().perform_update(serializer)
        if has_word_item and word_item is not None:
            serializer.instance._state.fields_cache['word_item'] = word_item

    @action(detail=False, methods=['post'], url_path='review')
    @transaction.atomic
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

        if self.graph_enabled():
            word_item = store.find_visible_word_by_pk(request.user, word_item_id)
            if not word_item:
                return Response({'error': 'WordBankItem not found.'}, status=status.HTTP_404_NOT_FOUND)

            activity, created = store.record_review_activity_graph(
                request.user,
                data.get('time_spent_seconds', 0),
                request.headers.get('Idempotency-Key'),
            )
            if not created:
                mastery_obj = store.find_mastery_for_word(request.user, word_item)
                if mastery_obj is not None:
                    mastery_obj._state.fields_cache['word_item'] = word_item
                return Response(VocabularyMasterySerializer(mastery_obj).data, status=status.HTTP_200_OK)

            mastery_obj = store.find_mastery_for_word(request.user, word_item)
            created_mastery = mastery_obj is None
            if created_mastery:
                mastery_obj = store.create_mastery(
                    request.user,
                    word_item,
                    mastery_level=mastery,
                    easiness_factor=ef,
                    repetition_count=rep,
                    interval_days=interval,
                    last_reviewed_at=now,
                    next_review_at=next_review,
                    times_reviewed=1,
                    times_correct=1 if rating_str in ['hard', 'good', 'easy', '3', '4', '5'] else 0,
                )
            else:
                updates = {
                    'mastery_level': mastery,
                    'easiness_factor': ef,
                    'repetition_count': rep,
                    'interval_days': interval,
                    'last_reviewed_at': now,
                    'next_review_at': next_review,
                    'times_reviewed': mastery_obj.times_reviewed + 1,
                }
                if rating_str in ['hard', 'good', 'easy', '3', '4', '5']:
                    updates['times_correct'] = mastery_obj.times_correct + 1
                mastery_obj = store.update_mastery(mastery_obj, **updates)
            mastery_obj._state.fields_cache['word_item'] = word_item
            return Response(VocabularyMasterySerializer(mastery_obj).data, status=status.HTTP_200_OK)

        word_item = WordBankItem.visible_to(request.user).filter(id=word_item_id).first()
        if not word_item:
            return Response({'error': 'WordBankItem not found.'}, status=status.HTTP_404_NOT_FOUND)

        activity, created = AnalyticsService.record_completed_activity(
            request.user, 'review_completed', 'vocabulary',
            data.get('time_spent_seconds', 0), request.headers.get('Idempotency-Key'),
        )
        if not created:
            mastery_obj = VocabularyMastery.objects.filter(user=request.user, word_item=word_item).first()
            return Response(VocabularyMasterySerializer(mastery_obj).data, status=status.HTTP_200_OK)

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


class VocabularyKnowledgeGraphViewSet(GraphModelViewSet):
    """
    Vocabulary Knowledge Graph Engine providing node graph traversal, relational edges, and 5-skill prompt connections.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = VocabularyKnowledgeNodeSerializer
    http_method_names = ['get', 'head', 'options']
    queryset = VocabularyKnowledgeNode.objects.filter(word_item__owner__isnull=True).select_related('word_item', 'topic_node')
    graph_select_related = ('word_item',)

    def get_queryset(self):
        if not self.graph_enabled():
            return self.queryset
        if getattr(self, 'swagger_fake_view', False):
            return []
        nodes = self.get_graph_repository().filter(
            word_item__owner__isnull=True,
            order_by='id',
            select_related=('word_item',),
        )
        for node in nodes:
            node._graph_connections = store.node_connections(node)
        return nodes

    def get_serializer_class(self):
        if self.graph_enabled():
            return GraphVocabularyKnowledgeNodeSerializer
        return VocabularyKnowledgeNodeSerializer

    def _get_graph_graph(self, request, word_id):
        node = store.resolve_knowledge_node(word_id)
        if node is None:
            return Response(
                {'error': f'Vocabulary node for word identifier "{word_id}" not found.'},
                status=status.HTTP_404_NOT_FOUND,
            )

        edges, neighbors = store.load_knowledge_edges(node)
        connections = store.node_connections(node)
        node._graph_connections = connections
        for neighbor in neighbors:
            neighbor._graph_connections = store.node_connections(neighbor)

        prompts = store.resolve_connected_prompts(node, connections)
        reading_data = ReadingLessonSerializer(prompts['reading_lessons'], many=True).data
        listening_data = PodcastLessonSerializer(prompts['listening_lessons'], many=True).data
        sentence_builder_data = SentenceBuilderPromptSerializer(
            prompts['sentence_builder_prompts'], many=True,
        ).data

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

        user_mastery = store.graph_mastery_for_node(request.user, node)
        response_payload = {
            'status': 'success',
            'node': GraphVocabularyKnowledgeNodeSerializer(node, context={'request': request}).data,
            'edges': VocabularyEdgeSerializer(edges, many=True).data,
            'neighbors': GraphVocabularyKnowledgeNodeSerializer(neighbors, many=True, context={'request': request}).data,
            'connected_prompts': {
                'reading_lessons': reading_data,
                'listening_podcasts': listening_data,
                'sentence_builder_prompts': sentence_builder_data,
                'writing_prompts': writing_data,
                'speaking_prompts': speaking_data,
            },
            'user_mastery': user_mastery,
        }
        return Response(response_payload, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path=r'graph/(?P<word_id>[^/.]+)')
    def get_graph(self, request, word_id=None):
        """
        Retrieves Knowledge Graph node, relational edges, neighboring nodes, connected skill prompts, and user mastery state for <word_id>.
        """
        if self.graph_enabled():
            return self._get_graph_graph(request, word_id)

        node = None
        try:
            node = self.get_queryset().filter(id=word_id).select_related('word_item', 'topic_node').first()
        except Exception:
            pass

        if not node:
            try:
                node = self.get_queryset().filter(word_item__id=word_id).select_related('word_item', 'topic_node').first()
            except Exception:
                pass

        if not node:
            node = self.get_queryset().filter(word_item__word__iexact=str(word_id)).select_related('word_item', 'topic_node').first()

        if not node:
            word_item = WordBankItem.objects.filter(owner__isnull=True, word__iexact=str(word_id)).first()
            if not word_item:
                word_item = WordBankItem.objects.filter(owner__isnull=True).first()
            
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

        outgoing_edges = VocabularyEdge.objects.filter(source_node=node, target_node__word_item__owner__isnull=True).select_related('target_node__word_item')
        incoming_edges = VocabularyEdge.objects.filter(target_node=node, source_node__word_item__owner__isnull=True).select_related('source_node__word_item')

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
