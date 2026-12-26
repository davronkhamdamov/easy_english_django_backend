"""Backend-neutral reads/writes for recommendation engines.

The ORM remains the default. When ``graph_backend_enabled()`` is true every
helper below reads or writes the Neo4j row graph through ``GraphRepository``
instead of ``Model.objects``. Queries that the repository cannot express (the
``Q(id__in=...) | Q(cefr_level=...)`` OR filter and the ``exclude`` used for
vocabulary recommendations) are composed locally in Python.
"""

from django.db.models import Q

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import MockExamPaperModel, TestResult
from django_app.features.curriculum.models import CurriculumStage
from django_app.features.grammar.models import (
    GrammarMistakeHistory,
    GrammarTopicModel,
    UserGrammarTopicProgress,
)
from django_app.features.identity.models import StudentProfile
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.practice.models import PracticeAttempt
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.speaking.models import SpeakingPromptModel
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from django_app.features.writing.models import WritingPromptModel


def using_graph() -> bool:
    return graph_backend_enabled()


def _graph_limit(limit):
    """Match Django's slicing validation for graph-mode ``LIMIT`` values."""
    if limit is None:
        return None
    if limit < 0:
        raise ValueError("Negative indexing is not supported.")
    return int(limit)


# -- profiles & learning memory --------------------------------------------


def get_or_create_profile(user):
    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user=user)
        if profile is not None:
            return profile, False
        return repository.create(user=user), True
    return StudentProfile.objects.get_or_create(user=user)


def get_or_create_memory(user, defaults=None):
    defaults = defaults or {}
    if using_graph():
        repository = GraphRepository(UserLearningMemory)
        memory = repository.first(user=user)
        if memory is not None:
            return memory, False
        return repository.create(user=user, **defaults), True
    return UserLearningMemory.objects.get_or_create(user=user, defaults=defaults)


def get_profile(user):
    """Return the user's profile or ``None`` when it has not been created."""
    if using_graph():
        try:
            return GraphRepository(StudentProfile).get(user=user)
        except StudentProfile.DoesNotExist:
            return None
    try:
        return StudentProfile.objects.get(user=user)
    except StudentProfile.DoesNotExist:
        return None


def get_memory(user):
    """Return the user's learning memory or ``None`` when it has not been created."""
    if using_graph():
        try:
            return GraphRepository(UserLearningMemory).get(user=user)
        except UserLearningMemory.DoesNotExist:
            return None
    try:
        return UserLearningMemory.objects.get(user=user)
    except UserLearningMemory.DoesNotExist:
        return None


# -- five-tier recommendation inputs ---------------------------------------


def get_unresolved_mistakes(user, limit=5):
    order_by = ['-occurrence_count', '-last_seen_at']
    if using_graph():
        return GraphRepository(GrammarMistakeHistory).filter(
            user=user, is_resolved=False, order_by=order_by, limit=_graph_limit(limit)
        )
    return list(
        GrammarMistakeHistory.objects.filter(user=user, is_resolved=False)
        .order_by(*order_by)[:limit]
    )


def get_latest_test_result(user):
    if using_graph():
        return GraphRepository(TestResult).first(user=user, order_by='-created_at')
    return TestResult.objects.filter(user=user).order_by('-created_at').first()


def get_due_vocabulary(user, now, limit=10):
    if using_graph():
        return GraphRepository(VocabularyMastery).filter(
            user=user,
            next_review_at__lte=now,
            select_related='word_item',
            order_by='next_review_at',
            limit=_graph_limit(limit),
        )
    return list(
        VocabularyMastery.objects.filter(user=user, next_review_at__lte=now)
        .select_related('word_item')
        .order_by('next_review_at')[:limit]
    )


def get_current_topic_progress(user):
    if using_graph():
        repository = GraphRepository(UserGrammarTopicProgress)
        progress = repository.first(
            user=user,
            status='current',
            select_related='topic',
            order_by='pk',
        )
        if progress is None:
            progress = repository.first(
                user=user,
                status='locked',
                select_related='topic',
                order_by='topic__order_index',
            )
        return progress
    progress = (
        UserGrammarTopicProgress.objects.filter(user=user, status='current')
        .select_related('topic')
        .first()
    )
    if not progress:
        progress = (
            UserGrammarTopicProgress.objects.filter(user=user, status='locked')
            .select_related('topic')
            .order_by('topic__order_index')
            .first()
        )
    return progress


def get_first_reading_lesson():
    if using_graph():
        return GraphRepository(ReadingLessonModel).first(order_by='pk')
    return ReadingLessonModel.objects.first()


def get_first_podcast_lesson():
    if using_graph():
        return GraphRepository(PodcastLessonModel).first(order_by='pk')
    return PodcastLessonModel.objects.first()


# -- content recommendation inputs -----------------------------------------


def get_curriculum_stages():
    if using_graph():
        return GraphRepository(CurriculumStage).all(order_by='stage_level')
    return list(CurriculumStage.objects.all())


def get_mastered_word_ids(user, mastery_level=3):
    if using_graph():
        return {
            mastery.word_item_id
            for mastery in GraphRepository(VocabularyMastery).filter(
                user=user, mastery_level__gte=mastery_level
            )
        }
    return set(
        VocabularyMastery.objects.filter(
            user=user, mastery_level__gte=mastery_level
        ).values_list('word_item_id', flat=True)
    )


def get_vocabulary_recommendations(cefr, mastered_ids, limit):
    """Public word-bank items for ``cefr`` that the user has not mastered.

    Matches ``WordBankItem.objects.filter(cefr_level=cefr, owner__isnull=True)
    .exclude(id__in=mastered_ids)[:limit]`` including the model's
    ``['word', 'id']`` default ordering. ``mastered_ids`` is excluded in Python
    because the graph repository does not support ``exclude``.
    """
    if using_graph():
        limit = _graph_limit(limit)
        if limit == 0:
            return []
        items = GraphRepository(WordBankItem).filter(
            cefr_level=cefr, owner__isnull=True, order_by=['word', 'id']
        )
        results = []
        for item in items:
            if item.pk in mastered_ids:
                continue
            results.append(item)
            if len(results) >= limit:
                break
        return results
    return list(
        WordBankItem.objects.filter(cefr_level=cefr, owner__isnull=True)
        .exclude(id__in=mastered_ids)[:limit]
    )


def get_grammar_topics(weak_topics, cefr, limit):
    """Topics matching weak areas OR the target CEFR level.

    Mirrors ``GrammarTopicModel.objects.filter(Q(id__in=weak_topics) |
    Q(cefr_level=cefr))[:limit]``. The OR query is split into two repository
    reads and merged deterministically by primary key.
    """
    if using_graph():
        limit = _graph_limit(limit)
        repository = GraphRepository(GrammarTopicModel)
        matched = {}
        if weak_topics:
            for topic in repository.filter(id__in=list(weak_topics), order_by='pk'):
                matched[topic.pk] = topic
        for topic in repository.filter(cefr_level=cefr, order_by='pk'):
            matched.setdefault(topic.pk, topic)
        return sorted(matched.values(), key=lambda topic: str(topic.pk))[:limit]
    return list(
        GrammarTopicModel.objects.filter(Q(id__in=weak_topics) | Q(cefr_level=cefr))[:limit]
    )


def get_reading_lessons(cefr, limit):
    if using_graph():
        return GraphRepository(ReadingLessonModel).filter(
            cefr_level=cefr, order_by='pk', limit=_graph_limit(limit)
        )
    return list(ReadingLessonModel.objects.filter(cefr_level=cefr)[:limit])


def get_listening_lessons(limit):
    if using_graph():
        return GraphRepository(PodcastLessonModel).all(
            order_by='pk', limit=_graph_limit(limit)
        )
    return list(PodcastLessonModel.objects.all()[:limit])


def get_writing_prompts(max_band, limit):
    if using_graph():
        return GraphRepository(WritingPromptModel).filter(
            target_band__lte=max_band, order_by='pk', limit=_graph_limit(limit)
        )
    return list(WritingPromptModel.objects.filter(target_band__lte=max_band)[:limit])


def get_speaking_prompts(max_band, limit):
    if using_graph():
        return GraphRepository(SpeakingPromptModel).filter(
            target_band__lte=max_band, order_by='pk', limit=_graph_limit(limit)
        )
    return list(SpeakingPromptModel.objects.filter(target_band__lte=max_band)[:limit])


def get_sentence_builder_prompts(limit):
    if using_graph():
        return GraphRepository(SentenceBuilderPromptModel).all(
            order_by='pk', limit=_graph_limit(limit)
        )
    return list(SentenceBuilderPromptModel.objects.all()[:limit])


def has_recent_mock_exam_attempt(user, since):
    if using_graph():
        return GraphRepository(PracticeAttempt).exists(
            user=user,
            practice_type='mock_exam',
            created_at__gte=since,
        )
    return PracticeAttempt.objects.filter(
        user=user,
        practice_type='mock_exam',
        created_at__gte=since,
    ).exists()


def get_mock_exam_papers(limit):
    if using_graph():
        return GraphRepository(MockExamPaperModel).all(
            order_by='pk', limit=_graph_limit(limit)
        )
    return list(MockExamPaperModel.objects.all()[:limit])
