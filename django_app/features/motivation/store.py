"""Backend-neutral queries for streak and achievement motivation."""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.achievements.models import AchievementModel, UserAchievementModel
from django_app.features.assessment.models import MockExamResultModel, PlacementDiagnosticResult
from django_app.features.grammar.models import UserGrammarTopicProgress
from django_app.features.identity.models import StudentProfile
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


def active_dates_in_range(user, start_date, end_date):
    if using_graph():
        attempts = GraphRepository(PracticeAttempt).filter(user=user)
        return {
            attempt.created_at.date()
            for attempt in attempts
            if attempt.created_at is not None and start_date <= attempt.created_at.date() <= end_date
        }
    return set(
        PracticeAttempt.objects.filter(
            user=user,
            created_at__date__gte=start_date,
            created_at__date__lte=end_date,
        ).values_list('created_at__date', flat=True)
    )


def milestone_progress(user):
    if using_graph():
        return (
            GraphRepository(VocabularyMastery).count(user=user, mastery_level__gte=3),
            GraphRepository(UserGrammarTopicProgress).count(user=user, status='completed'),
            GraphRepository(PlacementDiagnosticResult).exists(user=user),
            GraphRepository(MockExamResultModel).exists(user=user),
        )
    return (
        VocabularyMastery.objects.filter(user=user, mastery_level__gte=3).count(),
        UserGrammarTopicProgress.objects.filter(user=user, status='completed').count(),
        PlacementDiagnosticResult.objects.filter(user=user).exists(),
        MockExamResultModel.objects.filter(user=user).exists(),
    )


def get_or_create_achievement(badge):
    defaults = {
        'title': badge['title'],
        'description': badge['description'],
        'badge_icon': badge['badge_icon'],
        'category': badge['category'],
        'required_points': badge['target'] * 10,
    }
    if using_graph():
        repository = GraphRepository(AchievementModel)
        achievement = repository.first(id=badge['id'])
        if achievement is not None:
            return achievement, False
        return repository.create(id=badge['id'], **defaults), True
    return AchievementModel.objects.get_or_create(id=badge['id'], defaults=defaults)


def get_or_create_user_achievement(user, achievement):
    if using_graph():
        repository = GraphRepository(UserAchievementModel)
        unlocked = repository.first(user=user, achievement=achievement)
        if unlocked is not None:
            return unlocked, False
        return repository.create(user=user, achievement=achievement), True
    return UserAchievementModel.objects.get_or_create(user=user, achievement=achievement)
