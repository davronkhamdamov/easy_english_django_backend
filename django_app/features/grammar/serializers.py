from rest_framework import serializers
from .models import GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory


class GrammarMistakeHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarMistakeHistory
        fields = '__all__'
        read_only_fields = ['user', 'first_seen_at', 'last_seen_at']


class GrammarTopicSerializer(serializers.ModelSerializer):
    id = serializers.CharField(required=False)
    rules = serializers.SerializerMethodField()
    exercises = serializers.SerializerMethodField()
    rules_data = serializers.JSONField(required=False, default=list)
    exercises_data = serializers.JSONField(required=False, default=list)
    prerequisite_ids = serializers.JSONField(required=False, default=list)

    class Meta:
        model = GrammarTopicModel
        fields = [
            'id', 'title', 'description', 'category', 'cefr_level',
            'order_index', 'prerequisite_ids', 'icon_name',
            'markdown_content', 'rules_data', 'exercises_data',
            'rules', 'exercises'
        ]

    def get_rules(self, obj):
        return obj.rules_data or []

    def get_exercises(self, obj):
        return obj.exercises_data or []

    def create(self, validated_data):
        if not validated_data.get('id'):
            from django.utils.text import slugify
            title = validated_data.get('title', 'topic')
            slug = slugify(title).replace('-', '_')
            base_id = f"g_{slug[:40]}" if slug else "g_grammar_topic"
            candidate_id = base_id
            counter = 1
            while GrammarTopicModel.objects.filter(id=candidate_id).exists():
                candidate_id = f"{base_id}_{counter}"
                counter += 1
            validated_data['id'] = candidate_id
        return super().create(validated_data)


class GrammarEvaluationRequestSerializer(serializers.Serializer):
    user_sentence = serializers.CharField(required=True)
    target_word = serializers.CharField(required=False, allow_blank=True, default='')


class GrammarEvaluationResponseSerializer(serializers.Serializer):
    is_correct = serializers.BooleanField()
    original_sentence = serializers.CharField()
    corrected_sentence = serializers.CharField()
    score = serializers.IntegerField(default=100)
    error_type = serializers.CharField(default='General')
    explanation = serializers.CharField()
    rule_reference = serializers.CharField(default='')
    suggested_exercises = serializers.ListField(child=serializers.CharField(), default=list)


class GrammarExerciseSubmissionSerializer(serializers.Serializer):
    topic_id = serializers.CharField(required=True)
    answers = serializers.DictField(child=serializers.CharField(), required=True)
    time_spent_seconds = serializers.IntegerField(required=False, default=0)


class GrammarMistakeLogSerializer(serializers.Serializer):
    topic_category = serializers.CharField(required=True)
    original_sentence = serializers.CharField(required=True)
    corrected_sentence = serializers.CharField(required=True)
    explanation = serializers.CharField(required=True)
