from rest_framework import viewsets, permissions
from rest_framework.response import Response
from rest_framework.decorators import action

from .services import SearchEngineService
from .serializers import SearchResponseSerializer


class UnifiedSearchViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]
    basename = 'search'

    def list(self, request):
        query = request.query_params.get('q', '')
        content_type = request.query_params.get('content_type')
        cefr_level = request.query_params.get('cefr_level')
        skill = request.query_params.get('skill')
        band_min = request.query_params.get('band_min')
        band_max = request.query_params.get('band_max')
        category = request.query_params.get('category')
        difficulty = request.query_params.get('difficulty')
        is_premium = request.query_params.get('is_premium')
        
        try:
            page = int(request.query_params.get('page', 1))
            page_size = int(request.query_params.get('page_size', 20))
        except ValueError:
            page = 1
            page_size = 20

        results = SearchEngineService.search(
            query=query,
            content_type=content_type,
            cefr_level=cefr_level,
            skill=skill,
            band_min=band_min,
            band_max=band_max,
            category=category,
            difficulty=difficulty,
            is_premium=is_premium,
            page=page,
            page_size=page_size
        )
        
        serializer = SearchResponseSerializer(results)
        return Response(serializer.data)

    @action(detail=False, methods=['GET'])
    def suggest(self, request):
        query = request.query_params.get('q', '')
        try:
            limit = int(request.query_params.get('limit', 5))
        except ValueError:
            limit = 5
            
        suggestions = SearchEngineService.suggest(query, limit)
        return Response({'suggestions': suggestions})
