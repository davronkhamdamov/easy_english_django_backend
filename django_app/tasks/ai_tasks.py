from celery import shared_task
from django.utils import timezone
from django.contrib.auth import get_user_model

from django_app.shared.tasks import BaseTask
from django_app.shared.ai import AIEngineClient
from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository
from django_app.features.personalization.store import (
    apply_synthesis,
    get_or_create_memory,
    synthesis_inputs,
)

User = get_user_model()


def _get_user(user_id):
    if graph_backend_enabled():
        try:
            return GraphRepository(User).get_by_pk(user_id)
        except User.DoesNotExist:
            return None
    return User.objects.filter(id=user_id).first()


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.ai_tasks.async_synthesize_learning_memory')
def async_synthesize_learning_memory(self, user_id: str, request_id: str = None):
    """
    Asynchronously synthesizes student learning memory via AI Engine Client.
    Idempotently updates UserLearningMemory in the configured graph backend.
    """
    user = _get_user(user_id)
    if not user:
        raise ValueError(f"User with ID {user_id} does not exist.")

    profile, mistakes, vocab, test_results, practice_attempts = synthesis_inputs(user)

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

    memory, _ = get_or_create_memory(user=user)
    memory = apply_synthesis(memory, data, timezone.now())

    return {
        'status': 'success',
        'user_id': str(user_id),
        'predicted_overall_band': memory.predicted_overall_band,
        'request_id': request_id
    }
