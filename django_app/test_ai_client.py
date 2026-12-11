import unittest
from unittest.mock import patch, MagicMock
from django.test import TestCase

from django_app.shared.ai.client import AIEngineClient
from django_app.shared.ai.exceptions import (
    AIEngineError,
    AIEngineUnavailable,
    AIEngineTimeout,
    AIEngineAuthenticationError,
    AIEngineRateLimited,
    AIEngineInvalidResponse,
)
from django_app.shared.ai.types import (
    WritingEvaluationResult,
    SpeakingEvaluationResult,
    MemorySynthesisResult,
    GrammarFeedbackResult,
    VocabularyGenerationResult,
)


class AIEngineClientTest(TestCase):
    def setUp(self):
        self.client = AIEngineClient(base_url="http://ai-engine-test:8001", api_key="test-secret-key")

    @patch('django_app.shared.ai.client.urllib.request.urlopen')
    def test_evaluate_writing_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = json_bytes({
            "status": "success",
            "request_id": "req-w1",
            "result": {
                "overall_band": 7.5,
                "task_achievement_score": 7.5,
                "coherence_cohesion_score": 8.0,
                "lexical_resource_score": 7.0,
                "grammar_accuracy_score": 7.5,
                "sub_scores": {"Cohesion": 8.0},
                "strengths": ["Clear structure"],
                "weaknesses": ["Minor grammatical slips"]
            }
        })
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        res = self.client.evaluate_writing("usr_123", "Sample essay text", task_type="task_2", request_id="req-w1")

        self.assertIsInstance(res, WritingEvaluationResult)
        self.assertEqual(res.overall_band, 7.5)
        self.assertEqual(res.coherence_cohesion_score, 8.0)
        self.assertEqual(res.request_id, "req-w1")

    @patch('django_app.shared.ai.client.urllib.request.urlopen')
    def test_evaluate_speaking_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = json_bytes({
            "status": "success",
            "request_id": "req-s1",
            "result": {
                "overall_band": 7.0,
                "fluency_coherence_score": 7.0,
                "lexical_resource_score": 7.0,
                "grammatical_range_score": 6.5,
                "pronunciation_score": 7.5,
                "transcript": "Hello, today I will talk about..."
            }
        })
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        res = self.client.evaluate_speaking("usr_123", transcript="Hello, today I will talk about...", prompt_type="part_2", request_id="req-s1")

        self.assertIsInstance(res, SpeakingEvaluationResult)
        self.assertEqual(res.overall_band, 7.0)
        self.assertEqual(res.pronunciation_score, 7.5)
        self.assertEqual(res.transcript, "Hello, today I will talk about...")

    @patch('django_app.shared.ai.client.urllib.request.urlopen')
    def test_synthesize_memory_success(self, mock_urlopen):
        mock_response = MagicMock()
        mock_response.read.return_value = json_bytes({
            "status": "success",
            "request_id": "req-m1",
            "result": {
                "predicted_overall_band": 7.0,
                "skill_mastery_vector": {"reading": 7.5, "writing": 6.5},
                "retention_rate": 0.88,
                "weak_grammar_topics": ["Inversion"],
                "vocabulary_gaps": ["C1 Academic"],
                "ai_coach_notes": "Great progress on reading speed."
            }
        })
        mock_response.__enter__.return_value = mock_response
        mock_urlopen.return_value = mock_response

        res = self.client.synthesize_learning_memory(
            user_profile={"target_overall_band": 7.5},
            mistake_history=[],
            vocab_mastery=[],
            request_id="req-m1"
        )

        self.assertIsInstance(res, MemorySynthesisResult)
        self.assertEqual(res.predicted_overall_band, 7.0)
        self.assertEqual(res.retention_rate, 0.88)
        self.assertEqual(res.weak_grammar_topics, ["Inversion"])

    @patch.object(AIEngineClient, '_make_request', side_effect=AIEngineUnavailable('Offline'))
    def test_writing_outage_does_not_return_a_band_score(self, _request):
        with self.assertRaises(AIEngineUnavailable):
            self.client.evaluate_writing("usr_test", "Essay text")

    @patch.object(AIEngineClient, '_make_request', return_value={
        'strengths': ['Clear topic sentence'],
        'grammar_corrections': ['Use a past tense verb'],
    })
    def test_engine_qualitative_writing_feedback_does_not_invent_a_band(self, request):
        result = self.client.evaluate_writing("usr_test", "Essay text")
        self.assertIsNone(result.overall_band)
        self.assertEqual(result.strengths, ['Clear topic sentence'])
        self.assertEqual(result.feedback['grammar_corrections'], ['Use a past tense verb'])
        self.assertEqual(request.call_args.args[1]['essay_text'], 'Essay text')

    def test_architecture_no_direct_provider_sdks_in_services(self):
        """
        Architecture assertion: verifies Django app services do NOT import openai/google.generativeai directly.
        """
        import sys
        forbidden_modules = ['openai', 'google.generativeai', 'google.genai', 'whisper']
        for mod in forbidden_modules:
            self.assertNotIn(mod, sys.modules, f"Forbidden AI provider SDK '{mod}' was imported in Django environment!")


def json_bytes(data: dict) -> bytes:
    import json
    return json.dumps(data).encode('utf-8')
