from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import UserLearningMemory
from .serializers import UserLearningMemorySerializer
from django_app.features.identity.models import StudentProfile
from django_app.features.grammar.models import GrammarMistakeHistory
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.assessment.models import TestResult
from django_app.features.practice.models import PracticeAttempt
from django_app.shared.ai import AIEngineClient


class UserLearningMemoryViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserLearningMemorySerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return UserLearningMemory.objects.none()
        return UserLearningMemory.objects.filter(user=self.request.user)


    @action(detail=False, methods=['get'])
    def current(self, request):
        memory, _ = UserLearningMemory.objects.get_or_create(
            user=request.user,
            defaults={
                'predicted_overall_band': 6.5,
                'weak_grammar_topics': ['Conditionals', 'Articles', 'Subject-Verb Agreement'],
                'vocabulary_gaps': ['Academic Collocations', 'Formal Connectors'],
                'remediation_plan': {
                    'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar',
                    'recommended_tasks': [
                        'Complete 1 Sentence Builder exercise focusing on Conditionals',
                        'Review 5 C1 Academic Flashcards'
                    ]
                },
                'ai_coach_notes': 'You are making steady progress! Focus on varied sentence structures in Writing Task 2.'
            }
        )
        return Response(self.get_serializer(memory).data)

    @action(detail=False, methods=['post'])
    def synthesize(self, request):
        """
        Synthesizes user long-term memory via AI Engine Client boundary and updates UserLearningMemory record.
        """
        user = request.user
        profile, _ = StudentProfile.objects.get_or_create(user=user)

        mistakes = list(GrammarMistakeHistory.objects.filter(user=user).values('category', 'occurrence_count', 'original_text', 'corrected_text', 'is_resolved'))
        vocab = list(VocabularyMastery.objects.filter(user=user).values('word_item__word', 'mastery_level', 'times_reviewed', 'times_correct'))
        test_results = list(TestResult.objects.filter(user=user).values('skill', 'overall_band', 'sub_scores'))
        practice_attempts = list(PracticeAttempt.objects.filter(user=user).values('module_type', 'score', 'accuracy_rate'))

        user_profile_dict = {
            'target_overall_band': profile.target_overall_band,
            'current_level': profile.current_level,
            'daily_goal_minutes': profile.daily_goal_minutes
        }

        # Delegate memory synthesis to AIEngineClient
        ai_client = AIEngineClient()
        synthesis_res = ai_client.synthesize_learning_memory(
            user_profile=user_profile_dict,
            mistake_history=mistakes,
            vocab_mastery=vocab,
            test_results=test_results,
            practice_attempts=practice_attempts
        )
        synthesis_data = synthesis_res.to_dict()

        memory, _ = UserLearningMemory.objects.get_or_create(user=user)
        memory.predicted_overall_band = synthesis_data.get('predicted_overall_band', 6.5)
        memory.skill_mastery_vector = synthesis_data.get('skill_mastery_vector', {})
        memory.retention_rate = synthesis_data.get('retention_rate', 0.85)
        memory.weak_grammar_topics = synthesis_data.get('weak_grammar_topics', [])
        memory.vocabulary_gaps = synthesis_data.get('vocabulary_gaps', [])
        memory.critical_weaknesses = synthesis_data.get('critical_weaknesses', [])
        memory.scheduled_reviews = synthesis_data.get('scheduled_reviews', [])
        memory.remediation_plan = synthesis_data.get('remediation_plan', {})
        memory.long_term_memory = synthesis_data.get('long_term_memory', {})
        memory.ai_coach_notes = synthesis_data.get('ai_coach_notes', '')
        memory.last_synthesis_at = timezone.now()
        memory.save()

        return Response(UserLearningMemorySerializer(memory).data, status=status.HTTP_200_OK)
