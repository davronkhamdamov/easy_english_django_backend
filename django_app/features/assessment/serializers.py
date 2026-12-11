from rest_framework import serializers
from .models import (
    TestResult, PlacementDiagnosticResult, MockExamPaperModel,
    MockExamSectionModel, MockExamQuestionModel, MockExamResultModel
)


class TestResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = TestResult
        fields = '__all__'
        read_only_fields = ['user', 'created_at']


class PlacementDiagnosticSubmissionSerializer(serializers.Serializer):
    session_id = serializers.CharField(required=False, default='')
    target_band = serializers.FloatField(required=False, default=7.5, min_value=1, max_value=9)
    user_answers = serializers.DictField(
        child=serializers.IntegerField(),
        help_text="Map of question_id to selected_option_index"
    )


class PlacementDiagnosticResultSerializer(serializers.ModelSerializer):
    class Meta:
        model = PlacementDiagnosticResult
        fields = '__all__'
        read_only_fields = ['id', 'user', 'created_at']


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
    time_taken_seconds = serializers.IntegerField(required=False, default=0, min_value=0, max_value=86400)
    user_answers = serializers.DictField(child=serializers.CharField(), required=True)


class MockExamResultSerializer(serializers.ModelSerializer):
    answer_analysis = serializers.SerializerMethodField()

    def get_answer_analysis(self, obj):
        return (obj.detailed_feedback or {}).get('answer_analysis', [])

    class Meta:
        model = MockExamResultModel
        fields = '__all__'
        read_only_fields = ['id', 'user', 'created_at', 'client_event_id']


class AssessmentSubmissionSerializer(serializers.Serializer):
    """
    Input serializer for evaluating assessments
    """
    module_type = serializers.CharField()
    content_id = serializers.CharField()
    user_answers = serializers.JSONField()
    metadata = serializers.JSONField(required=False, default=dict)
    time_spent_seconds = serializers.IntegerField(required=False, default=0, min_value=0, max_value=86400)


class AssessmentResultSerializer(serializers.Serializer):
    """
    Output serializer for standardized assessment results
    """
    module_type = serializers.CharField()
    content_id = serializers.CharField()
    score = serializers.FloatField(allow_null=True)
    max_score = serializers.FloatField()
    accuracy_rate = serializers.FloatField(allow_null=True)
    band_score = serializers.FloatField(allow_null=True)
    sub_scores = serializers.JSONField()
    feedback = serializers.JSONField()
    weakness_tags = serializers.ListField(child=serializers.CharField())
    metadata = serializers.JSONField()
