"""
Django REST Framework URL Routing for Easy IELTS API v1.
"""

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    StudentProfileViewSet, PlacementDiagnosticViewSet, WordBankViewSet,
    VocabularyMasteryViewSet, GrammarTopicViewSet, GrammarExerciseViewSet,
    GrammarMistakeViewSet, TestResultViewSet, SubscriptionViewSet,
    MockExamViewSet, MockExamResultViewSet, ReadingLessonViewSet,
    PodcastLessonViewSet, SentenceBuilderViewSet, UserLearningMemoryViewSet,
    DashboardAnalyticsViewSet, AchievementViewSet,
    LearningPathViewSet, AchievementMotivationViewSet, RecommendationEngineViewSet
)

# 5 New Core Architecture Engine ViewSets
from .engines.content_engine import ContentEngineViewSet
from .engines.assessment_engine import AssessmentEngineViewSet
from .engines.event_analytics_engine import EventAnalyticsViewSet
from .engines.search_engine import UnifiedSearchViewSet
from .engines.content_recommendation_engine import ContentRecommendationViewSet

router = DefaultRouter()
router.register(r'profile', StudentProfileViewSet, basename='profile')
router.register(r'placement', PlacementDiagnosticViewSet, basename='placement')
router.register(r'wordbank', WordBankViewSet, basename='wordbank')
router.register(r'vocabulary', VocabularyMasteryViewSet, basename='vocabulary')
router.register(r'grammar/topics', GrammarTopicViewSet, basename='grammar-topics')
router.register(r'grammar/exercise', GrammarExerciseViewSet, basename='grammar-exercise')
router.register(r'grammar/mistakes', GrammarMistakeViewSet, basename='grammar-mistakes')
router.register(r'test-results', TestResultViewSet, basename='test-results')
router.register(r'subscription', SubscriptionViewSet, basename='subscription')
router.register(r'mock-exam', MockExamViewSet, basename='mock-exam')
router.register(r'mock-results', MockExamResultViewSet, basename='mock-results')
router.register(r'reading', ReadingLessonViewSet, basename='reading')
router.register(r'podcast', PodcastLessonViewSet, basename='podcast')
router.register(r'sentence-builder', SentenceBuilderViewSet, basename='sentence-builder')
router.register(r'memory', UserLearningMemoryViewSet, basename='memory')
router.register(r'dashboard', DashboardAnalyticsViewSet, basename='dashboard')
router.register(r'achievements', AchievementViewSet, basename='achievements')
router.register(r'learning_path', LearningPathViewSet, basename='learning_path')
router.register(r'learning-path', LearningPathViewSet, basename='learning-path-dash')
router.register(r'motivation', AchievementMotivationViewSet, basename='motivation')
router.register(r'recommendations', RecommendationEngineViewSet, basename='recommendations')

# 5 New Core Architecture Engine Routes
router.register(r'content', ContentEngineViewSet, basename='content')
router.register(r'assessment', AssessmentEngineViewSet, basename='assessment')
router.register(r'analytics', EventAnalyticsViewSet, basename='analytics')
router.register(r'search', UnifiedSearchViewSet, basename='search')
router.register(r'content-recommendations', ContentRecommendationViewSet, basename='content-recommendations')

urlpatterns = [
    path('api/v1/', include(router.urls)),
]
