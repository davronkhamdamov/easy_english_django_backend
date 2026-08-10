from rest_framework import serializers
from .models import PodcastLessonModel


class PodcastLessonSerializer(serializers.ModelSerializer):
    class Meta:
        model = PodcastLessonModel
        fields = '__all__'
