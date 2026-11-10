from celery import shared_task
from django.utils import timezone
from django.contrib.auth import get_user_model

from django_app.shared.tasks import BaseTask
from django_app.features.vocabulary.models import VocabularyMastery

User = get_user_model()


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.srs_tasks.async_recalculate_due_reviews')
def async_recalculate_due_reviews(self, user_id: str, request_id: str = None):
    """
    Asynchronously recalculates due vocabulary SM-2 flashcard count for student.
    Idempotent and read-safe.
    """
    user = User.objects.filter(id=user_id).first()
    if not user:
        raise ValueError(f"User with ID {user_id} does not exist.")

    now = timezone.now()
    due_count = VocabularyMastery.objects.filter(user=user, next_review_at__lte=now).count()
    mastered_count = VocabularyMastery.objects.filter(user=user, mastery_level__gte=3).count()

    return {
        'status': 'success',
        'user_id': str(user_id),
        'due_vocab_count': due_count,
        'mastered_count': mastered_count,
        'request_id': request_id
    }


@shared_task(base=BaseTask, bind=True, name='django_app.tasks.srs_tasks.maintain_srs_due_queues')
def maintain_srs_due_queues(self):
    """
    Periodic Celery Beat task carrying out SRS queue maintenance.
    """
    now = timezone.now()
    due_user_ids = list(VocabularyMastery.objects.filter(next_review_at__lte=now).values_list('user_id', flat=True).distinct())

    enqueued = 0
    for uid in due_user_ids[:100]:
        async_recalculate_due_reviews.delay(user_id=str(uid))
        enqueued += 1

    return {'status': 'completed', 'users_processed': enqueued}
