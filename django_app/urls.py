"""
Django REST Framework URL Routing for Easy IELTS API v1.
Aggregates routes from feature-first packages.
"""

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from django_app.features.grammar.breakdown_views import AdminGrammarBreakdownViewSet, PublishedGrammarBreakdownViewSet
from django_app.features.vocabulary import quiz_urls as vocabulary_test_urls
from django_app.shared.account_deletion import delete_gateway_account
from .views import (
    StudentProfileViewSet, PlacementDiagnosticViewSet, WordBankViewSet,
    VocabularyMasteryViewSet, VocabularyKnowledgeGraphViewSet, GrammarTopicViewSet,
    GrammarExerciseViewSet, GrammarMistakeViewSet, GrammarEvaluationViewSet, TestResultViewSet,
    SubscriptionViewSet, MockExamViewSet, MockExamResultViewSet,
    ReadingLessonViewSet, PodcastLessonViewSet, SentenceBuilderViewSet,
    UserLearningMemoryViewSet, DashboardAnalyticsViewSet, AchievementViewSet,
    LearningPathViewSet, AchievementMotivationViewSet, RecommendationEngineViewSet,
    PracticeAttemptViewSet, UnifiedProgressViewSet, CurriculumTopicNodeViewSet,
    ContentEngineViewSet, AssessmentEngineViewSet, EventAnalyticsViewSet,
    UnifiedSearchViewSet, ContentRecommendationViewSet,
    PracticeContentView, PracticeContentDetailView,
    DailyQuestViewSet, GrammarLessonCategoryViewSet
)

router = DefaultRouter()

# Daily Quest & Streak
router.register(r'daily-quest', DailyQuestViewSet, basename='daily-quest')
router.register(r'daily_quest', DailyQuestViewSet, basename='daily_quest')

# Identity & Profile
router.register(r'profile', StudentProfileViewSet, basename='profile')

# Assessment & Diagnostics
router.register(r'placement', PlacementDiagnosticViewSet, basename='placement')
router.register(r'test-results', TestResultViewSet, basename='test-results')
router.register(r'mock-exam', MockExamViewSet, basename='mock-exam')
router.register(r'mock-results', MockExamResultViewSet, basename='mock-results')
router.register(r'assessment', AssessmentEngineViewSet, basename='assessment')

# Vocabulary
router.register(r'wordbank', WordBankViewSet, basename='wordbank')
router.register(r'vocabulary', VocabularyMasteryViewSet, basename='vocabulary')

# Grammar
router.register(r'grammar/admin/breakdowns', AdminGrammarBreakdownViewSet, basename='admin-grammar-breakdowns')
router.register(r'grammar/breakdowns', PublishedGrammarBreakdownViewSet, basename='published-grammar-breakdowns')
router.register(r'grammar/topics', GrammarTopicViewSet, basename='grammar-topics')
router.register(r'grammar/categories', GrammarLessonCategoryViewSet, basename='grammar-categories')
router.register(r'grammar/exercise', GrammarExerciseViewSet, basename='grammar-exercise')
router.register(r'grammar/mistakes', GrammarMistakeViewSet, basename='grammar-mistakes')
router.register(r'grammar/evaluate', GrammarEvaluationViewSet, basename='grammar-evaluate')

# Curriculum
router.register(r'curriculum/topics', CurriculumTopicNodeViewSet, basename='curriculum-topics')

# Skill Modules
router.register(r'reading', ReadingLessonViewSet, basename='reading')
router.register(r'podcast', PodcastLessonViewSet, basename='podcast')
router.register(r'sentence-builder', SentenceBuilderViewSet, basename='sentence-builder')

# Practice & Progress
router.register(r'practice', PracticeAttemptViewSet, basename='practice')
router.register(r'practice-attempts', PracticeAttemptViewSet, basename='practice-attempts')
router.register(r'progress', UnifiedProgressViewSet, basename='progress')

# Personalization, Analytics, Recommendations, Search
router.register(r'memory', UserLearningMemoryViewSet, basename='memory')
router.register(r'dashboard', DashboardAnalyticsViewSet, basename='dashboard')
router.register(r'achievements', AchievementViewSet, basename='achievements')
router.register(r'learning_path', LearningPathViewSet, basename='learning_path')
router.register(r'learning-path', LearningPathViewSet, basename='learning-path-dash')
router.register(r'motivation', AchievementMotivationViewSet, basename='motivation')
router.register(r'recommendations', RecommendationEngineViewSet, basename='recommendations')
router.register(r'content', ContentEngineViewSet, basename='content')
router.register(r'analytics', EventAnalyticsViewSet, basename='analytics')
router.register(r'search', UnifiedSearchViewSet, basename='search')
router.register(r'content-recommendations', ContentRecommendationViewSet, basename='content-recommendations')
router.register(r'subscription', SubscriptionViewSet, basename='subscription')

urlpatterns = [
    path("internal/accounts/<str:gateway_id>/", delete_gateway_account),
    path("api/v1/telegram-membership/", include("django_app.features.identity.telegram_membership")),
    path('api/v1/vocabulary/', include(vocabulary_test_urls)),
    path('api/v1/chatgpt-practice/', include('django_app.features.chatgpt_practice.urls')),
    path('api/v1/feedback/', include('django_app.features.feedback.urls')),
    path('api/v1/practice/content', PracticeContentView.as_view(), name='practice-content-collection-noslash'),
    path('api/v1/practice/content/', PracticeContentView.as_view(), name='practice-content-collection'),
    path('api/v1/practice/content/<str:item_id>', PracticeContentDetailView.as_view(), name='practice-content-detail-noslash'),
    path('api/v1/practice/content/<str:item_id>/', PracticeContentDetailView.as_view(), name='practice-content-detail'),
    path('api/v1/', include(router.urls)),
]
