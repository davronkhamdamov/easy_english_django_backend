from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers

from .breakdown_services import bind_lesson_references, save_bindings
from .models import GrammarLessonCategoryModel, GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory


def exercises_with_ids(exercises):
    used = set()
    normalized = []
    for index, exercise in enumerate(exercises or []):
        if not isinstance(exercise, dict):
            continue
        exercise_id = str(exercise.get('id') or f'legacy-{index + 1}')
        while exercise_id in used:
            exercise_id += '-duplicate'
        used.add(exercise_id)
        normalized.append({**exercise, 'id': exercise_id})
    return normalized


class GrammarLessonCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarLessonCategoryModel
        fields = ['id', 'name', 'description', 'icon_name', 'order_index']
        read_only_fields = ['id']

    def create(self, validated_data):
        from django.utils.text import slugify
        name = validated_data['name'].strip()
        base = slugify(name)[:50] or 'lessons'
        candidate = base
        suffix = 2
        while GrammarLessonCategoryModel.objects.filter(id=candidate).exists():
            tail = f'-{suffix}'
            candidate = f'{base[:50-len(tail)]}{tail}'
            suffix += 1
        return GrammarLessonCategoryModel.objects.create(id=candidate, name=name, **{k: v for k, v in validated_data.items() if k != 'name'})


class GrammarMistakeHistorySerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarMistakeHistory
        fields = '__all__'
        read_only_fields = ['user', 'first_seen_at', 'last_seen_at']


class GrammarTopicSerializer(serializers.ModelSerializer):
    refresh_grammar_breakdowns = serializers.BooleanField(write_only=True, required=False)
    id = serializers.CharField(required=False)
    markdown_content = serializers.CharField(required=False, allow_blank=True, trim_whitespace=False)
    rules = serializers.SerializerMethodField()
    exercises = serializers.SerializerMethodField()
    rules_data = serializers.JSONField(required=False, default=list)
    exercises_data = serializers.JSONField(required=False, default=list)
    prerequisite_ids = serializers.JSONField(required=False, default=list)

    def validate_exercises_data(self, exercises):
        if not isinstance(exercises, list) or any(not isinstance(item, dict) for item in exercises):
            raise serializers.ValidationError('Provide a list of exercise objects.')
        return exercises_with_ids(exercises)

    def validate_type(self, value):
        if not GrammarLessonCategoryModel.objects.filter(id=value).exists():
            raise serializers.ValidationError('Choose an existing lesson category.')
        return value

    mastery_percentage = serializers.FloatField(read_only=True)
    status = serializers.CharField(read_only=True)

    class Meta:
        model = GrammarTopicModel
        fields = [
            'id', 'type', 'title', 'description', 'category', 'cefr_level',
            'order_index', 'prerequisite_ids', 'icon_name',
            'mastery_percentage', 'status',
            'markdown_content', 'rules_data', 'exercises_data',
            'rules', 'exercises', 'refresh_grammar_breakdowns'
        ]

    def get_rules(self, obj):
        return obj.rules_data or []

    def get_exercises(self, obj):
        return exercises_with_ids(obj.exercises_data)

    @transaction.atomic
    def create(self, validated_data):
        refresh = validated_data.pop('refresh_grammar_breakdowns', False)
        revisions = bind_lesson_references(validated_data.get('markdown_content', ''), refresh=refresh)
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
        lesson = super().create(validated_data)
        if revisions:
            save_bindings(lesson, revisions)
        return lesson

    @transaction.atomic
    def update(self, instance, validated_data):
        instance = get_object_or_404(GrammarTopicModel.objects.select_for_update(), pk=instance.pk)
        refresh = validated_data.pop('refresh_grammar_breakdowns', False)
        if 'id' in validated_data and validated_data['id'] != instance.pk:
            raise serializers.ValidationError({'id': 'The lesson ID cannot be changed.'})
        markdown = validated_data.get('markdown_content', instance.markdown_content)
        if refresh or markdown != instance.markdown_content:
            revisions = bind_lesson_references(markdown, instance.pk, refresh=refresh)
            save_bindings(instance, revisions)
        return super().update(instance, validated_data)


class GrammarTopicSummarySerializer(serializers.ModelSerializer):
    """Small roadmap payload; lesson content is fetched from the detail route."""

    mastery_percentage = serializers.FloatField(read_only=True)
    status = serializers.CharField(read_only=True)

    chatgpt_progress = serializers.SerializerMethodField()

    def get_chatgpt_progress(self, obj):
        progress = self.context.get('chatgpt_progress')
        return progress[obj.pk] if progress is not None else None

    class Meta:
        model = GrammarTopicModel
        fields = [
            'id', 'type', 'title', 'description', 'category', 'cefr_level',
            'order_index', 'prerequisite_ids', 'icon_name',
            'mastery_percentage', 'status', 'chatgpt_progress',
        ]


class GrammarLessonSerializer(serializers.ModelSerializer):
    """Lesson view omits duplicated/admin-only fields while keeping lesson content."""

    exercises = serializers.SerializerMethodField()

    class Meta:
        model = GrammarTopicModel
        fields = [
            'id', 'type', 'title', 'description', 'category', 'cefr_level',
            'markdown_content', 'exercises',
        ]

    def get_exercises(self, obj):
        return exercises_with_ids(obj.exercises_data)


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
    time_spent_seconds = serializers.IntegerField(required=False, default=0, min_value=0, max_value=86400)


class GrammarMistakeLogSerializer(serializers.Serializer):
    topic_category = serializers.CharField(required=True)
    original_sentence = serializers.CharField(required=True)
    corrected_sentence = serializers.CharField(required=True)
    explanation = serializers.CharField(required=True)
