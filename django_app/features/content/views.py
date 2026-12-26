from rest_framework import viewsets
from rest_framework.response import Response
from rest_framework.decorators import action

from .services import ContentRegistryService
from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository
from django_app.features.writing.models import WritingPromptModel
from django_app.features.writing.serializers import WritingPromptSerializer
from django_app.features.speaking.models import SpeakingPromptModel
from django_app.features.speaking.serializers import SpeakingPromptSerializer


def _prompt_queryset(model):
    if graph_backend_enabled():
        return GraphRepository(model).all(order_by=model._meta.ordering or None)
    return model.objects.all()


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
        prompts = _prompt_queryset(WritingPromptModel)
        return Response(WritingPromptSerializer(prompts, many=True).data)

    @action(detail=False, methods=['get'], url_path='speaking-prompts')
    def speaking_prompts(self, request):
        """
        GET /api/v1/content/speaking-prompts/ -> list speaking prompts
        """
        prompts = _prompt_queryset(SpeakingPromptModel)
        return Response(SpeakingPromptSerializer(prompts, many=True).data)
