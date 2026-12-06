from rest_framework import serializers
from .models import SentenceBuilderPromptModel, SentenceBuilderSubmissionModel


class FreeSentenceSerializer(serializers.Serializer):
    sentence = serializers.CharField(max_length=1000)


class SentenceBuilderPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = SentenceBuilderPromptModel
        fields = '__all__'


class SentenceBuilderSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = SentenceBuilderSubmissionModel
        fields = '__all__'
        read_only_fields = ['user']
