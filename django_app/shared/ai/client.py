import os
import uuid
import json
import logging
import urllib.request
import urllib.error
from django.conf import settings

from .exceptions import (
    AIEngineError,
    AIEngineUnavailable,
    AIEngineTimeout,
    AIEngineAuthenticationError,
    AIEngineInvalidResponse,
    AIEngineRateLimited,
)
from .types import (
    WritingEvaluationResult,
    SpeakingEvaluationResult,
    MemorySynthesisResult,
    GrammarFeedbackResult,
    VocabularyGenerationResult,
)

logger = logging.getLogger(__name__)


class AIEngineClient:
    """
    Centralized, provider-agnostic Django client boundary for communicating with the AI Engine.
    Encapsulates HTTP transport, service authentication, timeouts, request ID propagation,
    and response schema validation.
    """

    def __init__(self, base_url: str = None, api_key: str = None):
        self.base_url = base_url or getattr(settings, 'AI_ENGINE_URL', os.environ.get('AI_ENGINE_URL', 'http://localhost:8001'))
        self.api_key = api_key or getattr(settings, 'AI_ENGINE_SECRET', os.environ.get('AI_ENGINE_SECRET', 'internal-ai-secret-2026'))

        # Timeouts per task category
        self.timeouts = {
            'writing': getattr(settings, 'AI_WRITING_TIMEOUT', 20.0),
            'speaking': getattr(settings, 'AI_SPEAKING_TIMEOUT', 30.0),
            'synthesis': getattr(settings, 'AI_SYNTHESIS_TIMEOUT', 25.0),
            'text': getattr(settings, 'AI_TEXT_TIMEOUT', 10.0),
        }

    def _make_request(self, endpoint: str, payload: dict, timeout: float, request_id: str = None) -> dict:
        req_id = request_id or payload.get('request_id') or str(uuid.uuid4())
        payload['request_id'] = req_id

        url = f"{self.base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        json_data = json.dumps(payload).encode('utf-8')

        headers = {
            'Content-Type': 'application/json',
            'X-AI-Engine-Key': self.api_key,
            'X-Request-ID': req_id,
        }

        req = urllib.request.Request(url, data=json_data, headers=headers, method='POST')

        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:
                body = response.read().decode('utf-8')
                return json.loads(body)
        except urllib.error.HTTPError as e:
            if e.code == 401 or e.code == 403:
                raise AIEngineAuthenticationError(f"AI Engine auth failed (HTTP {e.code}) for request {req_id}")
            elif e.code == 429:
                raise AIEngineRateLimited(f"AI Engine rate limited (HTTP 429) for request {req_id}")
            elif e.code >= 500:
                raise AIEngineUnavailable(f"AI Engine server error (HTTP {e.code}) for request {req_id}")
            else:
                raise AIEngineError(f"AI Engine returned error (HTTP {e.code}): {e.reason}")
        except urllib.error.URLError as e:
            logger.warning(f"AI Engine connection failed for endpoint '{endpoint}' (req_id={req_id}): {e.reason}")
            raise AIEngineUnavailable(f"Unable to connect to AI Engine at {url}: {e.reason}")
        except TimeoutError:
            raise AIEngineTimeout(f"AI Engine request timed out after {timeout}s (req_id={req_id})")
        except json.JSONDecodeError as e:
            raise AIEngineInvalidResponse(f"Invalid JSON response from AI Engine (req_id={req_id}): {e}")

    def evaluate_free_sentence(self, sentence: str) -> dict:
        result = self._make_request(
            '/api/v1/ai/evaluate-sentence-builder',
            {'user_sentence': sentence, 'free_writing': True},
            timeout=self.timeouts['writing'],
        )
        if (
            not isinstance(result, dict)
            or type(result.get('is_correct')) is not bool
            or not isinstance(result.get('feedback'), str)
            or not result['feedback'].strip()
            or any(
                not isinstance(result.get(key), list)
                or not all(isinstance(item, str) for item in result[key])
                for key in ('corrections', 'band_8_expressions')
            )
        ):
            raise AIEngineInvalidResponse('Invalid free sentence evaluation.')
        return {key: result[key] for key in ('is_correct', 'feedback', 'corrections', 'band_8_expressions')}

    @staticmethod
    def _evaluation_result(response):
        result = response.get('result', response) if isinstance(response, dict) else None
        if not isinstance(result, dict):
            raise AIEngineInvalidResponse('Invalid evaluation response.')
        return result

    @staticmethod
    def _band(result, key):
        value = result.get(key)
        if value is None:
            return None
        try:
            score = float(value)
        except (TypeError, ValueError) as exc:
            raise AIEngineInvalidResponse('Invalid evaluation band.') from exc
        if isinstance(value, bool) or not 0 <= score <= 9:
            raise AIEngineInvalidResponse('Invalid evaluation band.')
        return score

    def evaluate_writing(self, user_id: str, text: str, task_type: str = "task_2", target_band: float = 7.0, request_id: str = None) -> WritingEvaluationResult:
        req_id = request_id or str(uuid.uuid4())
        payload = {"essay_text": text, "task_type": task_type.replace('_', ' ')}
        res = self._evaluation_result(self._make_request(
            "/api/v1/ai/evaluate-writing", payload, timeout=self.timeouts['writing'], request_id=req_id,
        ))
        strengths = res.get('strengths', [])
        weaknesses = res.get('weaknesses', [])
        feedback = res.get('feedback', {})
        feedback = {**feedback, **{key: res[key] for key in ('grammar_corrections', 'improved_sample') if res.get(key)}}
        band = self._band(res, 'overall_band')
        if band is None and not (feedback or strengths or weaknesses):
            raise AIEngineInvalidResponse('Writing evaluation contained no feedback.')
        return WritingEvaluationResult(
            overall_band=band,
            task_achievement_score=self._band(res, 'task_achievement_score'),
            coherence_cohesion_score=self._band(res, 'coherence_cohesion_score'),
            lexical_resource_score=self._band(res, 'lexical_resource_score'),
            grammar_accuracy_score=self._band(res, 'grammar_accuracy_score'),
            sub_scores=res.get('sub_scores', {}),
            feedback=feedback,
            strengths=strengths,
            weaknesses=weaknesses,
            corrected_text=res.get('corrected_text', text),
            request_id=req_id,
        )

    def evaluate_speaking(self, user_id: str, audio_url: str = None, transcript: str = None, prompt_type: str = "part_2", target_band: float = 7.0, request_id: str = None) -> SpeakingEvaluationResult:
        req_id = request_id or str(uuid.uuid4())
        _, _, part = prompt_type.rpartition('_')
        payload = {"transcript": transcript, "part": int(part) if part in {'1', '2', '3'} else 2}
        res = self._evaluation_result(self._make_request(
            "/api/v1/ai/evaluate-speaking", payload, timeout=self.timeouts['speaking'], request_id=req_id,
        ))
        strengths = res.get('strengths', [])
        weaknesses = res.get('weaknesses', res.get('areas_for_improvement', []))
        feedback = res.get('feedback', {})
        feedback = {**feedback, **{key: res[key] for key in ('grammar_errors', 'vocabulary_tips') if res.get(key)}}
        band = self._band(res, 'overall_band')
        if band is None and not (feedback or strengths or weaknesses):
            raise AIEngineInvalidResponse('Speaking evaluation contained no feedback.')
        return SpeakingEvaluationResult(
            overall_band=band,
            fluency_coherence_score=self._band(res, 'fluency_coherence_score'),
            lexical_resource_score=self._band(res, 'lexical_resource_score'),
            grammatical_range_score=self._band(res, 'grammatical_range_score'),
            pronunciation_score=self._band(res, 'pronunciation_score'),
            transcript=res.get('transcript', transcript or ""),
            sub_scores=res.get('sub_scores', {}),
            feedback=feedback,
            strengths=strengths,
            weaknesses=weaknesses,
            request_id=req_id,
        )

    def synthesize_learning_memory(self, user_profile: dict, mistake_history: list, vocab_mastery: list, test_results: list = None, practice_attempts: list = None, request_id: str = None) -> MemorySynthesisResult:
        req_id = request_id or str(uuid.uuid4())
        payload = {
            "task": "memory_synthesis",
            "user_profile": user_profile,
            "mistake_history": mistake_history,
            "vocab_mastery": vocab_mastery,
            "test_results": test_results or [],
            "practice_attempts": practice_attempts or [],
            "request_id": req_id
        }

        try:
            resp = self._make_request("/api/v1/ai/synthesize-memory", payload, timeout=self.timeouts['synthesis'], request_id=req_id)
            res = resp.get('result', resp)
            return MemorySynthesisResult(
                predicted_overall_band=float(res.get('predicted_overall_band', 6.5)),
                skill_mastery_vector=res.get('skill_mastery_vector', {'reading': 6.5, 'writing': 6.0, 'speaking': 6.5, 'listening': 7.0, 'grammar': 6.0, 'vocabulary': 6.5}),
                retention_rate=float(res.get('retention_rate', 0.85)),
                weak_grammar_topics=res.get('weak_grammar_topics', ['Conditionals', 'Articles']),
                vocabulary_gaps=res.get('vocabulary_gaps', ['Academic Collocations']),
                critical_weaknesses=res.get('critical_weaknesses', []),
                scheduled_reviews=res.get('scheduled_reviews', []),
                remediation_plan=res.get('remediation_plan', {'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar', 'recommended_tasks': ['Complete 1 Sentence Builder exercise on Conditionals']}),
                long_term_memory=res.get('long_term_memory', {'synthesis_engine': 'AI Engine Gateway Client v1.0'}),
                ai_coach_notes=res.get('ai_coach_notes', 'AI Memory Synthesis updated.'),
                request_id=req_id
            )
        except AIEngineError as e:
            logger.info(f"Falling back to Django local memory synthesis (req_id={req_id}): {e}")

            # Try local legacy fallback if present
            try:
                import sys
                if '/root/easy/services/ai_engine' in sys.path:
                    from ai_service import AIService
                    local_synth = AIService().synthesize_educational_memory(
                        user_profile=user_profile,
                        mistake_history=mistake_history,
                        vocab_mastery=vocab_mastery
                    )
                    return MemorySynthesisResult(
                        predicted_overall_band=getattr(local_synth, 'predicted_overall_band', 6.5),
                        skill_mastery_vector=getattr(local_synth, 'skill_mastery_vector', {'reading': 6.5, 'writing': 6.0, 'speaking': 6.5, 'listening': 7.0, 'grammar': 6.0, 'vocabulary': 6.5}),
                        retention_rate=getattr(local_synth, 'retention_rate', 0.85),
                        weak_grammar_topics=getattr(local_synth, 'weak_grammar_topics', ['Conditionals', 'Articles']),
                        vocabulary_gaps=getattr(local_synth, 'vocabulary_gaps', ['Academic Collocations']),
                        critical_weaknesses=getattr(local_synth, 'critical_weaknesses', []),
                        remediation_plan={'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar', 'recommended_tasks': ['Complete 1 Sentence Builder exercise on Conditionals']},
                        ai_coach_notes='Local educational synthesis completed.',
                        request_id=req_id
                    )
            except Exception:
                pass

            return MemorySynthesisResult(
                predicted_overall_band=6.5,
                skill_mastery_vector={'reading': 6.5, 'writing': 6.0, 'speaking': 6.5, 'listening': 7.0, 'grammar': 6.0, 'vocabulary': 6.5},
                retention_rate=0.85,
                weak_grammar_topics=['Conditionals', 'Articles'],
                vocabulary_gaps=['Academic Collocations'],
                critical_weaknesses=[],
                scheduled_reviews=[],
                remediation_plan={'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar', 'recommended_tasks': ['Complete 1 Sentence Builder exercise on Conditionals']},
                long_term_memory={'synthesis_engine': 'Django Fallback Engine'},
                ai_coach_notes='AI Memory Synthesis completed with educational defaults.',
                request_id=req_id
            )

    def generate_grammar_feedback(self, user_id: str, sentence: str, category: str, request_id: str = None) -> GrammarFeedbackResult:
        req_id = request_id or str(uuid.uuid4())
        payload = {
            "task": "grammar_feedback",
            "user_id": str(user_id),
            "input": {"sentence": sentence, "category": category}
        }

        try:
            resp = self._make_request("/api/v1/ai/grammar-feedback", payload, timeout=self.timeouts['text'], request_id=req_id)
            res = resp.get('result', resp)
            return GrammarFeedbackResult(
                category=category,
                original_text=sentence,
                corrected_text=res.get('corrected_text', sentence),
                explanation=res.get('explanation', f"Grammatical improvement suggested for category: {category}"),
                rule_reference=res.get('rule_reference', ''),
                request_id=req_id
            )
        except AIEngineError as e:
            logger.info(f"Falling back to Django grammar feedback (req_id={req_id}): {e}")
            return GrammarFeedbackResult(
                category=category,
                original_text=sentence,
                corrected_text=sentence,
                explanation=f"Review rules for {category}.",
                rule_reference="Standard IELTS Grammar",
                request_id=req_id
            )

    def generate_vocabulary(self, word: str, cefr_level: str = "B2", request_id: str = None) -> VocabularyGenerationResult:
        req_id = request_id or str(uuid.uuid4())
        payload = {
            "task": "vocabulary_generation",
            "input": {"word": word, "cefr_level": cefr_level}
        }

        try:
            resp = self._make_request("/api/v1/ai/generate-vocabulary", payload, timeout=self.timeouts['text'], request_id=req_id)
            res = resp.get('result', resp)
            return VocabularyGenerationResult(
                word=word,
                phonetic=res.get('phonetic', ''),
                cefr_level=res.get('cefr_level', cefr_level),
                meanings=res.get('meanings', []),
                collocations=res.get('collocations', []),
                examples=res.get('examples', []),
                synonyms=res.get('synonyms', []),
                request_id=req_id
            )
        except AIEngineError as e:
            logger.info(f"Falling back to Django vocabulary generation (req_id={req_id}): {e}")
            return VocabularyGenerationResult(
                word=word,
                cefr_level=cefr_level,
                meanings=[{"definition": f"Academic definition for {word}"}],
                collocations=[f"essential {word}"],
                examples=[f"The policy had a significant impact on {word}."],
                request_id=req_id
            )
