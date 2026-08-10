from rest_framework import serializers
from .models import WritingPromptModel


class WritingPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = WritingPromptModel
        fields = '__all__'
