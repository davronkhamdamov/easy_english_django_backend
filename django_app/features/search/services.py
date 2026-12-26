from django.db.models import Q
from django.core.paginator import Paginator

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

try:
    from django.contrib.postgres.search import SearchVector, SearchQuery, SearchRank, TrigramSimilarity
    HAS_POSTGRES_SEARCH = True
except ImportError:
    HAS_POSTGRES_SEARCH = False

from django_app.features.vocabulary.models import WordBankItem
from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.assessment.models import MockExamPaperModel
from django_app.features.curriculum.models import CurriculumTopicNode
from django_app.features.writing.models import WritingPromptModel
from django_app.features.speaking.models import SpeakingPromptModel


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
            'search_fields': ['title', 'description', 'category', 'markdown_content'],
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

        if graph_backend_enabled():
            return cls._search_by_model_graph(config, query, limit)
        
        qs = model_class.objects.all()
        if model_class is WordBankItem:
            qs = qs.filter(owner__isnull=True)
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
    def _search_by_model_graph(cls, config, query, limit=20):
        if not query:
            return []
        model_class = config['model']
        repository = GraphRepository(model_class)
        matched = {}
        for field in config['search_fields']:
            lookups = {f'{field}__icontains': query}
            if model_class is WordBankItem:
                lookups['owner__isnull'] = True
            rows = repository.filter(limit=limit, **lookups)
            for obj in rows:
                if obj.pk in matched:
                    continue
                matched[obj.pk] = cls._format_result(
                    obj, config, 1.0 / (len(matched) + 1)
                )
                if len(matched) >= limit:
                    break
            if len(matched) >= limit:
                break
        return list(matched.values())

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

        if graph_backend_enabled():
            words = GraphRepository(WordBankItem).filter(
                word__istartswith=query, owner__isnull=True, limit=limit
            )
            grammar = GraphRepository(GrammarTopicModel).filter(
                title__istartswith=query, limit=limit
            )
            suggestions = [word.word for word in words] + [topic.title for topic in grammar]
            return list(dict.fromkeys(suggestions))[:limit]
            
        suggestions = []
        
        words = WordBankItem.objects.filter(word__istartswith=query, owner__isnull=True).values_list('word', flat=True)[:limit]
        suggestions.extend(list(words))
        
        grammar = GrammarTopicModel.objects.filter(title__istartswith=query).values_list('title', flat=True)[:limit]
        suggestions.extend(list(grammar))
        
        return list(dict.fromkeys(suggestions))[:limit]
