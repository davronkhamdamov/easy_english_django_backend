import uuid
import logging
from django.db import transaction
from django.utils import timezone
from django_app.features.identity.models import User
from .models import PracticeAttempt
from . import store
from django_app.shared.events.bus import EventBus


class PracticeAttemptService:
    """
    Standardized Practice Engine service for logging practice attempts across all 10 practice types
    and updating student progress metrics in real time.
    """
    MODULE_SKILL_MAP = {
        'reading': 'reading',
        'listening': 'listening',
        'writing': 'writing',
        'speaking': 'speaking',
        'grammar': 'grammar',
        'flashcard': 'vocabulary',
        'sentence_builder': 'writing',
        'mock_exam': 'overall',
        'diagnostic': 'overall',
        'podcast': 'listening',
    }

    @classmethod
    @transaction.atomic
    def log_attempt(
        cls,
        user: User,
        module_type: str,
        score: float,
        max_score: float = 10.0,
        time_spent_seconds: int = 0,
        skill: str = None,
        band_score: float = None,
        correct_answers: int = 0,
        total_questions: int = 0,
        weakness_tags: list = None,
        metadata: dict = None,
        client_event_id: str = None,
    ) -> PracticeAttempt:
        """
        Standardized tracking across all practice types.
        Computes accuracy rates, maps skills, updates student profile activity.
        """
        module_clean = str(module_type).lower().strip()
        
        valid_modules = dict(PracticeAttempt.PRACTICE_TYPES)
        if module_clean not in valid_modules:
            alias_map = {
                'vocab': 'flashcard',
                'vocabulary': 'flashcard',
                'essay': 'writing',
                'audio': 'speaking',
                'sentence': 'sentence_builder',
                'mock': 'mock_exam',
                'placement': 'diagnostic',
                'audio_podcast': 'podcast'
            }
            module_clean = alias_map.get(module_clean, 'reading')

        if not skill:
            skill = cls.MODULE_SKILL_MAP.get(module_clean, 'reading')

        max_score_val = float(max_score) if max_score > 0 else 10.0
        score_val = float(score)
        accuracy_rate = round((score_val / max_score_val) * 100.0, 2)

        if band_score is None:
            if skill in ['reading', 'listening', 'writing', 'speaking', 'overall']:
                band_score = round(min(9.0, max(4.0, 4.0 + (accuracy_rate / 100.0) * 5.0)) * 2) / 2.0

        if weakness_tags is None:
            weakness_tags = []
        if metadata is None:
            metadata = {}

        if client_event_id:
            try:
                client_event_id = uuid.UUID(str(client_event_id))
            except (ValueError, TypeError, AttributeError):
                from rest_framework.exceptions import ValidationError
                raise ValidationError({'Idempotency-Key': 'Must be a UUID.'})

        attempt_values = dict(
            module_type=module_clean,
            practice_type=module_clean,
            skill=skill,
            score=score_val,
            max_score=max_score_val,
            accuracy_rate=accuracy_rate,
            band_score=band_score,
            correct_answers=correct_answers,
            total_questions=total_questions,
            time_spent_seconds=min(86400, max(0, int(time_spent_seconds or 0))),
            weakness_tags=weakness_tags,
            metadata=metadata
        )
        if client_event_id:
            if store.using_graph():
                existing = store.find_attempt_by_client_event(user, client_event_id)
                if existing is not None:
                    return existing
                attempt = store.create_attempt(
                    user=user,
                    client_event_id=client_event_id,
                    **attempt_values,
                )
            else:
                attempt, created = PracticeAttempt.objects.get_or_create(
                    user=user, client_event_id=client_event_id,
                    defaults=attempt_values,
                )
                if not created:
                    return attempt
        else:
            if store.using_graph():
                attempt = store.create_attempt(
                    user=user, client_event_id=None, **attempt_values
                )
            else:
                attempt = PracticeAttempt.objects.create(
                    user=user, client_event_id=None, **attempt_values
                )

        from django_app.features.analytics.services import AnalyticsService
        AnalyticsService.schedule_daily_summary(user.pk, timezone.localdate())

        try:
            today = timezone.now().date()
            store.touch_last_active_date(user, today)
        except Exception:
            logging.getLogger(__name__).exception('Failed to update student last-active date')

        # Publish learning event via shared EventBus
        try:
            EventBus.publish(
                event_type='practice_completed',
                user=user,
                module_type=module_clean,
                content_id=str(metadata.get('content_id', '')),
                payload={
                    'attempt_id': str(attempt.id),
                    'score': score_val,
                    'max_score': max_score_val,
                    'accuracy_rate': accuracy_rate,
                    'band_score': band_score,
                    'skill': skill,
                    'time_spent_seconds': time_spent_seconds,
                    'weakness_tags': weakness_tags,
                }
            )
        except Exception:
            logging.getLogger(__name__).exception('Failed to publish practice completion event')

        return attempt
