from rest_framework import serializers, viewsets
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from django.db.models import Q
from django.core.paginator import Paginator

try:
    from django.contrib.postgres.search import SearchVector, SearchQuery, SearchRank, TrigramSimilarity
    HAS_POSTGRES_SEARCH = True
except ImportError:
    HAS_POSTGRES_SEARCH = False

from django_app.models import (
    WordBankItem, GrammarTopicModel, ReadingLessonModel, 
    PodcastLessonModel, SentenceBuilderPromptModel, 
    MockExamPaperModel, CurriculumTopicNode
)
from django_app.engines.content_engine import WritingPromptModel, SpeakingPromptModel

class SearchEngineService:
    
    MODEL_CONFIGS = [
        {
            'model': WordBankItem,
            'content_type': 'vocabulary',
            'skill': 'vocabulary',
            'search_fields': ['word', 'meanings', 'synonyms'],
            'title_field': 'word',
            'desc_field': 'meanings',
            'cefr_field': 'cefr_level',
        },
        {
            'model': GrammarTopicModel,
            'content_type': 'grammar',
            'skill': 'grammar',
            'search_fields': ['title', 'description'],
            'title_field': 'title',
            'desc_field': 'description',
            'cefr_field': 'cefr_level',
        },
        {
            'model': ReadingLessonModel,
            'content_type': 'reading',
            'skill': 'reading',
            'search_fields': ['title', 'passage_text'],
            'title_field': 'title',
            'desc_field': 'passage_text',
            'cefr_field': 'cefr_level',
            'skill_category_field': 'skill_category',
        },
        {
            'model': PodcastLessonModel,
            'content_type': 'listening',
            'skill': 'listening',
            'search_fields': ['title', 'topic', 'vocabulary_notes'],
            'title_field': 'title',
            'desc_field': 'topic',
        },
        {
            'model': SentenceBuilderPromptModel,
            'content_type': 'writing_sentence',
            'skill': 'writing',
            'search_fields': ['prompt_instructions', 'grammar_focus'],
            'title_field': 'grammar_focus',
            'desc_field': 'prompt_instructions',
        },
        {
            'model': MockExamPaperModel,
            'content_type': 'mock_exam',
            'skill': 'mixed',
            'search_fields': ['title', 'description'],
            'title_field': 'title',
            'desc_field': 'description',
            'difficulty_field': 'difficulty',
        },
        {
            'model': CurriculumTopicNode,
            'content_type': 'curriculum',
            'skill': 'mixed',
            'search_fields': ['title', 'description'],
            'title_field': 'title',
            'desc_field': 'description',
            'cefr_field': 'cefr_level',
            'skill_category_field': 'skill_category',
        },
        {
            'model': WritingPromptModel,
            'content_type': 'writing',
            'skill': 'writing',
            'search_fields': ['title', 'prompt_text'],
            'title_field': 'title',
            'desc_field': 'prompt_text',
            'cefr_field': 'cefr_level',
        },
        {
            'model': SpeakingPromptModel,
            'content_type': 'speaking',
            'skill': 'speaking',
            'search_fields': ['title', 'prompt_text'],
            'title_field': 'title',
            'desc_field': 'prompt_text',
            'cefr_field': 'cefr_level',
        }
    ]

    @classmethod
    def search(cls, query, content_type=None, cefr_level=None, skill=None, 
               band_min=None, band_max=None, category=None, difficulty=None, 
               is_premium=None, page=1, page_size=20):
        
        all_results = []
        
        for config in cls.MODEL_CONFIGS:
            if content_type and config['content_type'] != content_type:
                continue
            if skill and config['skill'] != skill and config.get('skill_category_field') != skill:
                continue
                
            model_results = cls.search_by_model(config, query, limit=50)
            
            for res in model_results:
                if cefr_level and res.get('cefr_level') != cefr_level:
                    continue
                if difficulty and res.get('metadata', {}).get('difficulty') != difficulty:
                    continue
                
                all_results.append(res)
                
        all_results.sort(key=lambda x: x.get('relevance_score', 0), reverse=True)
        
        paginator = Paginator(all_results, page_size)
        try:
            page_obj = paginator.page(page)
            results_page = page_obj.object_list
        except Exception:
            results_page = []
            
        return {
            'results': results_page,
            'total_count': len(all_results),
            'page': page,
            'page_size': page_size,
            'query': query
        }

    @classmethod
    def search_by_model(cls, config, query, limit=20):
        model_class = config['model']
        search_fields = config['search_fields']
        
        qs = model_class.objects.all()
        results = []
        
        if not query:
            return results
            
        success = False
        if HAS_POSTGRES_SEARCH:
            try:
                vector = SearchVector(*search_fields)
                search_query = SearchQuery(query)
                qs_fts = qs.annotate(rank=SearchRank(vector, search_query)).filter(rank__gte=0.1).order_by('-rank')[:limit]
                
                for obj in qs_fts:
                    results.append(cls._format_result(obj, config, obj.rank))
                
                if results:
                    success = True
            except Exception:
                pass
                
        if HAS_POSTGRES_SEARCH and not success and len(search_fields) > 0:
            try:
                primary_field = search_fields[0]
                qs_tri = qs.annotate(similarity=TrigramSimilarity(primary_field, query)).filter(similarity__gt=0.1).order_by('-similarity')[:limit]
                
                for obj in qs_tri:
                    results.append(cls._format_result(obj, config, obj.similarity))
                    
                if results:
                    success = True
            except Exception:
                pass
                
        if not success:
            q_objects = Q()
            for field in search_fields:
                q_objects |= Q(**{f"{field}__icontains": query})
                
            qs_fallback = qs.filter(q_objects)[:limit]
            for idx, obj in enumerate(qs_fallback):
                relevance = 1.0 / (idx + 1)
                results.append(cls._format_result(obj, config, relevance))
                
        return results

    @classmethod
    def _format_result(cls, obj, config, relevance_score):
        title = getattr(obj, config.get('title_field'), '')
        if isinstance(title, list) and title:
            title = str(title[0])
        elif isinstance(title, list):
            title = ''
            
        desc = getattr(obj, config.get('desc_field'), '')
        if isinstance(desc, list) and desc:
            desc = str(desc[0])
        elif isinstance(desc, list):
            desc = ''
            
        return {
            'content_type': config['content_type'],
            'id': str(obj.id) if hasattr(obj, 'id') else '',
            'title': str(title)[:100] if title else '',
            'description': str(desc)[:200] if desc else '',
            'cefr_level': getattr(obj, config.get('cefr_field', ''), None) if config.get('cefr_field') else None,
            'skill': getattr(obj, config.get('skill_category_field', ''), config['skill']) if config.get('skill_category_field') else config['skill'],
            'relevance_score': float(relevance_score),
            'highlight': '',
            'metadata': {
                'difficulty': getattr(obj, config.get('difficulty_field', ''), None) if config.get('difficulty_field') else None,
            }
        }

    @classmethod
    def suggest(cls, query, limit=5):
        if not query or len(query) < 2:
            return []
            
        suggestions = []
        
        words = WordBankItem.objects.filter(word__istartswith=query).values_list('word', flat=True)[:limit]
        suggestions.extend(list(words))
        
        grammar = GrammarTopicModel.objects.filter(title__istartswith=query).values_list('title', flat=True)[:limit]
        suggestions.extend(list(grammar))
        
        return list(dict.fromkeys(suggestions))[:limit]


class SearchResultSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    cefr_level = serializers.CharField(allow_null=True, required=False)
    skill = serializers.CharField()
    relevance_score = serializers.FloatField()
    highlight = serializers.CharField(allow_blank=True, required=False)
    metadata = serializers.DictField()

class SearchResponseSerializer(serializers.Serializer):
    results = SearchResultSerializer(many=True)
    total_count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    query = serializers.CharField()

class UnifiedSearchViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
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
