from rest_framework import serializers
from .models import SentenceBuilderPromptModel, SentenceBuilderSubmissionModel


class SentenceBuilderPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = SentenceBuilderPromptModel
        fields = '__all__'


class SentenceBuilderSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SentenceBuilderSubmissionModel
        fields = '__all__'
