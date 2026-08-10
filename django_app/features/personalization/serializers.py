from rest_framework import serializers
from .models import UserLearningMemory


class UserLearningMemorySerializer(serializers.ModelSerializer):
    class Meta:
        model = UserLearningMemory
        fields = '__all__'
        read_only_fields = ['user', 'updated_at']
