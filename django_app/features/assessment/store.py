"""Backend-neutral persistence helpers for the assessment feature.

Local environments without ``NEO4J_URI`` keep using the Django ORM. Once the
graph backend is enabled, assessment reads and writes go through
``GraphRepository`` while the existing serializers, scoring, permissions, and
response shapes stay unchanged.

Nested mock-exam sections/questions are loaded into Django's prefetch cache so
the existing serializers never fall back to the relational reverse managers.
"""

from __future__ import annotations

import logging
import uuid

from django.utils import timezone

from django_app.shared.events.bus import EventBus
from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import (
    MockExamPaperModel,
    MockExamQuestionModel,
    MockExamResultModel,
    MockExamSectionModel,
    PlacementDiagnosticResult,
    TestResult,
)

logger = logging.getLogger(__name__)


def using_graph() -> bool:
    return graph_backend_enabled()


def attach_related(instance, field_name: str, value) -> None:
    """Prime Django's forward-FK cache with an already-known related row."""
    instance._state.fields_cache[field_name] = value


# -- user-scoped results (PlacementDiagnosticResult, TestResult, MockExamResult)


def list_user_results(model, user, *, order_by: str = '-created_at'):
    if using_graph():
        records = GraphRepository(model).filter(user=user, order_by=order_by)
        for record in records:
            attach_related(record, 'user', user)
        return records
    return model.objects.filter(user=user).order_by(order_by)


def get_user_result(model, user, pk):
    if using_graph():
        record = GraphRepository(model).get(
            **{model._meta.pk.attname: pk, 'user': user}
        )
        attach_related(record, 'user', user)
        return record
    return model.objects.get(pk=pk, user=user)


def create_user_result(model, user, **fields):
    if using_graph():
        return GraphRepository(model).create(user=user, **fields)
    return model.objects.create(user=user, **fields)


# -- student profile


def get_or_create_profile(user):
    from django_app.features.identity.models import StudentProfile

    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user=user)
        if profile is not None:
            return profile, False
        return repository.create(user=user), True
    return StudentProfile.objects.get_or_create(user=user)


def save_profile(profile, **fields):
    for field, value in fields.items():
        setattr(profile, field, value)
    if using_graph():
        GraphRepository(type(profile)).update(profile, **fields)
        return profile
    profile.save()
    return profile


# -- mock exam papers


def attach_paper_children(paper):
    """Populate ``sections`` and ``questions`` for a graph-backed paper.

    The graph path cannot use Django's reverse relation managers, so the
    serializers read these lists directly from Django's prefetch cache.
    """
    if not using_graph():
        return paper
    sections = GraphRepository(MockExamSectionModel).filter(paper=paper, order_by='pk')
    for section in sections:
        questions = GraphRepository(MockExamQuestionModel).filter(
            section=section, order_by=('order_index', 'pk')
        )
        section._prefetched_objects_cache = {'questions': questions}
    paper._prefetched_objects_cache = {'sections': sections}
    return paper


def list_mock_papers(*, exam_type: str | None = None):
    if using_graph():
        lookups = {'order_by': 'pk'}
        if exam_type:
            lookups['exam_type__iexact'] = exam_type
        papers = GraphRepository(MockExamPaperModel).filter(**lookups)
        return [attach_paper_children(paper) for paper in papers]
    queryset = MockExamPaperModel.objects.all()
    if exam_type:
        queryset = queryset.filter(exam_type__iexact=exam_type)
    return queryset


def get_mock_paper(pk):
    if using_graph():
        try:
            paper = GraphRepository(MockExamPaperModel).get_by_pk(pk)
        except MockExamPaperModel.DoesNotExist:
            return None
        return attach_paper_children(paper)
    return MockExamPaperModel.objects.filter(pk=pk).first()


# -- mock exam catalog content reused by assessment and daily quest


def published_practice_contents():
    from django_app.features.practice.models import PracticeContent

    if using_graph():
        return GraphRepository(PracticeContent).filter(
            is_published=True, order_by=('module', 'title', 'id')
        )
    return PracticeContent.objects.filter(is_published=True)


def reading_lessons():
    from django_app.features.reading.models import ReadingLessonModel

    if using_graph():
        return GraphRepository(ReadingLessonModel).all(order_by='created_at')
    return ReadingLessonModel.objects.all().order_by('created_at')


# -- mock exam results


def save_mock_result(user, client_event_id, result_values):
    if using_graph():
        repository = GraphRepository(MockExamResultModel)
        if client_event_id:
            existing = repository.first(user=user, client_event_id=client_event_id)
            if existing is not None:
                attach_related(existing, 'user', user)
                return existing, False
        result = repository.create(
            user=user, client_event_id=client_event_id, **dict(result_values)
        )
        return result, True
    if client_event_id:
        return MockExamResultModel.objects.get_or_create(
            user=user, client_event_id=client_event_id, defaults=result_values
        )
    return (
        MockExamResultModel.objects.create(
            user=user, client_event_id=None, **result_values
        ),
        True,
    )


# -- graph-mode practice attempt logging (mirrors PracticeAttemptService)


_MODULE_SKILL_MAP = {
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

_MODULE_ALIASES = {
    'vocab': 'flashcard',
    'vocabulary': 'flashcard',
    'essay': 'writing',
    'audio': 'speaking',
    'sentence': 'sentence_builder',
    'mock': 'mock_exam',
    'placement': 'diagnostic',
    'audio_podcast': 'podcast',
}


def _normalize_practice_module(module_type):
    from django_app.features.practice.models import PracticeAttempt

    module_clean = str(module_type).lower().strip()
    if module_clean not in dict(PracticeAttempt.PRACTICE_TYPES):
        module_clean = _MODULE_ALIASES.get(module_clean, 'reading')
    return module_clean


def log_practice_attempt(
    user,
    module_type: str,
    score: float,
    max_score: float = 10.0,
    time_spent_seconds: int = 0,
    skill: str | None = None,
    band_score: float | None = None,
    correct_answers: int = 0,
    total_questions: int = 0,
    weakness_tags: list | None = None,
    metadata: dict | None = None,
    client_event_id=None,
):
    """Graph equivalent of ``PracticeAttemptService.log_attempt``.

    It keeps the same normalization, accuracy/band defaults, idempotency key
    validation, profile last-active update, analytics scheduling hook, and
    ``practice_completed`` event publishing without touching the ORM.
    """
    from django_app.features.identity.models import StudentProfile
    from django_app.features.practice.models import PracticeAttempt
    from rest_framework.exceptions import ValidationError

    module_clean = _normalize_practice_module(module_type)
    if not skill:
        skill = _MODULE_SKILL_MAP.get(module_clean, 'reading')

    max_score_val = float(max_score) if max_score > 0 else 10.0
    score_val = float(score)
    accuracy_rate = round((score_val / max_score_val) * 100.0, 2)

    if band_score is None:
        if skill in ['reading', 'listening', 'writing', 'speaking', 'overall']:
            band_score = round(
                min(9.0, max(4.0, 4.0 + (accuracy_rate / 100.0) * 5.0)) * 2
            ) / 2.0

    if weakness_tags is None:
        weakness_tags = []
    if metadata is None:
        metadata = {}

    if client_event_id:
        try:
            client_event_id = uuid.UUID(str(client_event_id))
        except (ValueError, TypeError, AttributeError):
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
        metadata=metadata,
    )
    repository = GraphRepository(PracticeAttempt)
    if client_event_id:
        existing = repository.first(user=user, client_event_id=client_event_id)
        if existing is not None:
            attach_related(existing, 'user', user)
            return existing
        attempt = repository.create(
            user=user, client_event_id=client_event_id, **attempt_values
        )
    else:
        attempt = repository.create(
            user=user, client_event_id=None, **attempt_values
        )

    from django_app.features.analytics.services import AnalyticsService

    AnalyticsService.schedule_daily_summary(user.pk, timezone.localdate())

    try:
        profile, _ = get_or_create_profile(user)
        profile.last_active_date = timezone.now().date()
        save_profile(profile, last_active_date=profile.last_active_date)
    except Exception:
        logger.exception('Failed to update student last-active date')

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
            },
        )
    except Exception:
        logger.exception('Failed to publish practice completion event')

    return attempt


__all__ = [
    'MockExamPaperModel',
    'MockExamResultModel',
    'PlacementDiagnosticResult',
    'TestResult',
    'attach_paper_children',
    'attach_related',
    'create_user_result',
    'get_mock_paper',
    'get_or_create_profile',
    'get_user_result',
    'list_mock_papers',
    'list_user_results',
    'log_practice_attempt',
    'published_practice_contents',
    'reading_lessons',
    'save_mock_result',
    'save_profile',
    'using_graph',
]
