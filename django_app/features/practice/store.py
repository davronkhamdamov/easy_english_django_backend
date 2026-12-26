"""Backend-neutral persistence helpers for practice attempts and progress inputs.

The Django ORM remains the default local backend. When the shared graph backend
is enabled, every practice read/write uses GraphRepository instead of
``Model.objects`` so the practice feature never touches PostgreSQL through the
ORM in graph mode.
"""

import datetime

from django.utils import timezone

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import MockExamResultModel, PlacementDiagnosticResult
from django_app.features.grammar.models import GrammarMistakeHistory
from django_app.features.identity.models import StudentProfile

from .models import PracticeAttempt


def using_graph() -> bool:
    return graph_backend_enabled()


def _apply_derived_attempt_fields(attempt: PracticeAttempt) -> None:
    """Mirror ``PracticeAttempt.save()`` derived fields for the graph path."""
    if attempt.practice_type and not attempt.module_type:
        attempt.module_type = attempt.practice_type
    elif attempt.module_type and not attempt.practice_type:
        attempt.practice_type = attempt.module_type

    if attempt.max_score and attempt.max_score > 0:
        attempt.accuracy_rate = round(float(attempt.score / attempt.max_score) * 100.0, 2)


def attempt_local_date(attempt: PracticeAttempt) -> datetime.date | None:
    if attempt.created_at is None:
        return None
    if timezone.is_aware(attempt.created_at):
        return timezone.localtime(attempt.created_at).date()
    return attempt.created_at.date()


# -- Student profile --------------------------------------------------------


def get_or_create_profile(user):
    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user=user)
        if profile is not None:
            return profile, False
        return repository.create(user=user), True
    return StudentProfile.objects.get_or_create(user=user)


def touch_last_active_date(user, date_value: datetime.date) -> None:
    if using_graph():
        profile, _ = get_or_create_profile(user)
        GraphRepository(StudentProfile).update(profile, last_active_date=date_value)
        return
    profile, _ = StudentProfile.objects.get_or_create(user=user)
    profile.last_active_date = date_value
    profile.save()


# -- Practice attempts ------------------------------------------------------


def list_attempts(user, *, order_by=('-created_at',)):
    if using_graph():
        return GraphRepository(PracticeAttempt).filter(
            user=user,
            order_by=order_by,
            select_related=('user',),
        )
    return PracticeAttempt.objects.filter(user=user).order_by(*order_by)


def get_attempt(user, pk) -> PracticeAttempt:
    if using_graph():
        repository = GraphRepository(PracticeAttempt)
        return repository.get(pk=pk, user=user, select_related=('user',))
    return PracticeAttempt.objects.get(pk=pk, user=user)


def find_attempt_by_client_event(user, client_event_id) -> PracticeAttempt | None:
    if using_graph():
        return GraphRepository(PracticeAttempt).first(
            user=user,
            client_event_id=client_event_id,
            select_related=('user',),
        )
    return PracticeAttempt.objects.filter(
        user=user,
        client_event_id=client_event_id,
    ).first()


def create_attempt(user, **values) -> PracticeAttempt:
    if using_graph():
        attempt = PracticeAttempt(user=user, **values)
        _apply_derived_attempt_fields(attempt)
        payload = {
            field.attname: getattr(attempt, field.attname)
            for field in PracticeAttempt._meta.concrete_fields
            if field.name != 'user'
        }
        # Pass the user instance so the hydrated response serializer does not
        # fall back to an ORM lookup for the read-only ``user`` relation.
        payload['user'] = user
        return GraphRepository(PracticeAttempt).create(**payload)
    attempt = PracticeAttempt(user=user, **values)
    attempt.save()
    return attempt


def update_attempt(instance: PracticeAttempt, **changes) -> PracticeAttempt:
    for key, value in changes.items():
        setattr(instance, key, value)
    if using_graph():
        _apply_derived_attempt_fields(instance)
        GraphRepository(PracticeAttempt).update(instance)
        return instance
    instance.save()
    return instance


def delete_attempt(instance: PracticeAttempt) -> None:
    if using_graph():
        GraphRepository(PracticeAttempt).delete(instance)
        return
    instance.delete()


# -- Progress inputs --------------------------------------------------------


def get_overview_inputs(user):
    """Return (profile, attempts, recent_mock, diagnostic, mistakes) for overview."""
    profile, _ = get_or_create_profile(user)
    if using_graph():
        attempts = GraphRepository(PracticeAttempt).filter(
            user=user,
            order_by='created_at',
        )
        recent_mock = _first(
            GraphRepository(MockExamResultModel).filter(
                user=user, order_by='-created_at', limit=1,
            )
        )
        diagnostic = _first(
            GraphRepository(PlacementDiagnosticResult).filter(
                user=user, order_by='-created_at', limit=1,
            )
        )
        mistakes = GraphRepository(GrammarMistakeHistory).filter(
            user=user,
            is_resolved=False,
        )
        return profile, attempts, recent_mock, diagnostic, mistakes

    attempts = list(PracticeAttempt.objects.filter(user=user).order_by('created_at'))
    recent_mock = MockExamResultModel.objects.filter(user=user).order_by('-created_at').first()
    diagnostic = PlacementDiagnosticResult.objects.filter(user=user).order_by('-created_at').first()
    mistakes = list(GrammarMistakeHistory.objects.filter(user=user, is_resolved=False))
    return profile, attempts, recent_mock, diagnostic, mistakes


def get_trend_inputs(user, start_date: datetime.date, end_date: datetime.date):
    """Return (profile, attempts) in the inclusive local-date range."""
    profile, _ = get_or_create_profile(user)
    if using_graph():
        tz = timezone.get_current_timezone()
        start_dt = timezone.make_aware(
            datetime.datetime.combine(start_date, datetime.time.min), tz,
        )
        end_dt = timezone.make_aware(
            datetime.datetime.combine(end_date + datetime.timedelta(days=1), datetime.time.min), tz,
        )
        attempts = GraphRepository(PracticeAttempt).filter(
            user=user,
            created_at__gte=start_dt,
            created_at__lt=end_dt,
            order_by='created_at',
        )
        return profile, attempts

    attempts = list(
        PracticeAttempt.objects.filter(
            user=user,
            created_at__date__gte=start_date,
            created_at__date__lte=end_date,
        ).order_by('created_at')
    )
    return profile, attempts


def _first(rows):
    return rows[0] if rows else None
