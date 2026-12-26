from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from django_app.shared.graph_views import GraphModelViewSet
from .models import UserLearningMemory
from .serializers import UserLearningMemorySerializer
from django_app.shared.ai import AIEngineClient
from .store import apply_synthesis, get_or_create_memory, synthesis_inputs


class UserLearningMemoryViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = UserLearningMemorySerializer
    queryset = UserLearningMemory.objects.all()
    graph_select_related = ('user',)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return UserLearningMemory.objects.none()
        if self.graph_enabled():
            return self.get_graph_repository().filter(
                user=self.request.user,
                order_by=self.get_graph_ordering(),
                select_related=self.graph_select_related,
            )
        return UserLearningMemory.objects.filter(user=self.request.user)


    @action(detail=False, methods=['get'])
    def current(self, request):
        memory, _ = get_or_create_memory(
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
        profile, mistakes, vocab, test_results, practice_attempts = synthesis_inputs(user)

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

        memory, _ = get_or_create_memory(user=user)
        memory = apply_synthesis(memory, synthesis_data, timezone.now())

        return Response(UserLearningMemorySerializer(memory).data, status=status.HTTP_200_OK)
