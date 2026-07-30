"""
Django REST Framework Serializers for Easy IELTS API Endpoints.
"""

from rest_framework import serializers
from .models import (
    User, StudentProfile, WordBankItem, VocabularyMastery,
    GrammarMistakeHistory, GrammarTopicModel, UserGrammarTopicProgress, TestResult, PlacementDiagnosticResult, SubscriptionRecord,
    MockExamPaperModel, MockExamSectionModel, MockExamQuestionModel, MockExamResultModel,
    ReadingLessonModel, PodcastLessonModel, SentenceBuilderPromptModel, SentenceBuilderSubmissionModel,
    UserLearningMemory, PracticeAttempt, AchievementModel, UserAchievementModel,
    CurriculumStage, CurriculumTopicNode, VocabularyKnowledgeNode, VocabularyEdge
)



class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['id', 'email', 'username', 'is_premium', 'created_at']
        read_only_fields = ['id', 'is_premium', 'created_at']


class StudentProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = StudentProfile
        fields = [
            'target_overall_band', 'target_writing_band', 'target_speaking_band',
            'target_reading_band', 'target_listening_band', 'exam_date',
            'current_level', 'daily_goal_minutes', 'streak_count'
        ]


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


class TestResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestResult
        fields = '__all__'
        read_only_fields = ['user', 'created_at']


class PlacementDiagnosticSubmissionSerializer(serializers.Serializer):
    session_id = serializers.CharField(required=False, default='')
    target_band = serializers.FloatField(required=False, default=7.5)
    user_answers = serializers.DictField(
        child=serializers.IntegerField(),
        help_text="Map of question_id to selected_option_index"
    )


class PlacementDiagnosticResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlacementDiagnosticResult
        fields = '__all__'
        read_only_fields = ['id', 'user', 'created_at']


class SubscriptionVerificationSerializer(serializers.Serializer):
    receipt_data = serializers.CharField(required=True)
    original_transaction_id = serializers.CharField(required=False, allow_blank=True)


class MockExamQuestionSerializer(serializers.ModelSerializer):
    class Meta:
        model = MockExamQuestionModel
        fields = '__all__'


class MockExamSectionSerializer(serializers.ModelSerializer):
    questions = MockExamQuestionSerializer(many=True, read_only=True)

    class Meta:
        model = MockExamSectionModel
        fields = '__all__'


class MockExamPaperSerializer(serializers.ModelSerializer):
    sections = MockExamSectionSerializer(many=True, read_only=True)

    class Meta:
        model = MockExamPaperModel
        fields = '__all__'


class MockExamSubmissionSerializer(serializers.Serializer):
    exam_paper_id = serializers.CharField(required=True)
    exam_type = serializers.CharField(required=False, default='academic')
    time_taken_seconds = serializers.IntegerField(required=False, default=0)
    user_answers = serializers.DictField(child=serializers.CharField(), required=True)


class MockExamResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = MockExamResultModel
        fields = '__all__'
        read_only_fields = ['id', 'user', 'created_at']


class ReadingLessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReadingLessonModel
        fields = '__all__'


class PodcastLessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = PodcastLessonModel
        fields = '__all__'


class SentenceBuilderPromptSerializer(serializers.ModelSerializer):
    word_details = WordBankItemSerializer(source='word_item', read_only=True)

    class Meta:
        model = SentenceBuilderPromptModel
        fields = '__all__'


class SentenceBuilderSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SentenceBuilderSubmissionModel
        fields = '__all__'
        read_only_fields = ['id', 'user', 'created_at']


class UserLearningMemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = UserLearningMemory
        fields = '__all__'
        read_only_fields = ['user', 'updated_at']


class PracticeAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PracticeAttempt
        fields = '__all__'
        read_only_fields = ['id', 'user', 'accuracy_rate', 'created_at']


class PracticeAttemptLogInputSerializer(serializers.Serializer):
    module_type = serializers.CharField(required=True, help_text="One of 10 practice types: reading, listening, writing, speaking, grammar, flashcard, sentence_builder, mock_exam, diagnostic, podcast")
    score = serializers.FloatField(required=True)
    max_score = serializers.FloatField(required=False, default=10.0)
    time_spent_seconds = serializers.IntegerField(required=False, default=0)
    skill = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    band_score = serializers.FloatField(required=False, allow_null=True)
    correct_answers = serializers.IntegerField(required=False, default=0)
    total_questions = serializers.IntegerField(required=False, default=0)
    weakness_tags = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    metadata = serializers.DictField(required=False, default=dict)


class SkillGrowthCurveSerializer(serializers.Serializer):
    skill = serializers.CharField()
    baseline_band = serializers.FloatField()
    current_band = serializers.FloatField()
    target_band = serializers.FloatField()
    growth_rate_pct = serializers.FloatField()
    status = serializers.CharField() # improving, stable, needs_focus


class WeaknessMatrixItemSerializer(serializers.Serializer):
    topic = serializers.CharField()
    skill = serializers.CharField()
    error_count = serializers.IntegerField()
    severity = serializers.CharField() # High, Medium, Low
    remediation_action = serializers.CharField()


class ProgressOverviewResponseSerializer(serializers.Serializer):
    overall_estimated_band = serializers.FloatField()
    target_overall_band = serializers.FloatField()
    band_breakdown = serializers.DictField(child=serializers.FloatField())
    skill_growth_curves = SkillGrowthCurveSerializer(many=True)
    accuracy_rates = serializers.DictField()
    weakness_matrix = WeaknessMatrixItemSerializer(many=True)
    study_stats = serializers.DictField()


class DailyTrendPointSerializer(serializers.Serializer):
    date = serializers.CharField()
    overall_band = serializers.FloatField()
    reading_band = serializers.FloatField()
    listening_band = serializers.FloatField()
    writing_band = serializers.FloatField()
    speaking_band = serializers.FloatField()
    accuracy_rate = serializers.FloatField()
    attempts_count = serializers.IntegerField()
    time_spent_seconds = serializers.IntegerField()


class ProgressTrendsResponseSerializer(serializers.Serializer):
    timeframe = serializers.CharField()
    band_velocity_per_week = serializers.FloatField()
    estimated_days_to_target = serializers.IntegerField()
    daily_trends = DailyTrendPointSerializer(many=True)
    historical_milestones = serializers.ListField(child=serializers.CharField())



class AchievementSerializer(serializers.ModelSerializer):
    class Meta:
        model = AchievementModel
        fields = '__all__'


class UserAchievementSerializer(serializers.ModelSerializer):
    achievement_details = AchievementSerializer(source='achievement', read_only=True)

    class Meta:
        model = UserAchievementModel
        fields = '__all__'
        read_only_fields = ['user', 'unlocked_at']


class CurriculumStageSerializer(serializers.ModelSerializer):
    class Meta:
        model = CurriculumStage
        fields = '__all__'


class CurriculumTopicNodeSerializer(serializers.ModelSerializer):
    stage_details = CurriculumStageSerializer(source='stage', read_only=True)
    user_status = serializers.SerializerMethodField()

    class Meta:
        model = CurriculumTopicNode
        fields = [
            'id', 'stage', 'stage_details', 'title', 'description',
            'skill_category', 'order_index', 'cefr_level', 'target_band',
            'is_unlocked_by_default', 'prerequisite_node_ids',
            'learning_objectives', 'estimated_minutes', 'user_status', 'created_at'
        ]

    def get_user_status(self, obj):
        request = self.context.get('request')
        if not request or not hasattr(request, 'user') or not request.user.is_authenticated:
            return {'unlocked': obj.is_unlocked_by_default, 'progress_percentage': 0.0, 'status': 'locked'}
        
        if obj.is_unlocked_by_default:
            return {'unlocked': True, 'progress_percentage': 50.0, 'status': 'in_progress'}
        return {'unlocked': True, 'progress_percentage': 0.0, 'status': 'unlocked'}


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


class LearningPathTaskSerializer(serializers.Serializer):
    id = serializers.CharField()
    module_type = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    duration_minutes = serializers.IntegerField()
    target_objective = serializers.CharField()
    is_completed = serializers.BooleanField()
    action_route = serializers.CharField()


class LearningPathPlanSerializer(serializers.Serializer):
    date = serializers.CharField()
    focus_skill = serializers.CharField()
    daily_goal_minutes = serializers.IntegerField()
    tasks = LearningPathTaskSerializer(many=True)
    total_estimated_minutes = serializers.IntegerField()
    completed_tasks_count = serializers.IntegerField()
    total_tasks_count = serializers.IntegerField()
    completion_percentage = serializers.FloatField()


class LearningPathTodaySerializer(serializers.Serializer):
    today = LearningPathPlanSerializer()
    tomorrow = LearningPathPlanSerializer()


class DayStreakInfoSerializer(serializers.Serializer):
    day = serializers.CharField()
    date = serializers.CharField()
    is_active = serializers.BooleanField()
    is_today = serializers.BooleanField()
    is_future = serializers.BooleanField()
    is_frozen = serializers.BooleanField()


class StreakInfoSerializer(serializers.Serializer):
    streak_count = serializers.IntegerField()
    is_active_today = serializers.BooleanField()
    last_active_date = serializers.CharField(allow_null=True)
    streak_freeze_count = serializers.IntegerField()
    streak_freeze_available = serializers.BooleanField()
    last_freeze_used_date = serializers.CharField(allow_null=True)
    freeze_protected_yesterday = serializers.BooleanField()
    weekly_breakdown = DayStreakInfoSerializer(many=True)
    weekly_active_days_count = serializers.IntegerField()


class MilestoneBadgeSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    badge_icon = serializers.CharField()
    category = serializers.CharField()
    is_unlocked = serializers.BooleanField()
    unlocked_at = serializers.CharField(allow_null=True)
    progress_percentage = serializers.FloatField()
    current_value = serializers.IntegerField()
    target_value = serializers.IntegerField()


class MotivationalCardSerializer(serializers.Serializer):
    id = serializers.CharField()
    title = serializers.CharField()
    message = serializers.CharField()
    card_type = serializers.CharField()
    icon_name = serializers.CharField()
    accent_color = serializers.CharField()
    action_label = serializers.CharField()


class AchievementMotivationOverviewSerializer(serializers.Serializer):
    streak_info = StreakInfoSerializer()
    unlocked_badges = MilestoneBadgeSerializer(many=True)
    locked_badges = MilestoneBadgeSerializer(many=True)
    motivational_cards = MotivationalCardSerializer(many=True)




