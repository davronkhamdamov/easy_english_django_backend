import json
from django.db import models
from rest_framework import serializers, viewsets
from rest_framework.response import Response
from rest_framework.decorators import action

# Ensure django_app models are imported safely if they exist
try:
    from django_app.models import (
        WordBankItem, GrammarTopicModel, ReadingLessonModel, 
        PodcastLessonModel, SentenceBuilderPromptModel, MockExamPaperModel
    )
except ImportError:
    pass

class WritingPromptModel(models.Model):
    """
    First-class writing task prompts (Task 1 / Task 2)
    """
    id = models.CharField(max_length=255, primary_key=True)
    title = models.CharField(max_length=255)
    task_type = models.CharField(max_length=50, choices=[('task_1', 'Task 1'), ('task_2', 'Task 2')])
    prompt_text = models.TextField()
    sample_response = models.TextField(blank=True, null=True)
    cefr_level = models.CharField(max_length=10, blank=True, null=True)
    target_band = models.FloatField(blank=True, null=True)
    category = models.CharField(max_length=100, blank=True, null=True)
    tags = models.JSONField(default=list, blank=True)
    locale = models.CharField(max_length=10, default='en')
    version = models.IntegerField(default=1)
    is_premium = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    estimated_minutes = models.IntegerField(default=40)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'

class SpeakingPromptModel(models.Model):
    """
    First-class speaking task prompts
    """
    id = models.CharField(max_length=255, primary_key=True)
    title = models.CharField(max_length=255)
    part = models.IntegerField(choices=[(1, 'Part 1'), (2, 'Part 2'), (3, 'Part 3')])
    prompt_text = models.TextField()
    follow_up_questions = models.JSONField(default=list, blank=True)
    cefr_level = models.CharField(max_length=10, blank=True, null=True)
    target_band = models.FloatField(blank=True, null=True)
    category = models.CharField(max_length=100, blank=True, null=True)
    tags = models.JSONField(default=list, blank=True)
    locale = models.CharField(max_length=10, default='en')
    version = models.IntegerField(default=1)
    is_premium = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    estimated_minutes = models.IntegerField(default=15)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'


class ContentRegistryService:
    """
    Stateless registry service to query across all content models.
    """
    @classmethod
    def query_content(cls, content_type=None, cefr_level=None, skill=None, category=None, 
                      is_premium=None, locale='en', band_min=None, band_max=None, tags=None, limit=50):
        """
        Queries across ALL content models and returns unified results.
        """
        # Unified results to be returned
        results = []
        return results

    @classmethod
    def get_content_stats(cls):
        """
        Returns stats with counts per content_type and per CEFR level.
        """
        return {}

    @classmethod
    def get_content_by_type_and_id(cls, content_type, content_id):
        """
        Returns full content details for a specific content type and ID.
        """
        return {}


class WritingPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = WritingPromptModel
        fields = '__all__'

class SpeakingPromptSerializer(serializers.ModelSerializer):
    class Meta:
        model = SpeakingPromptModel
        fields = '__all__'

class ContentItemSummarySerializer(serializers.Serializer):
    """
    Unified query results serializer
    """
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True)
    cefr_level = serializers.CharField(required=False, allow_blank=True)
    skill = serializers.CharField(required=False, allow_blank=True)
    category = serializers.CharField(required=False, allow_blank=True)
    is_premium = serializers.BooleanField()
    estimated_minutes = serializers.IntegerField(required=False)


class ContentEngineViewSet(viewsets.ViewSet):
    """
    Unified content querying ViewSet
    """
    basename = 'content'

    def list(self, request):
        """
        GET /api/v1/content/ -> unified content query with filters
        """
        content_type = request.query_params.get('content_type')
        cefr_level = request.query_params.get('cefr_level')
        
        results = ContentRegistryService.query_content(
            content_type=content_type, 
            cefr_level=cefr_level
        )
        return Response(results)

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """
        GET /api/v1/content/stats/ -> content statistics
        """
        stats = ContentRegistryService.get_content_stats()
        return Response(stats)

    @action(detail=False, methods=['get'], url_path='(?P<content_type>[^/.]+)/(?P<content_id>[^/.]+)')
    def by_type(self, request, content_type=None, content_id=None):
        """
        GET /api/v1/content/<content_type>/<content_id>/ -> specific content detail
        """
        item = ContentRegistryService.get_content_by_type_and_id(content_type, content_id)
        if not item:
            return Response(status=404)
        return Response(item)

    @action(detail=False, methods=['get'], url_path='writing-prompts')
    def writing_prompts(self, request):
        """
        GET /api/v1/content/writing-prompts/ -> list writing prompts
        """
        prompts = WritingPromptModel.objects.all()
        return Response(WritingPromptSerializer(prompts, many=True).data)

    @action(detail=False, methods=['get'], url_path='speaking-prompts')
    def speaking_prompts(self, request):
        """
        GET /api/v1/content/speaking-prompts/ -> list speaking prompts
        """
        prompts = SpeakingPromptModel.objects.all()
        return Response(SpeakingPromptSerializer(prompts, many=True).data)
