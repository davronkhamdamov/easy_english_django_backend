"""
Unit tests for LearningPathEngine and AchievementMotivationEngine.
"""

import django
from django.conf import settings
from unittest.mock import MagicMock
from datetime import date, timedelta

if not settings.configured:
    settings.configure(
        INSTALLED_APPS=[
            'django.contrib.contenttypes',
            'django.contrib.auth',
            'rest_framework',
            'django_app',
        ],
        DATABASES={
            'default': {
                'ENGINE': 'django.db.backends.sqlite3',
                'NAME': ':memory:',
            }
        },
        SECRET_KEY='test_secret_key',
    )
    django.setup()


def test_learning_path_engine_structure():
    """
    Verifies that LearningPathEngine generates valid Today & Tomorrow daily study plans.
    """
    from django_app.views import LearningPathEngine
    from django_app.models import StudentProfile, PlacementDiagnosticResult, UserLearningMemory, VocabularyMastery, PracticeAttempt

    user = MagicMock()
    user.email = "test@example.com"

    profile_mock = MagicMock()
    profile_mock.daily_goal_minutes = 30
    profile_mock.target_writing_band = 7.5
    profile_mock.target_speaking_band = 7.5

    StudentProfile.objects.get_or_create = MagicMock(return_value=(profile_mock, False))
    PlacementDiagnosticResult.objects.filter = MagicMock(return_value=MagicMock(order_by=MagicMock(return_value=MagicMock(first=MagicMock(return_value=None)))))
    UserLearningMemory.objects.filter = MagicMock(return_value=MagicMock(first=MagicMock(return_value=None)))
    VocabularyMastery.objects.filter = MagicMock(return_value=MagicMock(count=MagicMock(return_value=12)))
    PracticeAttempt.objects.filter = MagicMock(return_value=MagicMock(values_list=MagicMock(return_value=['vocabulary'])))

    plans = LearningPathEngine.generate_plans(user)

    assert 'today' in plans
    assert 'tomorrow' in plans
    assert plans['today']['daily_goal_minutes'] == 30
    assert len(plans['today']['tasks']) == 4
    assert plans['today']['tasks'][0]['is_completed'] is True
    assert len(plans['tomorrow']['tasks']) == 3
    print("test_learning_path_engine_structure passed successfully!")


def test_streak_and_freeze_logic():
    """
    Verifies AchievementMotivationEngine streak tracking and streak freeze protection logic.
    """
    from django_app.views import AchievementMotivationEngine
    from django_app.models import StudentProfile, PracticeAttempt

    user = MagicMock()
    user.email = "streak_user@example.com"

    today = date.today()
    yesterday = today - timedelta(days=1)
    two_days_ago = today - timedelta(days=2)

    profile_mock = MagicMock()
    profile_mock.streak_count = 5
    profile_mock.last_active_date = two_days_ago
    profile_mock.streak_freeze_count = 1
    profile_mock.last_freeze_used_date = None

    StudentProfile.objects.get_or_create = MagicMock(return_value=(profile_mock, False))
    PracticeAttempt.objects.filter = MagicMock(return_value=MagicMock(values_list=MagicMock(return_value=[])))

    streak_info = AchievementMotivationEngine.process_streak_and_freeze(user)

    assert profile_mock.streak_freeze_count == 0 # 1 shield consumed
    assert profile_mock.last_freeze_used_date == yesterday # freeze applied to missed day
    assert streak_info['freeze_protected_yesterday'] is True
    assert len(streak_info['weekly_breakdown']) == 7
    print("test_streak_and_freeze_logic passed successfully!")


if __name__ == '__main__':
    test_learning_path_engine_structure()
    test_streak_and_freeze_logic()
