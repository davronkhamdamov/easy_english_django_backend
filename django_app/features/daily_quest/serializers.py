from rest_framework import serializers


class DailyQuestSerializer(serializers.Serializer):
    id = serializers.CharField()
    date = serializers.CharField()
    quest_type = serializers.CharField()
    title = serializers.CharField()
    subtitle = serializers.CharField()
    paper_id = serializers.CharField()
    target_id = serializers.CharField(allow_blank=True)
    action_route = serializers.CharField()
    is_completed = serializers.BooleanField()
    completed_at = serializers.CharField(allow_null=True)


class DayStreakInfoSerializer(serializers.Serializer):
    day = serializers.CharField()
    date = serializers.CharField()
    is_active = serializers.BooleanField()
    is_today = serializers.BooleanField()
    is_future = serializers.BooleanField()
    is_frozen = serializers.BooleanField(default=False)


class DailyQuestStreakSerializer(serializers.Serializer):
    streak_count = serializers.IntegerField()
    longest_streak = serializers.IntegerField()
    is_active_today = serializers.BooleanField()
    last_active_date = serializers.CharField(allow_null=True)
    streak_freeze_count = serializers.IntegerField()
    streak_freeze_available = serializers.BooleanField()
    weekly_breakdown = DayStreakInfoSerializer(many=True)
    weekly_active_days_count = serializers.IntegerField()


class DailyQuestResponseSerializer(serializers.Serializer):
    quest = DailyQuestSerializer()
    streak = DailyQuestStreakSerializer()
