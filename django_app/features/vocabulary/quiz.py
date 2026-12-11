from django.db.models import Count
from django.shortcuts import get_object_or_404
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.response import Response

from django_app.features.grammar.models import GrammarTopicModel
from django_app.shared.permissions import HasGatewayRole
from .models import VocabularyContextAnswer, VocabularyTestCategory, VocabularyTestWord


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


class VocabularyTestViewSet(viewsets.ReadOnlyModelViewSet):
    permission_classes = [permissions.AllowAny]
    pagination_class = None
    queryset = VocabularyTestCategory.objects.filter(is_published=True, lesson__type='vocabulary').annotate(
        word_count=Count('words'),
    ).filter(word_count__gt=0)

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.action == 'list' and 'lesson_id' in self.request.query_params:
            queryset = queryset.filter(lesson_id=self.request.query_params['lesson_id'], lesson__type='vocabulary')
        return queryset.prefetch_related('words') if self.action == 'retrieve' else queryset

    def get_serializer_class(self):
        return VocabularyTestDetailSerializer if self.action == 'retrieve' else VocabularyTestCategorySerializer

    def submit(self, request, pk=None):
        test = self.get_object()
        serializer = VocabularyTestAnswersSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        answers = serializer.validated_data['answers']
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


class AdminVocabularyTestCategoryViewSet(viewsets.ModelViewSet):
    permission_classes = [VocabularyTestAdminPermission]
    pagination_class = None
    queryset = VocabularyTestCategory.objects.select_related('lesson').annotate(word_count=Count('words'))

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.prefetch_related('words') if self.action == 'retrieve' else queryset

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return AdminVocabularyTestDetailSerializer
        return AdminVocabularyTestCategorySerializer


class AdminVocabularyTestWordViewSet(
    mixins.CreateModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet,
):
    permission_classes = [VocabularyTestAdminPermission]
    serializer_class = VocabularyTestWordSerializer

    def get_queryset(self):
        return VocabularyTestWord.objects.filter(category_id=self.kwargs.get('category_id'))

    def perform_create(self, serializer):
        category = get_object_or_404(VocabularyTestCategory, pk=self.kwargs['category_id'])
        serializer.save(category=category)
