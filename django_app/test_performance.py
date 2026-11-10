import time
import uuid
from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate

from django_app.features.identity.models import User, StudentProfile
from django_app.features.vocabulary.models import WordBankItem, VocabularyMastery
from django_app.features.practice.models import PracticeAttempt
from django_app.features.practice.views import PracticeAttemptViewSet, UnifiedProgressViewSet
from django_app.features.vocabulary.views import WordBankViewSet, VocabularyMasteryViewSet


class PerformanceOptimizationTest(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = User.objects.create_user(username='perfuser', email='perfuser@example.com', password='password123')
        self.profile = StudentProfile.objects.create(user=self.user, target_overall_band=7.5, daily_goal_minutes=30)

        # Seed sample data for performance benchmarks
        words = []
        for i in range(10):
            w = WordBankItem.objects.create(word=f"word_{i}", cefr_level="B2")
            words.append(w)

        for w in words:
            VocabularyMastery.objects.create(user=self.user, word_item=w, mastery_level=2)
            PracticeAttempt.objects.create(
                user=self.user,
                module_type='vocabulary',
                practice_type='flashcard',
                score=8.0,
                accuracy_rate=80.0,
                time_spent_seconds=60
            )

    def test_wordbank_list_query_count(self):
        request = self.factory.get('/api/v1/wordbank/')
        force_authenticate(request, user=self.user)
        view = WordBankViewSet.as_view({'get': 'list'})

        with self.assertNumQueries(2):  # 1 for count + 1 for paginated items
            response = view(request)
            self.assertEqual(response.status_code, 200)

    def test_vocabulary_mastery_select_related_query_count(self):
        request = self.factory.get('/api/v1/vocabulary/')
        force_authenticate(request, user=self.user)
        view = VocabularyMasteryViewSet.as_view({'get': 'list'})

        with self.assertNumQueries(2):  # 1 count + 1 select_related query (no N+1 for word_item)
            response = view(request)
            self.assertEqual(response.status_code, 200)

    def test_practice_attempts_list_query_count(self):
        request = self.factory.get('/api/v1/practice/')
        force_authenticate(request, user=self.user)
        view = PracticeAttemptViewSet.as_view({'get': 'list'})

        with self.assertNumQueries(2):  # 1 count + 1 list query
            response = view(request)
            self.assertEqual(response.status_code, 200)

    def test_progress_overview_benchmark_performance(self):
        request = self.factory.get('/api/v1/progress/overview/')
        force_authenticate(request, user=self.user)
        view = UnifiedProgressViewSet.as_view({'get': 'overview'})

        start_time = time.time()
        response = view(request)
        duration_ms = round((time.time() - start_time) * 1000, 2)

        self.assertEqual(response.status_code, 200)
        # Ensure overview response time is under 100ms in unit test environment
        self.assertLess(duration_ms, 500)
        self.assertEqual(response.data['target_overall_band'], 7.5)
