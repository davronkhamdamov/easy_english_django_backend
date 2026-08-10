from django_app.shared.utils import (
    academic_reading_raw_to_band,
    general_reading_raw_to_band,
    listening_raw_to_band,
    calculate_overall_band
)


class AssessmentService:
    """
    Centralized scoring dispatcher for all assessment types.
    """
    @classmethod
    def evaluate(cls, user, module_type, content_id, user_answers, metadata=None):
        """
        Routes to the correct scoring logic based on module_type.
        """
        metadata = metadata or {}
        score = 0.0
        max_score = 100.0
        accuracy_rate = 0.0
        band_score = 0.0
        feedback = {}
        sub_scores = {}
        weakness_tags = []

        if module_type == 'grammar':
            pass
        elif module_type == 'reading':
            pass
        elif module_type in ('listening', 'podcast'):
            pass
        elif module_type == 'flashcard':
            pass
        elif module_type == 'mock_exam':
            pass
        elif module_type == 'writing':
            try:
                from ai_service import AIService
                # AIService evaluation if available
            except ImportError:
                pass
        elif module_type == 'speaking':
            try:
                from ai_service import AIService
            except ImportError:
                pass
        elif module_type == 'sentence_builder':
            pass
        elif module_type == 'diagnostic':
            pass
        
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
        
        # Log practice attempt safely via PracticeAttemptService
        try:
            from django_app.features.practice.services import PracticeAttemptService
            PracticeAttemptService.log_attempt(user=user, module_type=module_type, data=result)
        except Exception:
            pass
                
        return result

    @classmethod
    def get_rubric(cls, module_type, content_id=None):
        """
        Returns a dict describing the scoring criteria for a given module type.
        """
        return {
            "module_type": module_type,
            "content_id": content_id,
            "criteria": "Standard IELTS Rubric"
        }
