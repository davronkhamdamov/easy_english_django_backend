from rest_framework import serializers
from .models import PracticeAttempt


class PracticeAttemptSerializer(serializers.ModelSerializer):
    class Meta:
        model = PracticeAttempt
        fields = '__all__'
        read_only_fields = ['id', 'user', 'accuracy_rate', 'created_at', 'client_event_id']


class PracticeAttemptLogInputSerializer(serializers.Serializer):
    module_type = serializers.CharField(required=True, help_text="One of 10 practice types")
    score = serializers.FloatField(required=True)
    max_score = serializers.FloatField(required=False, default=10.0)
    time_spent_seconds = serializers.IntegerField(required=False, default=0, min_value=0, max_value=86400)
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
    status = serializers.CharField()  # improving, stable, needs_focus


class WeaknessMatrixItemSerializer(serializers.Serializer):
    topic = serializers.CharField()
    skill = serializers.CharField()
    error_count = serializers.IntegerField()
    severity = serializers.CharField()  # High, Medium, Low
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
