from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions, serializers, status
from rest_framework.response import Response

from django_app.shared.graph_views import GraphModelViewSet
from django_app.features.grammar.models import GrammarTopicModel
from django_app.shared.permissions import HasGatewayRole
from .models import VocabularyContextAnswer, VocabularyTestCategory, VocabularyTestWord
from . import quiz_store


class VocabularyTestWordSerializer(serializers.ModelSerializer):
    options = serializers.ListField(
        child=serializers.CharField(max_length=250), min_length=4, max_length=4,
    )
    correct_option_index = serializers.IntegerField(min_value=0, max_value=3)

    class Meta:
        model = VocabularyTestWord
        fields = (
            'id', 'word', 'phonetic', 'part_of_speech', 'cefr_level',
            'context_sentence', 'highlighted_word', 'options',
            'correct_option_index', 'explanation',
        )

    def validate_options(self, options):
        if len({option.casefold() for option in options}) != len(options):
            raise serializers.ValidationError('Enter four distinct answer choices.')
        return options

    def validate(self, attrs):
        highlight = attrs.get('highlighted_word', getattr(self.instance, 'highlighted_word', ''))
        sentence = attrs.get('context_sentence', getattr(self.instance, 'context_sentence', ''))
        if highlight and highlight.casefold() not in sentence.casefold():
            raise serializers.ValidationError({
                'highlighted_word': 'The highlighted text must appear in the context sentence.',
            })
        return attrs


class VocabularyTestCategorySerializer(serializers.ModelSerializer):
    word_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = VocabularyTestCategory
        fields = ('id', 'title', 'description', 'word_count')


class VocabularyTestDetailSerializer(VocabularyTestCategorySerializer):
    words = VocabularyTestWordSerializer(many=True, read_only=True)

    class Meta(VocabularyTestCategorySerializer.Meta):
        fields = (*VocabularyTestCategorySerializer.Meta.fields, 'words')


class GraphVocabularyTestDetailSerializer(VocabularyTestDetailSerializer):
    """Detail payload for graph-hydrated categories (avoids reverse-FK ORM)."""

    words = serializers.SerializerMethodField()

    def get_words(self, obj):
        return VocabularyTestWordSerializer(
            getattr(obj, '_graph_words', []), many=True,
        ).data


class VocabularyTestAnswersSerializer(serializers.Serializer):
    answers = serializers.DictField(
        child=serializers.IntegerField(min_value=0, max_value=3),
        allow_empty=False,
    )


class AdminVocabularyTestCategorySerializer(VocabularyTestCategorySerializer):
    lesson_id = serializers.PrimaryKeyRelatedField(
        source='lesson', queryset=GrammarTopicModel.objects.filter(type='vocabulary'),
        required=False, allow_null=True,
    )
    lesson_title = serializers.CharField(source='lesson.title', read_only=True, default=None)

    class Meta(VocabularyTestCategorySerializer.Meta):
        fields = (*VocabularyTestCategorySerializer.Meta.fields, 'is_published', 'lesson_id', 'lesson_title')

    def validate(self, attrs):
        is_published = attrs.get('is_published', getattr(self.instance, 'is_published', False))
        lesson = attrs.get('lesson', getattr(self.instance, 'lesson', None))
        if is_published and (lesson is None or lesson.type != 'vocabulary'):
            raise serializers.ValidationError({'lesson_id': 'Choose a vocabulary lesson before publishing.'})
        return attrs


class AdminVocabularyTestDetailSerializer(AdminVocabularyTestCategorySerializer):
    words = VocabularyTestWordSerializer(many=True, read_only=True)

    class Meta(AdminVocabularyTestCategorySerializer.Meta):
        fields = (*AdminVocabularyTestCategorySerializer.Meta.fields, 'words')


class GraphAdminVocabularyTestDetailSerializer(AdminVocabularyTestDetailSerializer):
    """Admin detail payload for graph-hydrated categories."""

    words = serializers.SerializerMethodField()

    def get_words(self, obj):
        return VocabularyTestWordSerializer(
            getattr(obj, '_graph_words', []), many=True,
        ).data


class VocabularyTestViewSet(GraphModelViewSet):
    permission_classes = [permissions.AllowAny]
    pagination_class = None
    queryset = VocabularyTestCategory.objects.filter(is_published=True, lesson__type='vocabulary').annotate(
        word_count=Count('words'),
    ).filter(word_count__gt=0)

    def get_queryset(self):
        if self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False):
                return []
            lesson_id = (
                self.request.query_params.get('lesson_id')
                if self.action == 'list' else None
            )
            return quiz_store.public_categories(lesson_id=lesson_id)
        queryset = super().get_queryset()
        if self.action == 'list' and 'lesson_id' in self.request.query_params:
            queryset = queryset.filter(lesson_id=self.request.query_params['lesson_id'], lesson__type='vocabulary')
        return queryset.prefetch_related('words') if self.action == 'retrieve' else queryset

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        category = quiz_store.get_public_category(self.kwargs.get('pk'))
        if category is None:
            raise Http404
        self.check_object_permissions(self.request, category)
        return category

    def get_serializer_class(self):
        if self.action == 'retrieve':
            if self.graph_enabled():
                return GraphVocabularyTestDetailSerializer
            return VocabularyTestDetailSerializer
        return VocabularyTestCategorySerializer

    def submit(self, request, pk=None):
        test = self.get_object()
        serializer = VocabularyTestAnswersSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answers = serializer.validated_data['answers']
        if self.graph_enabled():
            correct_options = {
                word.id: word.correct_option_index
                for word in getattr(test, '_graph_words', [])
            }
            if not correct_options or set(answers) != {str(question_id) for question_id in correct_options}:
                raise serializers.ValidationError({'answers': 'Answer each question in this test.'})
            for question_id, correct_option in correct_options.items():
                if answers[str(question_id)] == correct_option:
                    quiz_store.ensure_context_answer(request.user, question_id)
            return Response(status=status.HTTP_204_NO_CONTENT)
        correct_options = dict(test.words.values_list('id', 'correct_option_index'))
        if not correct_options or set(answers) != {str(question_id) for question_id in correct_options}:
            raise serializers.ValidationError({'answers': 'Answer each question in this test.'})

        VocabularyContextAnswer.objects.bulk_create([
            VocabularyContextAnswer(user=request.user, question_id=question_id)
            for question_id, correct_option in correct_options.items()
            if answers[str(question_id)] == correct_option
        ], ignore_conflicts=True)
        return Response(status=status.HTTP_204_NO_CONTENT)


class VocabularyTestAdminPermission(HasGatewayRole):
    required_role = 'admin'


class AdminVocabularyTestCategoryViewSet(GraphModelViewSet):
    permission_classes = [VocabularyTestAdminPermission]
    pagination_class = None
    queryset = VocabularyTestCategory.objects.select_related('lesson').annotate(word_count=Count('words'))
    graph_select_related = ('lesson',)

    def get_queryset(self):
        if self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False):
                return []
            return quiz_store.admin_categories()
        queryset = super().get_queryset()
        return queryset.prefetch_related('words') if self.action == 'retrieve' else queryset

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        category = super().get_object()
        words = quiz_store.category_words(category)
        category.word_count = len(words)
        if self.action == 'retrieve':
            category._graph_words = words
        return category

    def perform_create(self, serializer):
        if not self.graph_enabled():
            return super().perform_create(serializer)
        super().perform_create(serializer)
        instance = serializer.instance
        instance._state.fields_cache['lesson'] = serializer.validated_data.get('lesson')
        instance.word_count = 0

    def perform_update(self, serializer):
        if not self.graph_enabled():
            return super().perform_update(serializer)
        has_lesson = 'lesson' in serializer.validated_data
        lesson = serializer.validated_data.get('lesson')
        super().perform_update(serializer)
        instance = serializer.instance
        if has_lesson:
            instance._state.fields_cache['lesson'] = lesson
        if not hasattr(instance, 'word_count'):
            instance.word_count = 0

    def get_serializer_class(self):
        if self.action == 'retrieve':
            if self.graph_enabled():
                return GraphAdminVocabularyTestDetailSerializer
            return AdminVocabularyTestDetailSerializer
        return AdminVocabularyTestCategorySerializer


class AdminVocabularyTestWordViewSet(GraphModelViewSet):
    permission_classes = [VocabularyTestAdminPermission]
    serializer_class = VocabularyTestWordSerializer
    queryset = VocabularyTestWord.objects.all()

    def get_queryset(self):
        if self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False):
                return []
            return quiz_store.category_words_by_id(self.kwargs.get('category_id'))
        return VocabularyTestWord.objects.filter(category_id=self.kwargs.get('category_id'))

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        category_id = self.kwargs.get('category_id')
        lookup = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        word = quiz_store.find_word_in_category(category_id, lookup)
        if word is None:
            raise Http404
        self.check_object_permissions(self.request, word)
        return word

    def perform_create(self, serializer):
        if self.graph_enabled():
            category = quiz_store.get_category_for_word_create(self.kwargs['category_id'])
            if category is None:
                raise Http404
            data = dict(serializer.validated_data)
            data['category'] = category
            serializer.instance = self.get_graph_repository().create(**data)
            return
        category = get_object_or_404(VocabularyTestCategory, pk=self.kwargs['category_id'])
        serializer.save(category=category)
