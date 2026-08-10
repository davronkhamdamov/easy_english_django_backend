from rest_framework import serializers
from .models import GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory


class GrammarMistakeHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarMistakeHistory
        fields = '__all__'
        read_only_fields = ['user', 'first_seen_at', 'last_seen_at']


class GrammarTopicSerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarTopicModel
        fields = '__all__'


class GrammarExerciseSubmissionSerializer(serializers.Serializer):
    topic_id = serializers.CharField(required=True)
    answers = serializers.DictField(child=serializers.CharField(), required=True)
    time_spent_seconds = serializers.IntegerField(required=False, default=0)


class GrammarMistakeLogSerializer(serializers.Serializer):
    topic_category = serializers.CharField(required=True)
    original_sentence = serializers.CharField(required=True)
    corrected_sentence = serializers.CharField(required=True)
    explanation = serializers.CharField(required=True)
