"""
Django Serializers Facade / Re-exports for Easy IELTS.
All serializers are owned by their respective feature packages in `django_app/features/`.
"""

from django_app.features.identity.serializers import (
    UserSerializer,
    StudentProfileSerializer,
)
from django_app.features.vocabulary.serializers import (
    WordBankItemSerializer,
    VocabularyMasterySerializer,
    VocabularyReviewSubmissionSerializer,
    VocabularyKnowledgeNodeSerializer,
    VocabularyEdgeSerializer,
    VocabularyKnowledgeGraphDetailSerializer,
)
from django_app.features.grammar.serializers import (
    GrammarLessonCategorySerializer,
    GrammarMistakeHistorySerializer,
    GrammarTopicSerializer,
    GrammarExerciseSubmissionSerializer,
    GrammarMistakeLogSerializer,
)
from django_app.features.assessment.serializers import (
    TestResultSerializer,
    PlacementDiagnosticSubmissionSerializer,
    PlacementDiagnosticResultSerializer,
    MockExamQuestionSerializer,
    MockExamSectionSerializer,
    MockExamPaperSerializer,
    MockExamSubmissionSerializer,
    MockExamResultSerializer,
    AssessmentSubmissionSerializer,
    AssessmentResultSerializer,
)
from django_app.features.curriculum.serializers import (
    CurriculumStageSerializer,
    CurriculumTopicNodeSerializer,
)
from django_app.features.practice.serializers import (
    PracticeAttemptSerializer,
    PracticeAttemptLogInputSerializer,
    SkillGrowthCurveSerializer,
    WeaknessMatrixItemSerializer,
    ProgressOverviewResponseSerializer,
    DailyTrendPointSerializer,
    ProgressTrendsResponseSerializer,
)
from django_app.features.reading.serializers import (
    ReadingLessonSerializer,
)
from django_app.features.listening.serializers import (
    PodcastLessonSerializer,
)
from django_app.features.speaking.serializers import (
    SpeakingPromptSerializer,
)
from django_app.features.writing.serializers import (
    WritingPromptSerializer,
)
from django_app.features.sentence_builder.serializers import (
    SentenceBuilderPromptSerializer,
    SentenceBuilderSubmissionSerializer,
)
from django_app.features.personalization.serializers import (
    UserLearningMemorySerializer,
)
from django_app.features.achievements.serializers import (
    AchievementSerializer,
    UserAchievementSerializer,
)
from django_app.features.subscriptions.serializers import (
    SubscriptionVerificationSerializer,
    SubscriptionRecordSerializer,
)
from django_app.features.recommendation.serializers import (
    ContentRecommendationItemSerializer,
    ContentRecommendationResponseSerializer,
)
from django_app.features.search.serializers import (
    SearchResultSerializer,
    SearchResponseSerializer,
)
from django_app.features.analytics.serializers import (
    LearningEventSerializer,
    AnalyticsDailySummarySerializer,
)
from django_app.features.learning_path.serializers import (
    LearningPathTaskSerializer,
    LearningPathPlanSerializer,
    LearningPathTodaySerializer,
)
from django_app.features.motivation.serializers import (
    DayStreakInfoSerializer,
    StreakInfoSerializer,
    MilestoneBadgeSerializer,
    MotivationalCardSerializer,
    AchievementMotivationOverviewSerializer,
)
from django_app.features.content.serializers import (
    ContentItemSummarySerializer,
)

__all__ = [
    'UserSerializer',
    'StudentProfileSerializer',
    'WordBankItemSerializer',
    'VocabularyMasterySerializer',
    'VocabularyReviewSubmissionSerializer',
    'VocabularyKnowledgeNodeSerializer',
    'VocabularyEdgeSerializer',
    'VocabularyKnowledgeGraphDetailSerializer',
    'GrammarMistakeHistorySerializer',
    'GrammarTopicSerializer',
    'GrammarLessonCategorySerializer',
    'GrammarExerciseSubmissionSerializer',
    'GrammarMistakeLogSerializer',
    'TestResultSerializer',
    'PlacementDiagnosticSubmissionSerializer',
    'PlacementDiagnosticResultSerializer',
    'MockExamQuestionSerializer',
    'MockExamSectionSerializer',
    'MockExamPaperSerializer',
    'MockExamSubmissionSerializer',
    'MockExamResultSerializer',
    'AssessmentSubmissionSerializer',
    'AssessmentResultSerializer',
    'CurriculumStageSerializer',
    'CurriculumTopicNodeSerializer',
    'PracticeAttemptSerializer',
    'PracticeAttemptLogInputSerializer',
    'SkillGrowthCurveSerializer',
    'WeaknessMatrixItemSerializer',
    'ProgressOverviewResponseSerializer',
    'DailyTrendPointSerializer',
    'ProgressTrendsResponseSerializer',
    'ReadingLessonSerializer',
    'PodcastLessonSerializer',
    'SpeakingPromptSerializer',
    'WritingPromptSerializer',
    'SentenceBuilderPromptSerializer',
    'SentenceBuilderSubmissionSerializer',
    'UserLearningMemorySerializer',
    'AchievementSerializer',
    'UserAchievementSerializer',
    'SubscriptionVerificationSerializer',
    'SubscriptionRecordSerializer',
    'ContentRecommendationItemSerializer',
    'ContentRecommendationResponseSerializer',
    'SearchResultSerializer',
    'SearchResponseSerializer',
    'LearningEventSerializer',
    'AnalyticsDailySummarySerializer',
    'LearningPathTaskSerializer',
    'LearningPathPlanSerializer',
    'LearningPathTodaySerializer',
    'DayStreakInfoSerializer',
    'StreakInfoSerializer',
    'MilestoneBadgeSerializer',
    'MotivationalCardSerializer',
    'AchievementMotivationOverviewSerializer',
    'ContentItemSummarySerializer',
]
