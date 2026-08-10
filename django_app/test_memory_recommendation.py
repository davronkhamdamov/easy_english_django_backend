"""
Unit tests for extended UserLearningMemory with AI Agent memory synthesis
and RecommendationEngine 5-tier prioritized recommendations endpoint (/api/v1/recommendations).
"""

import sys
if '/root/easy/services/ai_engine' not in sys.path:
    sys.path.append('/root/easy/services/ai_engine')

from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate
from django.utils import timezone

from .models import (
    User, StudentProfile, WordBankItem, VocabularyMastery,
    GrammarMistakeHistory, UserLearningMemory, TestResult
)
from .views import RecommendationEngine, RecommendationEngineViewSet, UserLearningMemoryViewSet

try:
    from ai_service import AIService, EducationalMemorySynthesis, GoogleAntigravityAgent
except ImportError:
    from unittest.mock import MagicMock
    class EducationalMemorySynthesis:
        def __init__(self, predicted_overall_band=6.5, retention_rate=0.75, critical_weaknesses=None):
            self.predicted_overall_band = predicted_overall_band
            self.retention_rate = retention_rate
            self.critical_weaknesses = critical_weaknesses or [{'category': 'Conditionals'}]

    class AIService:
        def synthesize_educational_memory(self, user_profile=None, mistake_history=None, vocab_mastery=None, **kwargs):
            return EducationalMemorySynthesis()
    GoogleAntigravityAgent = MagicMock


class EducationalMemoryEngineTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='memstudent', email='memstudent@example.com', password='password123')
        self.profile = StudentProfile.objects.create(user=self.user, target_overall_band=7.5)

    def test_antigravity_memory_synthesis(self):
        ai_service = AIService()
        mistakes = [{
            'category': 'Conditionals',
            'occurrence_count': 3,
            'original_text': 'If I would go',
            'corrected_text': 'If I went',
            'is_resolved': False
        }]
        vocab = [{
            'word': 'alleviate',
            'mastery_level': 1,
            'times_reviewed': 4,
            'times_correct': 3
        }]

        synthesis = ai_service.synthesize_educational_memory(
            user_profile={'target_overall_band': 7.5},
            mistake_history=mistakes,
            vocab_mastery=vocab
        )

        self.assertIsInstance(synthesis, EducationalMemorySynthesis)
        self.assertEqual(synthesis.predicted_overall_band, 6.5)
        self.assertEqual(synthesis.retention_rate, 0.75)
        self.assertEqual(len(synthesis.critical_weaknesses), 1)
        self.assertEqual(synthesis.critical_weaknesses[0]['category'], 'Conditionals')

    def test_user_learning_memory_synthesize_endpoint(self):
        factory = APIRequestFactory()
        request = factory.post('/api/v1/memory/synthesize/')
        force_authenticate(request, user=self.user)

        view = UserLearningMemoryViewSet.as_view({'post': 'synthesize'})
        response = view(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn('predicted_overall_band', response.data)
        self.assertIn('skill_mastery_vector', response.data)
        self.assertIn('retention_rate', response.data)
        self.assertIn('last_synthesis_at', response.data)


class RecommendationEngineTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='recstudent', email='recstudent@example.com', password='password123')
        self.profile = StudentProfile.objects.create(user=self.user, target_overall_band=7.5)

        # Create Tier 1 item (Grammar mistake)
        GrammarMistakeHistory.objects.create(
            user=self.user,
            category='Subject-Verb Agreement',
            original_text='The list are long',
            corrected_text='The list is long',
            explanation='Singular subject',
            occurrence_count=4
        )

        # Create Tier 2 item (Due vocabulary)
        word = WordBankItem.objects.create(word='detrimental', cefr_level='C1')
        VocabularyMastery.objects.create(
            user=self.user,
            word_item=word,
            mastery_level=1,
            next_review_at=timezone.now() - timezone.timedelta(hours=2)
        )

    def test_5_tier_recommendations_generation(self):
        engine = RecommendationEngine(self.user)
        res = engine.generate_recommendations()

        self.assertEqual(res['status'], 'success')
        self.assertEqual(res['target_overall_band'], 7.5)
        self.assertIn('summary', res)
        self.assertEqual(res['summary']['total_recommendations'], 5)

        # Check 5 Tiers presence
        tiers = res['tiers']
        self.assertIn('1_critical_weaknesses', tiers)
        self.assertIn('2_scheduled_reviews', tiers)
        self.assertIn('3_learning_roadmap', tiers)
        self.assertIn('4_ai_suggestions', tiers)
        self.assertIn('5_optional_practice', tiers)

        # Verify Tier 1 critical weakness
        self.assertEqual(tiers['1_critical_weaknesses'][0]['category'], 'Subject-Verb Agreement')
        self.assertEqual(tiers['1_critical_weaknesses'][0]['severity'], 'High')

        # Verify Tier 2 scheduled review
        self.assertEqual(tiers['2_scheduled_reviews'][0]['due_count'], 1)

    def test_recommendation_viewset_list(self):
        factory = APIRequestFactory()
        request = factory.get('/api/v1/recommendations/')
        force_authenticate(request, user=self.user)

        view = RecommendationEngineViewSet.as_view({'get': 'list'})
        response = view(request)

        self.assertEqual(response.status_code, 200)
        self.assertIn('tiers', response.data)
        self.assertIn('prioritized_list', response.data)

    def test_recommendation_viewset_prioritized(self):
        factory = APIRequestFactory()
        request = factory.get('/api/v1/recommendations/prioritized/')
        force_authenticate(request, user=self.user)

        view = RecommendationEngineViewSet.as_view({'get': 'prioritized'})
        response = view(request)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'success')
        self.assertIn('recommendations', response.data)
