import datetime
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q
from rest_framework.permissions import IsAuthenticated

from django_app.models import (
    User,
    StudentProfile,
    WordBankItem,
    GrammarTopicModel,
    UserGrammarTopicProgress,
    ReadingLessonModel,
    PodcastLessonModel,
    SentenceBuilderPromptModel,
    MockExamPaperModel,
    CurriculumStage,
    CurriculumTopicNode,
    VocabularyKnowledgeNode,
    VocabularyMastery,
    UserLearningMemory,
    PracticeAttempt,
    GrammarMistakeHistory
)
from django_app.engines.content_engine import WritingPromptModel, SpeakingPromptModel

class ContentRecommendationItemSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    cefr_level = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    target_band = serializers.FloatField(required=False, allow_null=True)
    skill = serializers.CharField()
    reason = serializers.CharField()
    priority = serializers.IntegerField(default=5)
    estimated_minutes = serializers.IntegerField(required=False, default=10)
    metadata = serializers.DictField(required=False, default=dict)

class ContentRecommendationResponseSerializer(serializers.Serializer):
    user_context = serializers.DictField()
    recommendations = serializers.DictField()
    total_items = serializers.IntegerField()
    generated_at = serializers.DateTimeField()

class ContentRecommendationEngine:
    """
    Stateless service that provides specific content recommendations for a user.
    """
    def __init__(self, user):
        self.user = user
        self.profile = None
        self.memory = None
        self.focus_skill = None
        
        try:
            self.profile = StudentProfile.objects.get(user=user)
        except StudentProfile.DoesNotExist:
            pass
            
        try:
            self.memory = UserLearningMemory.objects.get(user=user)
        except UserLearningMemory.DoesNotExist:
            pass

    def _get_optimal_difficulty_band(self, skill):
        base_band = 5.0
        if self.profile and self.profile.current_level:
            try:
                base_band = float(self.profile.current_level)
            except ValueError:
                pass
        
        if self.memory and self.memory.skill_mastery_vector:
            skill_mastery = self.memory.skill_mastery_vector.get(skill)
            if skill_mastery is not None:
                base_band = float(skill_mastery)
                
        return min(9.0, base_band + 0.5)

    def _get_cefr_for_band(self, band):
        if band >= 8.5: return "C2"
        if band >= 7.0: return "C1"
        if band >= 5.5: return "B2"
        if band >= 4.0: return "B1"
        return "A2"

    def _get_current_stage(self, predicted_band):
        stages = CurriculumStage.objects.all()
        for stage in stages:
            if stage.target_band_min <= predicted_band <= stage.target_band_max:
                return stage.title
        return "Unknown"

    def _load_focus_skill(self):
        try:
            # Local import to avoid circular dependencies
            from django_app.views import LearningPathEngine
            plans = LearningPathEngine.generate_plans(self.user)
            if plans and "today" in plans:
                return plans["today"].get("focus_skill")
        except Exception:
            pass
        return "vocabulary"

    def recommend_content(self, limit_per_skill=5):
        """
        Generates specific content recommendations grouped by skill.
        """
        predicted_band = self.memory.predicted_overall_band if self.memory else 5.0
        target_band = self.profile.target_overall_band if self.profile else 7.0
        current_stage = self._get_current_stage(predicted_band)
        
        self.focus_skill = self._load_focus_skill()
        weak_areas = []
        if self.memory:
            weak_areas.extend(self.memory.critical_weaknesses or [])
            
        user_context = {
            'predicted_band': float(predicted_band),
            'target_band': float(target_band),
            'current_stage': current_stage,
            'focus_skill': self.focus_skill,
            'weak_areas': weak_areas,
        }
        
        recommendations = {
            'vocabulary': self._recommend_vocabulary(limit_per_skill),
            'grammar': self._recommend_grammar(limit_per_skill),
            'reading': self._recommend_reading(limit_per_skill),
            'listening': self._recommend_listening(limit_per_skill),
            'writing': self._recommend_writing(limit_per_skill),
            'speaking': self._recommend_speaking(limit_per_skill),
            'sentence_builder': self._recommend_sentence_builder(limit_per_skill),
            'mock_exam': self._recommend_mock_exam(1),
        }
        
        # Boost today's focus skill by sorting it first if returning as a list, 
        # but since we return a dict, the consumer can handle it based on user_context.focus_skill
        
        total = sum(len(items) for items in recommendations.values())
        
        return {
            'user_context': user_context,
            'recommendations': recommendations,
            'total_items': total,
            'generated_at': timezone.now().isoformat()
        }

    def recommend_for_skill(self, skill, limit=10):
        if skill == 'vocabulary': return self._recommend_vocabulary(limit)
        if skill == 'grammar': return self._recommend_grammar(limit)
        if skill == 'reading': return self._recommend_reading(limit)
        if skill == 'listening': return self._recommend_listening(limit)
        if skill == 'writing': return self._recommend_writing(limit)
        if skill == 'speaking': return self._recommend_speaking(limit)
        if skill == 'sentence_builder': return self._recommend_sentence_builder(limit)
        if skill == 'mock_exam': return self._recommend_mock_exam(limit)
        return []

    def get_next_content(self, module_type):
        items = self.recommend_for_skill(module_type, limit=1)
        return items[0] if items else None

    # Implementations for specific skills
    def _recommend_vocabulary(self, limit):
        optimal_band = self._get_optimal_difficulty_band("vocabulary")
        cefr = self._get_cefr_for_band(optimal_band)
        
        mastered_ids = VocabularyMastery.objects.filter(
            user=self.user, mastery_level__gte=3
        ).values_list('word_item_id', flat=True)
        
        items = WordBankItem.objects.filter(cefr_level=cefr).exclude(id__in=mastered_ids)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'vocabulary',
                'id': str(item.id),
                'title': item.word,
                'cefr_level': item.cefr_level,
                'reason': 'Recommended for your current level',
                'priority': 1 if self.focus_skill == 'vocabulary' else 2,
            })
        return results

    def _recommend_grammar(self, limit):
        optimal_band = self._get_optimal_difficulty_band("grammar")
        cefr = self._get_cefr_for_band(optimal_band)
        
        weak_topics = self.memory.weak_grammar_topics if self.memory and self.memory.weak_grammar_topics else []
        
        items = GrammarTopicModel.objects.filter(
            Q(id__in=weak_topics) | Q(cefr_level=cefr)
        )[:limit]
        
        results = []
        for item in items:
            reason = 'Targeted practice for weak areas' if item.id in weak_topics else 'Next step in curriculum'
            results.append({
                'content_type': 'grammar',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': item.cefr_level,
                'reason': reason,
                'priority': 1 if item.id in weak_topics else 2,
            })
        return results

    def _recommend_reading(self, limit):
        optimal_band = self._get_optimal_difficulty_band("reading")
        cefr = self._get_cefr_for_band(optimal_band)
        items = ReadingLessonModel.objects.filter(cefr_level=cefr)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'reading',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': item.cefr_level,
                'reason': 'Optimal difficulty for reading practice',
                'priority': 1 if self.focus_skill == 'reading' else 3,
            })
        return results

    def _recommend_listening(self, limit):
        # We don't have cefr_level on PodcastLessonModel in the prompt explicitly, 
        # but we can query all or by difficulty if it exists. Assuming it might not have cefr_level,
        # we just query by some generic logic or order by id.
        items = PodcastLessonModel.objects.all()[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'listening',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'reason': 'Listening practice',
                'priority': 1 if self.focus_skill == 'listening' else 3,
            })
        return results

    def _recommend_writing(self, limit):
        target_band = self.profile.target_overall_band if self.profile else 7.0
        items = WritingPromptModel.objects.filter(target_band__lte=target_band+0.5)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'writing',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'target_band': item.target_band,
                'reason': 'Matches your target band',
                'priority': 1 if self.focus_skill == 'writing' else 3,
            })
        return results

    def _recommend_speaking(self, limit):
        target_band = self.profile.target_overall_band if self.profile else 7.0
        items = SpeakingPromptModel.objects.filter(target_band__lte=target_band+0.5)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'speaking',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'target_band': item.target_band,
                'reason': 'Matches your target band',
                'priority': 1 if self.focus_skill == 'speaking' else 3,
            })
        return results

    def _recommend_sentence_builder(self, limit):
        items = SentenceBuilderPromptModel.objects.all()[:limit]
        results = []
        for item in items:
            results.append({
                'content_type': 'sentence_builder',
                'id': str(item.id),
                'title': item.id,
                'reason': 'Sentence construction practice',
                'priority': 3,
            })
        return results

    def _recommend_mock_exam(self, limit):
        # Check recent attempts
        recent = PracticeAttempt.objects.filter(
            user=self.user, 
            practice_type='mock_exam',
            created_at__gte=timezone.now() - datetime.timedelta(days=7)
        ).exists()
        
        if recent:
            return []
            
        items = MockExamPaperModel.objects.all()[:limit]
        results = []
        for item in items:
            results.append({
                'content_type': 'mock_exam',
                'id': str(item.id),
                'title': item.title,
                'reason': 'Weekly mock exam recommendation',
                'priority': 1,
            })
        return results

class ContentRecommendationViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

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
        
        # Serialize list of items
        serializer = ContentRecommendationItemSerializer(items, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def next(self, request):
        module_type = request.query_params.get('module_type', 'vocabulary')
        engine = ContentRecommendationEngine(request.user)
        item = engine.get_next_content(module_type)
        
        if not item:
            return Response({'detail': 'No content available.'}, status=404)
            
        serializer = ContentRecommendationItemSerializer(item)
        return Response(serializer.data)
