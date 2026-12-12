"""
Django Models Facade / Re-exports for Easy IELTS.
All domain models are owned by their respective feature packages in `django_app/features/`.
"""

from django_app.features.identity.models import (
    User,
    StudentProfile,
    TelegramMembershipLink,
)
from django_app.features.vocabulary.models import (
    WordBankItem,
    VocabularyMastery,
    VocabularyKnowledgeNode,
    VocabularyEdge,
    VocabularyContextAnswer,
    VocabularyTestCategory,
    VocabularyTestWord,
)
from django_app.features.grammar.models import (
    GrammarLessonCategoryModel,
    GrammarTopicModel,
    UserGrammarTopicProgress,
    GrammarMistakeHistory,
)
from django_app.features.assessment.models import (
    TestResult,
    PlacementDiagnosticResult,
    MockExamPaperModel,
    MockExamSectionModel,
    MockExamQuestionModel,
    MockExamResultModel,
)
from django_app.features.curriculum.models import (
    CurriculumStage,
    CurriculumTopicNode,
)
from django_app.features.practice.models import (
    PracticeAttempt,
    PracticeContent,
)
from django_app.features.practice.services import (
    PracticeAttemptService,
)
from django_app.features.reading.models import (
    ReadingLessonModel,
)
from django_app.features.listening.models import (
    PodcastLessonModel,
)
from django_app.features.speaking.models import (
    SpeakingPromptModel,
)
from django_app.features.writing.models import (
    WritingPromptModel,
)
from django_app.features.sentence_builder.models import (
    SentenceBuilderPromptModel,
    SentenceBuilderSubmissionModel,
)
from django_app.features.personalization.models import (
    UserLearningMemory,
)
from django_app.features.achievements.models import (
    AchievementModel,
    UserAchievementModel,
)
from django_app.features.subscriptions.models import (
    SubscriptionRecord,
)
from django_app.features.analytics.models import (
    LearningActivity,
    LearningEvent,
    AnalyticsDailySummary,
)
from django_app.features.daily_quest.models import (
    DailyQuestRecord,
    UserStreak,
    DailyQuestSchedule,
)
from django_app.features.feedback.models import FeedbackSubmission

__all__ = [
    'User',
    'StudentProfile',
    'DailyQuestRecord',
    'UserStreak',
    'DailyQuestSchedule',
    'FeedbackSubmission',
    'WordBankItem',
    'VocabularyMastery',
    'VocabularyKnowledgeNode',
    'VocabularyEdge',
    'VocabularyContextAnswer',
    'VocabularyTestCategory',
    'VocabularyTestWord',
    'GrammarTopicModel',
    'GrammarLessonCategoryModel',
    'UserGrammarTopicProgress',
    'GrammarMistakeHistory',
    'TestResult',
    'PlacementDiagnosticResult',
    'MockExamPaperModel',
    'MockExamSectionModel',
    'MockExamQuestionModel',
    'MockExamResultModel',
    'CurriculumStage',
    'CurriculumTopicNode',
    'PracticeAttempt',
    'PracticeAttemptService',
    'ReadingLessonModel',
    'PodcastLessonModel',
    'SpeakingPromptModel',
    'WritingPromptModel',
    'SentenceBuilderPromptModel',
    'SentenceBuilderSubmissionModel',
    'UserLearningMemory',
    'AchievementModel',
    'UserAchievementModel',
    'SubscriptionRecord',
    'LearningEvent',
    'LearningActivity',
    'AnalyticsDailySummary',
]

from django_app.features.chatgpt_practice.models import ChatGPTOAuthGrant, ChatGPTPracticeSession, ChatGPTLearningState
__all__ += ['ChatGPTOAuthGrant', 'ChatGPTPracticeSession', 'ChatGPTLearningState']
