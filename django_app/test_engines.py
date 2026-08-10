"""
Unit tests for LearningPathEngine and AchievementMotivationEngine.
"""

import sys
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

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


def test_activity_breakdown_logic():
    """
    Verifies AchievementMotivationEngine activity breakdown logic.
    """
    from django_app.views import AchievementMotivationEngine
    from django_app.models import StudentProfile, PracticeAttempt

    user = MagicMock()
    user.email = "activity_user@example.com"

    today = date.today()

    profile_mock = MagicMock()
    profile_mock.last_active_date = today

    StudentProfile.objects.get_or_create = MagicMock(return_value=(profile_mock, False))
    PracticeAttempt.objects.filter = MagicMock(return_value=MagicMock(values_list=MagicMock(return_value=[])))

    streak_info = AchievementMotivationEngine.process_streak_and_freeze(user)

    assert streak_info['is_active_today'] is True
    assert len(streak_info['weekly_breakdown']) == 7
    print("test_activity_breakdown_logic passed successfully!")


if __name__ == '__main__':
    test_learning_path_engine_structure()
    test_activity_breakdown_logic()
