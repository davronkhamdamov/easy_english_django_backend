from django_app.shared.utils import (
    academic_reading_raw_to_band,
    general_reading_raw_to_band,
    listening_raw_to_band
)
from django_app.shared.ai import AIEngineClient
from django_app.shared.graph import graph_backend_enabled


class AssessmentService:
    """
    Centralized scoring dispatcher for all assessment types, leveraging
    the AIEngineClient boundary for writing & speaking evaluation.
    """
    @classmethod
    def evaluate(cls, user, module_type, content_id, user_answers, metadata=None,
                 time_spent_seconds=0, client_event_id=None):
        metadata = metadata or {}
        score = 0.0
        max_score = 100.0
        accuracy_rate = 0.0
        band_score = 0.0
        feedback = {}
        sub_scores = {}
        weakness_tags = []

        ai_client = AIEngineClient()

        if module_type == 'writing':
            text = str(user_answers.get('text', ''))
            task_type = metadata.get('task_type', 'task_2')
            eval_res = ai_client.evaluate_writing(
                user_id=getattr(user, 'id', 'anonymous'),
                text=text,
                task_type=task_type,
                target_band=metadata.get('target_band', 7.0)
            )
            band_score = eval_res.overall_band
            sub_scores = eval_res.sub_scores
            feedback = {**eval_res.feedback, 'strengths': eval_res.strengths}
            weakness_tags = eval_res.weaknesses
            score = band_score * 10.0 if band_score is not None else None
            accuracy_rate = (band_score / 9.0) * 100.0 if band_score is not None else None

        elif module_type == 'speaking':
            audio_url = metadata.get('audio_url', '')
            transcript = user_answers.get('transcript', '')
            prompt_type = metadata.get('prompt_type', 'part_2')
            eval_res = ai_client.evaluate_speaking(
                user_id=getattr(user, 'id', 'anonymous'),
                audio_url=audio_url,
                transcript=transcript,
                prompt_type=prompt_type,
                target_band=metadata.get('target_band', 7.0)
            )
            band_score = eval_res.overall_band
            sub_scores = eval_res.sub_scores
            feedback = {**eval_res.feedback, 'strengths': eval_res.strengths}
            weakness_tags = eval_res.weaknesses
            score = band_score * 10.0 if band_score is not None else None
            accuracy_rate = (band_score / 9.0) * 100.0 if band_score is not None else None

        elif module_type == 'grammar':
            total = len(user_answers)
            correct = sum(1 for k, v in user_answers.items() if v.get('is_correct')) if isinstance(user_answers, dict) else 0
            accuracy_rate = (correct / total * 100.0) if total > 0 else 75.0
            band_score = round((4.0 + (accuracy_rate / 100.0 * 5.0)) * 2) / 2.0
            score = accuracy_rate

        elif module_type == 'reading':
            total = len(user_answers)
            correct = sum(1 for k, v in user_answers.items() if v.get('is_correct')) if isinstance(user_answers, dict) else 0
            band_score = academic_reading_raw_to_band(correct)
            score = (correct / 40.0) * 100.0 if total > 0 else 70.0
            accuracy_rate = score

        elif module_type in ('listening', 'podcast'):
            total = len(user_answers)
            correct = sum(1 for k, v in user_answers.items() if v.get('is_correct')) if isinstance(user_answers, dict) else 0
            band_score = listening_raw_to_band(correct)
            score = (correct / 40.0) * 100.0 if total > 0 else 70.0
            accuracy_rate = score

        result = {
            'module_type': module_type,
            'content_id': content_id,
            'score': score,
            'max_score': max_score,
            'accuracy_rate': accuracy_rate,
            'band_score': band_score,
            'sub_scores': sub_scores,
            'feedback': feedback,
            'weakness_tags': weakness_tags,
            'metadata': metadata
        }

        if score is None:
            return result

        log_values = dict(
            user=user,
            module_type=module_type,
            score=score,
            max_score=max_score,
            time_spent_seconds=time_spent_seconds,
            band_score=band_score,
            correct_answers=int(metadata.get('correct_answers', 0)),
            total_questions=(len(user_answers) if hasattr(user_answers, '__len__') else 0),
            weakness_tags=weakness_tags,
            metadata={'content_id': content_id, **metadata},
            client_event_id=client_event_id,
        )
        if graph_backend_enabled():
            # PracticeAttemptService is still ORM-only; write the same ledger
            # row, profile update, analytics hook, and event through the graph.
            from .store import log_practice_attempt

            log_practice_attempt(**log_values)
        else:
            # Log practice attempt safely via PracticeAttemptService
            from django_app.features.practice.services import PracticeAttemptService

            PracticeAttemptService.log_attempt(**log_values)

        return result

    @classmethod
    def get_rubric(cls, module_type, content_id=None):
        return {
            "module_type": module_type,
            "content_id": content_id,
            "criteria": "Standard IELTS Rubric"
        }
