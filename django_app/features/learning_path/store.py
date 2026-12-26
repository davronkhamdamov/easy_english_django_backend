"""Backend-neutral inputs for daily learning-plan generation."""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import PlacementDiagnosticResult
from django_app.features.identity.models import StudentProfile
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyMastery


def using_graph() -> bool:
    return graph_backend_enabled()


def get_or_create_profile(user):
    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user=user)
        if profile is not None:
            return profile, False
        return repository.create(user=user), True
    return StudentProfile.objects.get_or_create(user=user)


def get_plan_inputs(user, now):
    if using_graph():
        today_date = now.date()
        profile, _ = get_or_create_profile(user)

        diagnostics = GraphRepository(PlacementDiagnosticResult).filter(
            user=user, order_by='-created_at', limit=1
        )
        diagnostic = diagnostics[0] if diagnostics else None
        memory = GraphRepository(UserLearningMemory).first(user=user)
        due_vocab_count = GraphRepository(VocabularyMastery).count(
            user=user, next_review_at__lte=now
        )
        attempts = GraphRepository(PracticeAttempt).filter(user=user)
        completed_modules = {
            attempt.module_type
            for attempt in attempts
            if attempt.created_at is not None and attempt.created_at.date() == today_date
        }
        return profile, diagnostic, memory, due_vocab_count, completed_modules

    profile, _ = StudentProfile.objects.get_or_create(user=user)
    diagnostic = PlacementDiagnosticResult.objects.filter(user=user).order_by('-created_at').first()
    memory = UserLearningMemory.objects.filter(user=user).first()
    due_vocab_count = VocabularyMastery.objects.filter(user=user, next_review_at__lte=now).count()
    attempts_today = PracticeAttempt.objects.filter(user=user, created_at__date=now.date())
    completed_modules = set(attempts_today.values_list('module_type', flat=True))
    return profile, diagnostic, memory, due_vocab_count, completed_modules
