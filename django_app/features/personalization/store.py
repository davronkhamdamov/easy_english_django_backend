"""Backend-neutral reads/writes for personalized learning memory."""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import TestResult
from django_app.features.grammar.models import GrammarMistakeHistory
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyMastery

from .models import UserLearningMemory


def using_graph() -> bool:
    return graph_backend_enabled()


def get_or_create_memory(user, defaults=None):
    defaults = defaults or {}
    if using_graph():
        repository = GraphRepository(UserLearningMemory)
        memory = repository.first(user=user, select_related=('user',))
        if memory is not None:
            return memory, False
        memory = repository.create(user=user, **defaults)
        memory._state.fields_cache['user'] = user
        return memory, True
    return UserLearningMemory.objects.get_or_create(user=user, defaults=defaults)


def synthesis_inputs(user):
    if using_graph():
        profile = GraphRepository(StudentProfile).first(user=user)
        if profile is None:
            profile = GraphRepository(StudentProfile).create(user=user)

        mistakes = [
            {
                'category': mistake.category,
                'occurrence_count': mistake.occurrence_count,
                'original_text': mistake.original_text,
                'corrected_text': mistake.corrected_text,
                'is_resolved': mistake.is_resolved,
            }
            for mistake in GraphRepository(GrammarMistakeHistory).filter(user=user)
        ]
        vocabulary = [
            {
                'word_item__word': mastery.word_item.word,
                'mastery_level': mastery.mastery_level,
                'times_reviewed': mastery.times_reviewed,
                'times_correct': mastery.times_correct,
            }
            for mastery in GraphRepository(VocabularyMastery).filter(
                user=user, select_related=('word_item',)
            )
        ]
        test_results = [
            {
                'skill': result.skill,
                'overall_band': result.overall_band,
                'sub_scores': result.sub_scores,
            }
            for result in GraphRepository(TestResult).filter(user=user)
        ]
        practice_attempts = [
            {
                'module_type': attempt.module_type,
                'score': attempt.score,
                'accuracy_rate': attempt.accuracy_rate,
            }
            for attempt in GraphRepository(PracticeAttempt).filter(user=user)
        ]
        return profile, mistakes, vocabulary, test_results, practice_attempts

    profile, _ = StudentProfile.objects.get_or_create(user=user)
    mistakes = list(
        GrammarMistakeHistory.objects.filter(user=user).values(
            'category', 'occurrence_count', 'original_text', 'corrected_text', 'is_resolved'
        )
    )
    vocabulary = list(
        VocabularyMastery.objects.filter(user=user).values(
            'word_item__word', 'mastery_level', 'times_reviewed', 'times_correct'
        )
    )
    test_results = list(
        TestResult.objects.filter(user=user).values('skill', 'overall_band', 'sub_scores')
    )
    practice_attempts = list(
        PracticeAttempt.objects.filter(user=user).values('module_type', 'score', 'accuracy_rate')
    )
    return profile, mistakes, vocabulary, test_results, practice_attempts


def apply_synthesis(memory, synthesis_data, now):
    values = {
        'predicted_overall_band': synthesis_data.get('predicted_overall_band', 6.5),
        'skill_mastery_vector': synthesis_data.get('skill_mastery_vector', {}),
        'retention_rate': synthesis_data.get('retention_rate', 0.85),
        'weak_grammar_topics': synthesis_data.get('weak_grammar_topics', []),
        'vocabulary_gaps': synthesis_data.get('vocabulary_gaps', []),
        'critical_weaknesses': synthesis_data.get('critical_weaknesses', []),
        'scheduled_reviews': synthesis_data.get('scheduled_reviews', []),
        'remediation_plan': synthesis_data.get('remediation_plan', {}),
        'long_term_memory': synthesis_data.get('long_term_memory', {}),
        'ai_coach_notes': synthesis_data.get('ai_coach_notes', ''),
        'last_synthesis_at': now,
    }
    if using_graph():
        GraphRepository(UserLearningMemory).update(memory, **values)
        return memory
    for field, value in values.items():
        setattr(memory, field, value)
    memory.save()
    return memory
