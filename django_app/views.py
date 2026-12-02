"""
Django Views Facade / Re-exports for Easy IELTS.
All viewsets and services are owned by their respective feature packages in `django_app/features/`.
"""

from django_app.shared.utils import (
    academic_reading_raw_to_band,
    general_reading_raw_to_band,
    listening_raw_to_band,
    calculate_overall_band,
)

from django_app.features.identity.views import (
    StudentProfileViewSet,
)
from django_app.features.vocabulary.views import (
    WordBankViewSet,
    VocabularyMasteryViewSet,
    VocabularyKnowledgeGraphViewSet,
)
from django_app.features.grammar.views import (
    GrammarLessonCategoryViewSet,
    GrammarTopicViewSet,
    GrammarExerciseViewSet,
    GrammarMistakeViewSet,
    GrammarEvaluationViewSet,
)
from django_app.features.assessment.views import (
    TestResultViewSet,
    PlacementDiagnosticViewSet,
    MockExamViewSet,
    MockExamResultViewSet,
    AssessmentEngineViewSet,
)
from django_app.features.assessment.services import (
    AssessmentService,
)
from django_app.features.curriculum.views import (
    CurriculumTopicNodeViewSet,
)
from django_app.features.practice.views import (
    PracticeAttemptViewSet,
    UnifiedProgressViewSet,
    PracticeContentView,
    PracticeContentDetailView,
)
from django_app.features.reading.views import (
    ReadingLessonViewSet,
)
from django_app.features.listening.views import (
    PodcastLessonViewSet,
)
from django_app.features.speaking.views import (
    SpeakingPromptViewSet,
)
from django_app.features.writing.views import (
    WritingPromptViewSet,
)
from django_app.features.sentence_builder.views import (
    SentenceBuilderViewSet,
)
from django_app.features.personalization.views import (
    UserLearningMemoryViewSet,
)
from django_app.features.achievements.views import (
    AchievementViewSet,
)
from django_app.features.subscriptions.views import (
    SubscriptionViewSet,
)
from django_app.features.recommendation.views import (
    RecommendationEngineViewSet,
    ContentRecommendationViewSet,
)
from django_app.features.recommendation.services import (
    RecommendationEngine,
    ContentRecommendationEngine,
)
from django_app.features.search.views import (
    UnifiedSearchViewSet,
)
from django_app.features.search.services import (
    SearchEngineService,
)
from django_app.features.analytics.views import (
    EventAnalyticsViewSet,
    DashboardAnalyticsViewSet,
)
from django_app.features.analytics.services import (
    AnalyticsService,
)
from django_app.features.learning_path.views import (
    LearningPathViewSet,
)
from django_app.features.learning_path.services import (
    LearningPathEngine,
)
from django_app.features.motivation.views import (
    AchievementMotivationViewSet,
)
from django_app.features.motivation.services import (
    AchievementMotivationEngine,
)
from django_app.features.content.views import (
    ContentEngineViewSet,
)
from django_app.features.content.services import (
    ContentRegistryService,
)
from django_app.features.daily_quest.views import (
    DailyQuestViewSet,
)
from django_app.features.daily_quest.services import (
    DailyQuestService,
)

__all__ = [
    'DailyQuestViewSet',
    'DailyQuestService',
    'academic_reading_raw_to_band',
    'general_reading_raw_to_band',
    'listening_raw_to_band',
    'calculate_overall_band',
    'StudentProfileViewSet',
    'WordBankViewSet',
    'VocabularyMasteryViewSet',
    'VocabularyKnowledgeGraphViewSet',
    'GrammarTopicViewSet',
    'GrammarLessonCategoryViewSet',
    'GrammarExerciseViewSet',
    'GrammarMistakeViewSet',
    'GrammarEvaluationViewSet',
    'TestResultViewSet',
    'PlacementDiagnosticViewSet',
    'MockExamViewSet',
    'MockExamResultViewSet',
    'AssessmentEngineViewSet',
    'AssessmentService',
    'CurriculumTopicNodeViewSet',
    'PracticeAttemptViewSet',
    'UnifiedProgressViewSet',
    'ReadingLessonViewSet',
    'PodcastLessonViewSet',
    'SpeakingPromptViewSet',
    'WritingPromptViewSet',
    'SentenceBuilderViewSet',
    'UserLearningMemoryViewSet',
    'AchievementViewSet',
    'SubscriptionViewSet',
    'RecommendationEngineViewSet',
    'ContentRecommendationViewSet',
    'RecommendationEngine',
    'ContentRecommendationEngine',
    'UnifiedSearchViewSet',
    'SearchEngineService',
    'EventAnalyticsViewSet',
    'DashboardAnalyticsViewSet',
    'AnalyticsService',
    'LearningPathViewSet',
    'LearningPathEngine',
    'AchievementMotivationViewSet',
    'AchievementMotivationEngine',
    'ContentEngineViewSet',
    'ContentRegistryService',
]
