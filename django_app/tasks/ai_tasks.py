from celery import shared_task
from django.db import transaction
from django.utils import timezone
from django.contrib.auth import get_user_model

from django_app.shared.tasks import BaseTask
from django_app.shared.ai import AIEngineClient
from django_app.features.identity.models import StudentProfile
from django_app.features.grammar.models import GrammarMistakeHistory
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.assessment.models import TestResult
from django_app.features.practice.models import PracticeAttempt
from django_app.features.personalization.models import UserLearningMemory

User = get_user_model()


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.ai_tasks.async_synthesize_learning_memory')
def async_synthesize_learning_memory(self, user_id: str, request_id: str = None):
    """
    Asynchronous Celery task for synthesizing student learning memory via AI Engine Client.
    Idempotently updates UserLearningMemory record in PostgreSQL.
    """
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise ValueError(f"User with ID {user_id} does not exist.")

    profile, _ = StudentProfile.objects.get_or_create(user=user)

    mistakes = list(GrammarMistakeHistory.objects.filter(user=user).values('category', 'occurrence_count', 'original_text', 'corrected_text', 'is_resolved'))
    vocab = list(VocabularyMastery.objects.filter(user=user).values('word_item__word', 'mastery_level', 'times_reviewed', 'times_correct'))
    test_results = list(TestResult.objects.filter(user=user).values('skill', 'overall_band', 'sub_scores'))
    practice_attempts = list(PracticeAttempt.objects.filter(user=user).values('module_type', 'score', 'accuracy_rate'))

    user_profile_dict = {
        'target_overall_band': profile.target_overall_band,
        'current_level': profile.current_level,
        'daily_goal_minutes': profile.daily_goal_minutes
    }

    ai_client = AIEngineClient()
    synthesis_res = ai_client.synthesize_learning_memory(
        user_profile=user_profile_dict,
        mistake_history=mistakes,
        vocab_mastery=vocab,
        test_results=test_results,
        practice_attempts=practice_attempts,
        request_id=request_id
    )
    data = synthesis_res.to_dict()

    with transaction.atomic():
        memory, _ = UserLearningMemory.objects.select_for_update().get_or_create(user=user)
        memory.predicted_overall_band = data.get('predicted_overall_band', 6.5)
        memory.skill_mastery_vector = data.get('skill_mastery_vector', {})
        memory.retention_rate = data.get('retention_rate', 0.85)
        memory.weak_grammar_topics = data.get('weak_grammar_topics', [])
        memory.vocabulary_gaps = data.get('vocabulary_gaps', [])
        memory.critical_weaknesses = data.get('critical_weaknesses', [])
        memory.scheduled_reviews = data.get('scheduled_reviews', [])
        memory.remediation_plan = data.get('remediation_plan', {})
        memory.long_term_memory = data.get('long_term_memory', {})
        memory.ai_coach_notes = data.get('ai_coach_notes', '')
        memory.last_synthesis_at = timezone.now()
        memory.save()

    return {
        'status': 'success',
        'user_id': str(user_id),
        'predicted_overall_band': memory.predicted_overall_band,
        'request_id': request_id
    }
