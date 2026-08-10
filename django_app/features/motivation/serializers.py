from rest_framework import serializers


class DayStreakInfoSerializer(serializers.Serializer):
    day = serializers.CharField()
    date = serializers.CharField()
    is_active = serializers.BooleanField()
    is_today = serializers.BooleanField()
    is_future = serializers.BooleanField()


class StreakInfoSerializer(serializers.Serializer):
    is_active_today = serializers.BooleanField()
    last_active_date = serializers.CharField(allow_null=True)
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
