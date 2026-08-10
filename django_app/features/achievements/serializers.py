from rest_framework import serializers
from .models import AchievementModel, UserAchievementModel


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
