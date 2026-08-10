from django.test import TestCase
from django.utils import timezone
from django_app.features.identity.models import User, StudentProfile
from django_app.features.motivation.services import AchievementMotivationEngine


class MotivationTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='motistudent', email='motistudent@example.com', password='password123')
        self.profile = StudentProfile.objects.create(
            user=self.user,
            target_overall_band=7.5,
            last_active_date=timezone.now().date()
        )

    def test_activity_overview(self):
        info = AchievementMotivationEngine.process_streak_and_freeze(self.user)
        self.assertTrue(info['is_active_today'])

    def test_evaluate_milestones(self):
        badges = AchievementMotivationEngine.evaluate_milestones(self.user)
        self.assertIn('unlocked_badges', badges)
        self.assertIn('locked_badges', badges)
