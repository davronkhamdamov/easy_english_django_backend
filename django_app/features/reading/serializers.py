from rest_framework import serializers
from .models import ReadingLessonModel


class ReadingLessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReadingLessonModel
        fields = '__all__'
