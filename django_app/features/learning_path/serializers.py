from rest_framework import serializers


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
