from rest_framework import serializers
from .models import SpeakingPromptModel


class SpeakingPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = SpeakingPromptModel
        fields = '__all__'
