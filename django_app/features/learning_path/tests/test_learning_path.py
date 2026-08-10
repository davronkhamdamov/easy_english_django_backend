from django.test import TestCase
from django_app.features.identity.models import User, StudentProfile
from django_app.features.learning_path.services import LearningPathEngine


class LearningPathTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='pathtest', email='pathtest@example.com', password='password123')
        self.profile = StudentProfile.objects.create(user=self.user, target_overall_band=7.5, daily_goal_minutes=30)

    def test_generate_plans(self):
        plans = LearningPathEngine.generate_plans(self.user)
        self.assertIn('today', plans)
        self.assertIn('tomorrow', plans)
        self.assertEqual(plans['today']['daily_goal_minutes'], 30)
        self.assertEqual(len(plans['today']['tasks']), 4)
        self.assertEqual(len(plans['tomorrow']['tasks']), 3)
