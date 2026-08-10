from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory
from .serializers import (
    GrammarTopicSerializer, GrammarMistakeHistorySerializer,
    GrammarExerciseSubmissionSerializer, GrammarMistakeLogSerializer
)


class GrammarTopicViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Fetches grammar topics and calculates weak topic recommendations.
    """
    permission_classes = [permissions.IsAuthenticated]
    queryset = GrammarTopicModel.objects.all().order_by('order_index')
    serializer_class = GrammarTopicSerializer

    @action(detail=False, methods=['get'])
    def recommendations(self, request):
        """
        Retrieves weak topic recommendations based on low mastery & mistake occurrences.
        """
        user_progress = UserGrammarTopicProgress.objects.filter(user=request.user)
        weak_topics = user_progress.filter(mastery_percentage__lt=70.0).select_related('topic')
        
        results = []
        for p in weak_topics:
            data = GrammarTopicSerializer(p.topic).data
            data['mastery_percentage'] = p.mastery_percentage
            data['status'] = p.status
            results.append(data)

        primary_focus = results[0]['title'] if results else 'Conditionals (2nd, 3rd & Mixed)'
        mistake_count = GrammarMistakeHistory.objects.filter(user=request.user, is_resolved=False).count()

        return Response({
            'status': 'success',
            'weak_topics': results,
            'primary_focus_topic': primary_focus,
            'recommendation_reason': 'Identified low accuracy rating (<70%) and elevated mistake occurrence count.',
            'total_mistakes_tracked': mistake_count,
        })


class GrammarExerciseViewSet(viewsets.ViewSet):
    """
    Logs exercise attempts, calculates score percentage, updates topic mastery, and logs mistake occurrences over time.
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['post'], url_path='submit')
    def submit_exercise(self, request):
        serializer = GrammarExerciseSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        topic_id = serializer.validated_data['topic_id']
        answers = serializer.validated_data['answers']

        topic = GrammarTopicModel.objects.filter(id=topic_id).first()
        if not topic:
            return Response({'error': 'GrammarTopic not found.'}, status=status.HTTP_404_NOT_FOUND)

        exercises = topic.exercises_data
        correct_count = 0
        total_questions = len(exercises) if exercises else 1

        mistakes_logged = 0
        for ex in exercises:
            ex_id = ex.get('id')
            correct_ans = str(ex.get('correct_answer', '')).strip().lower()
            user_ans = str(answers.get(ex_id, '')).strip().lower()

            if user_ans and user_ans == correct_ans:
                correct_count += 1
            else:
                mistake_cat = topic.title.split('(')[0].strip()
                orig_sentence = str(ex.get('sentence_with_blank', f"Answer: {user_ans}")).replace('_____', f'"{user_ans}"')
                corr_sentence = str(ex.get('sentence_with_blank', f"Correct: {correct_ans}")).replace('_____', f'"{ex.get("correct_answer")}"')

                mistake, created = GrammarMistakeHistory.objects.get_or_create(
                    user=request.user,
                    category=mistake_cat,
                    original_text=orig_sentence,
                    defaults={
                        'corrected_text': corr_sentence,
                        'explanation': ex.get('explanation', ''),
                        'occurrence_count': 1,
                        'is_resolved': False,
                    }
                )
                if not created:
                    mistake.occurrence_count += 1
                    mistake.last_seen_at = timezone.now()
                    mistake.save()
                mistakes_logged += 1

        score_pct = (correct_count / total_questions) * 100.0

        progress, _ = UserGrammarTopicProgress.objects.get_or_create(
            user=request.user,
            topic=topic,
            defaults={'mastery_percentage': 0.0, 'status': 'current'}
        )

        new_mastery = (progress.mastery_percentage * 0.4) + (score_pct * 0.6)
        progress.mastery_percentage = min(100.0, round(new_mastery, 1))
        if progress.mastery_percentage >= 90.0:
            progress.status = 'completed'
        elif progress.mastery_percentage > 0.0:
            progress.status = 'current'
        progress.save()

        return Response({
            'status': 'success',
            'topic_id': topic_id,
            'score_percentage': round(score_pct, 1),
            'correct_count': correct_count,
            'total_questions': total_questions,
            'new_mastery_percentage': progress.mastery_percentage,
            'new_topic_status': progress.status,
            'mistakes_logged': mistakes_logged,
            'message': 'Exercise submission logged, topic mastery recalculated, and mistake records updated successfully.'
        })


class GrammarMistakeViewSet(viewsets.ModelViewSet):
    """
    Manages long-term mistake tracking, occurrence count accumulation, and resolving mistakes.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = GrammarMistakeHistorySerializer

    def get_queryset(self):
        return GrammarMistakeHistory.objects.filter(user=self.request.user).order_by('-occurrence_count')

    @action(detail=False, methods=['post'], url_path='log')
    def log_mistake(self, request):
        serializer = GrammarMistakeLogSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        mistake, created = GrammarMistakeHistory.objects.get_or_create(
            user=request.user,
            category=data['topic_category'],
            original_text=data['original_sentence'],
            defaults={
                'corrected_text': data['corrected_sentence'],
                'explanation': data['explanation'],
                'occurrence_count': 1,
                'is_resolved': False,
            }
        )
        if not created:
            mistake.occurrence_count += 1
            mistake.last_seen_at = timezone.now()
            mistake.save()

        return Response({
            'status': 'success',
            'mistake': GrammarMistakeHistorySerializer(mistake).data,
            'message': 'Grammar mistake logged and occurrence count incremented successfully.'
        })
