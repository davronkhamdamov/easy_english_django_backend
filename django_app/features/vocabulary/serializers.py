from rest_framework import serializers
from .models import WordBankItem, VocabularyMastery, VocabularyKnowledgeNode, VocabularyEdge
from django_app.features.reading.serializers import ReadingLessonSerializer
from django_app.features.listening.serializers import PodcastLessonSerializer
from django_app.features.sentence_builder.serializers import SentenceBuilderPromptSerializer


class WordBankItemSerializer(serializers.ModelSerializer):
    definition = serializers.SerializerMethodField()
    example = serializers.SerializerMethodField()

    class Meta:
        model = WordBankItem
        fields = '__all__'

    def to_representation(self, instance):
        data = super().to_representation(instance)
        for field in ['mastery_level', 'interval_days', 'easiness_factor',
                      'repetition_count', 'last_reviewed_at', 'next_review_at']:
            value = getattr(instance, f'personal_{field}', None)
            if value is not None:
                value = value.isoformat() if hasattr(value, 'isoformat') else value
            data[field] = value
        return data

    def get_definition(self, obj):
        if obj.meanings and isinstance(obj.meanings, list) and len(obj.meanings) > 0:
            first = obj.meanings[0]
            if isinstance(first, dict):
                return first.get('definition', '')
            return str(first)
        return ''

    def get_example(self, obj):
        if obj.examples and isinstance(obj.examples, list) and len(obj.examples) > 0:
            return str(obj.examples[0])
        return ''


class VocabularyMasterySerializer(serializers.ModelSerializer):
    word_details = WordBankItemSerializer(source='word_item', read_only=True)

    def validate_word_item(self, item):
        if item.owner_id is not None and item.owner_id != self.context['request'].user.pk:
            raise serializers.ValidationError('Word is unavailable.')
        return item

    class Meta:
        model = VocabularyMastery
        fields = [
            'id', 'user', 'word_item', 'word_details', 'mastery_level',
            'easiness_factor', 'repetition_count', 'interval_days',
            'last_reviewed_at', 'next_review_at', 'times_reviewed', 'times_correct'
        ]
        read_only_fields = ['id', 'user']


class VocabularyReviewSubmissionSerializer(serializers.Serializer):
    word_item_id = serializers.UUIDField(required=True)
    rating = serializers.CharField(required=True, help_text="Rating choice: again, hard, good, easy or integer 0-5")
    easiness_factor = serializers.FloatField(required=False, default=2.5)
    repetition_count = serializers.IntegerField(required=False, default=0)
    interval_days = serializers.IntegerField(required=False, default=1)
    mastery_level = serializers.IntegerField(required=False, default=1)
    time_spent_seconds = serializers.IntegerField(required=False, default=0, min_value=0, max_value=86400)


class VocabularyKnowledgeNodeSerializer(serializers.ModelSerializer):
    word_details = WordBankItemSerializer(source='word_item', read_only=True)
    connected_reading_lessons = ReadingLessonSerializer(source='reading_lessons', many=True, read_only=True)
    connected_listening_lessons = PodcastLessonSerializer(source='listening_lessons', many=True, read_only=True)
    connected_sentence_builder_prompts = SentenceBuilderPromptSerializer(source='sentence_builder_prompts', many=True, read_only=True)

    class Meta:
        model = VocabularyKnowledgeNode
        fields = [
            'id', 'word_item', 'word_details', 'topic_node', 'cefr_level',
            'frequency_score', 'semantic_category', 'collocation_weight',
            'mastery_threshold', 'reading_lessons', 'listening_lessons',
            'sentence_builder_prompts', 'writing_prompts', 'speaking_prompts',
            'connected_reading_lessons', 'connected_listening_lessons',
            'connected_sentence_builder_prompts', 'created_at'
        ]


class VocabularyEdgeSerializer(serializers.ModelSerializer):
    source_word = serializers.CharField(source='source_node.word_item.word', read_only=True)
    target_word = serializers.CharField(source='target_node.word_item.word', read_only=True)

    class Meta:
        model = VocabularyEdge
        fields = [
            'id', 'source_node', 'target_node', 'source_word', 'target_word',
            'relation_type', 'weight', 'description'
        ]


class VocabularyKnowledgeGraphDetailSerializer(serializers.Serializer):
    node = VocabularyKnowledgeNodeSerializer()
    edges = VocabularyEdgeSerializer(many=True)
    neighbors = VocabularyKnowledgeNodeSerializer(many=True)
    connected_prompts = serializers.DictField()
    user_mastery = serializers.DictField()


class GraphVocabularyKnowledgeNodeSerializer(VocabularyKnowledgeNodeSerializer):
    """Serialize a graph-hydrated node without touching Django relation managers.

    The graph path preloads M2M targets into ``_graph_connections`` because
    Django's forward/reverse descriptors would otherwise fall back to ORM
    queries for M2M collections.
    """

    reading_lessons = serializers.SerializerMethodField()
    listening_lessons = serializers.SerializerMethodField()
    sentence_builder_prompts = serializers.SerializerMethodField()
    connected_reading_lessons = serializers.SerializerMethodField()
    connected_listening_lessons = serializers.SerializerMethodField()
    connected_sentence_builder_prompts = serializers.SerializerMethodField()

    def _connections(self, obj):
        return getattr(obj, '_graph_connections', None) or {}

    def get_reading_lessons(self, obj):
        return [str(item.pk) for item in self._connections(obj).get('reading_lessons', [])]

    def get_listening_lessons(self, obj):
        return [str(item.pk) for item in self._connections(obj).get('listening_lessons', [])]

    def get_sentence_builder_prompts(self, obj):
        return [
            str(item.pk) for item in self._connections(obj).get('sentence_builder_prompts', [])
        ]

    def get_connected_reading_lessons(self, obj):
        return ReadingLessonSerializer(
            self._connections(obj).get('reading_lessons', []), many=True,
        ).data

    def get_connected_listening_lessons(self, obj):
        return PodcastLessonSerializer(
            self._connections(obj).get('listening_lessons', []), many=True,
        ).data

    def get_connected_sentence_builder_prompts(self, obj):
        return SentenceBuilderPromptSerializer(
            self._connections(obj).get('sentence_builder_prompts', []), many=True,
        ).data
