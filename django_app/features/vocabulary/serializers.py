from rest_framework import serializers
from .models import WordBankItem, VocabularyMastery, VocabularyKnowledgeNode, VocabularyEdge
from django_app.features.reading.serializers import ReadingLessonSerializer
from django_app.features.listening.serializers import PodcastLessonSerializer
from django_app.features.sentence_builder.serializers import SentenceBuilderPromptSerializer


class WordBankItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = WordBankItem
        fields = '__all__'


class VocabularyMasterySerializer(serializers.ModelSerializer):
    word_details = WordBankItemSerializer(source='word_item', read_only=True)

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
