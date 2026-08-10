from rest_framework import serializers
from .models import LearningEvent, AnalyticsDailySummary


class LearningEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = LearningEvent
        fields = '__all__'


class AnalyticsDailySummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = AnalyticsDailySummary
        fields = '__all__'
