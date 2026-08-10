from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .services import RecommendationEngine, ContentRecommendationEngine
from .serializers import ContentRecommendationItemSerializer, ContentRecommendationResponseSerializer


class RecommendationEngineViewSet(viewsets.ViewSet):
    """
    Recommendation Engine API ViewSet providing 5-tier prioritized recommendations (/api/v1/recommendations).
    """
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        """
        GET /api/v1/recommendations
        """
        engine = RecommendationEngine(request.user)
        rec_data = engine.generate_recommendations()
        return Response(rec_data, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'])
    def prioritized(self, request):
        """
        GET /api/v1/recommendations/prioritized
        """
        engine = RecommendationEngine(request.user)
        rec_data = engine.generate_recommendations()
        return Response({
            'status': 'success',
            'summary': rec_data['summary'],
            'recommendations': rec_data['prioritized_list']
        }, status=status.HTTP_200_OK)


class ContentRecommendationViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    def list(self, request):
        limit = int(request.query_params.get('limit_per_skill', 5))
        engine = ContentRecommendationEngine(request.user)
        data = engine.recommend_content(limit_per_skill=limit)
        
        serializer = ContentRecommendationResponseSerializer(data)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def by_skill(self, request):
        skill = request.query_params.get('skill', 'vocabulary')
        limit = int(request.query_params.get('limit', 10))
        
        engine = ContentRecommendationEngine(request.user)
        items = engine.recommend_for_skill(skill, limit=limit)
        
        serializer = ContentRecommendationItemSerializer(items, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def next(self, request):
        module_type = request.query_params.get('module_type', 'vocabulary')
        engine = ContentRecommendationEngine(request.user)
        item = engine.get_next_content(module_type)
        
        if not item:
            return Response({'detail': 'No content available.'}, status=status.HTTP_404_NOT_FOUND)
            
        serializer = ContentRecommendationItemSerializer(item)
        return Response(serializer.data)
