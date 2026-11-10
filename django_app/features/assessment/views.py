from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .models import (
    TestResult, PlacementDiagnosticResult, MockExamPaperModel,
    MockExamSectionModel, MockExamQuestionModel, MockExamResultModel
)
from .serializers import (
    TestResultSerializer, PlacementDiagnosticSubmissionSerializer,
    PlacementDiagnosticResultSerializer, MockExamPaperSerializer,
    MockExamSubmissionSerializer, MockExamResultSerializer,
    AssessmentSubmissionSerializer, AssessmentResultSerializer
)
from .services import AssessmentService
from django_app.features.identity.models import StudentProfile
from django_app.shared.utils import (
    academic_reading_raw_to_band,
    general_reading_raw_to_band,
    listening_raw_to_band,
    calculate_overall_band
)


class TestResultViewSet(viewsets.ModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = TestResultSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return TestResult.objects.none()
        return TestResult.objects.filter(user=self.request.user).order_by('-created_at')

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)


class PlacementDiagnosticViewSet(viewsets.ModelViewSet):
    """
    Handles submitting placement diagnostic answers and calculating band scores & personalized study plan.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PlacementDiagnosticResultSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return PlacementDiagnosticResult.objects.none()
        return PlacementDiagnosticResult.objects.filter(user=self.request.user).order_by('-created_at')

    @action(detail=False, methods=['post'])
    def submit_diagnostic(self, request):
        serializer = PlacementDiagnosticSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        user_answers = data.get('user_answers', {})
        target_band = data.get('target_band', 7.5)

        answer_key = {
            'q1_grammar': (1, 'grammar'),
            'q2_grammar': (2, 'grammar'),
            'q3_vocab': (1, 'vocabulary'),
            'q4_vocab': (1, 'vocabulary'),
            'q5_reading': (2, 'reading'),
            'q6_reading': (1, 'reading'),
            'q7_listening': (2, 'listening'),
            'q8_listening': (1, 'listening'),
        }

        correct_counts = {'grammar': 0, 'vocabulary': 0, 'reading': 0, 'listening': 0}
        total_counts = {'grammar': 0, 'vocabulary': 0, 'reading': 0, 'listening': 0}

        for q_id, (correct_idx, skill) in answer_key.items():
            total_counts[skill] += 1
            if user_answers.get(q_id) == correct_idx:
                correct_counts[skill] += 1

        def calc_skill_band(skill_name):
            tot = total_counts[skill_name]
            if tot == 0:
                return 5.5
            ratio = correct_counts[skill_name] / tot
            raw = 4.0 + (ratio * 5.0)
            return round(raw * 2) / 2.0

        grammar_band = calc_skill_band('grammar')
        vocab_band = calc_skill_band('vocabulary')
        reading_band = calc_skill_band('reading')
        listening_band = calc_skill_band('listening')

        raw_overall = (grammar_band + vocab_band + reading_band + listening_band) / 4.0
        overall_band = round(raw_overall * 2) / 2.0

        if overall_band >= 8.0:
            cefr = 'C2 Expert'
            level_str = 'Advanced'
        elif overall_band >= 7.0:
            cefr = 'C1 Advanced'
            level_str = 'Advanced'
        elif overall_band >= 6.0:
            cefr = 'B2 Upper Intermediate'
            level_str = 'Intermediate'
        elif overall_band >= 5.0:
            cefr = 'B1 Intermediate'
            level_str = 'Intermediate'
        else:
            cefr = 'A2 Elementary'
            level_str = 'Beginner'

        strengths = []
        weaknesses = []

        if grammar_band >= 7.0:
            strengths.append('Strong grammatical accuracy and sentence structure.')
        else:
            weaknesses.append('Complex sentence structure and clause inversion.')

        if vocab_band >= 7.0:
            strengths.append('Broad academic vocabulary and precise collocations.')
        else:
            weaknesses.append('CEFR B2/C1 academic vocabulary and topic collocations.')

        if reading_band >= 7.0:
            strengths.append('Excellent passage scanning and main idea extraction.')
        else:
            weaknesses.append('True/False/Not Given statement differentiation.')

        if listening_band >= 7.0:
            strengths.append('High comprehension of connected speech and accents.')
        else:
            weaknesses.append('Distractor recognition in Section 3/4 dialogues.')

        daily_mins = 60 if overall_band < 6.0 else (45 if overall_band < 7.0 else 30)
        gap = max(0.0, target_band - overall_band)
        est_weeks = max(2, int(round(gap * 6.0)))

        weekly_schedule = [
            {'day': 'Monday', 'focus_skill': 'Grammar & Writing', 'duration_minutes': int(daily_mins * 0.6), 'action': 'Write 1 Task 2 Essay & run AI Grammar evaluation.'},
            {'day': 'Tuesday', 'focus_skill': 'Vocabulary', 'duration_minutes': int(daily_mins * 0.5), 'action': 'Review 20 spaced repetition flashcards & complete quiz.'},
            {'day': 'Wednesday', 'focus_skill': 'Reading', 'duration_minutes': int(daily_mins * 0.6), 'action': 'Solve 1 Full Reading Passage (14 Questions) under 18 mins.'},
            {'day': 'Thursday', 'focus_skill': 'Listening', 'duration_minutes': int(daily_mins * 0.5), 'action': 'Complete Section 3 & Section 4 listening exercises.'},
            {'day': 'Friday', 'focus_skill': 'Speaking', 'duration_minutes': int(daily_mins * 0.5), 'action': 'Record 2-min response & analyze pause frequency.'},
            {'day': 'Saturday', 'focus_skill': 'Mock Section', 'duration_minutes': int(daily_mins * 1.2), 'action': 'Complete full Reading + Writing section back-to-back.'},
            {'day': 'Sunday', 'focus_skill': 'Review', 'duration_minutes': int(daily_mins * 0.5), 'action': 'Review all flagged mistakes from the week.'},
        ]

        key_milestones = [
            f'Week 2: Master weak skill areas ({", ".join(weaknesses[:1]) if weaknesses else "Grammar"})',
            f'Week 4: Expand academic vocabulary by 150+ C1 words',
            f'Week {est_weeks}: Achieve consistent Band {target_band} in mock exams',
        ]

        profile, _ = StudentProfile.objects.get_or_create(user=request.user)
        profile.current_level = level_str
        profile.daily_goal_minutes = daily_mins
        profile.target_overall_band = target_band
        profile.save()

        result = PlacementDiagnosticResult.objects.create(
            user=request.user,
            overall_band=overall_band,
            grammar_band=grammar_band,
            vocabulary_band=vocab_band,
            reading_band=reading_band,
            listening_band=listening_band,
            cefr_equivalent=cefr,
            target_band=target_band,
            recommended_daily_minutes=daily_mins,
            estimated_weeks_to_target=est_weeks,
            user_answers=user_answers,
            skill_breakdown={
                'Grammar': grammar_band,
                'Vocabulary': vocab_band,
                'Reading': reading_band,
                'Listening': listening_band,
            },
            strengths=strengths,
            weaknesses=weaknesses,
            weekly_schedule=weekly_schedule,
            key_milestones=key_milestones,
        )

        return Response(PlacementDiagnosticResultSerializer(result).data, status=status.HTTP_201_CREATED)


class MockExamViewSet(viewsets.ModelViewSet):
    """
    Manages fetching mock exam papers, section details, and processing test submissions.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MockExamPaperSerializer
    queryset = MockExamPaperModel.objects.all()

    @action(detail=False, methods=['get'], url_path='papers')
    def list_papers(self, request):
        exam_type = request.query_params.get('exam_type', 'academic').lower()
        papers = MockExamPaperModel.objects.filter(exam_type=exam_type)
        if not papers.exists():
            return Response([{
                'id': 'paper_academic_01',
                'title': 'Cambridge Official Practice Test 1 (Academic)',
                'exam_type': exam_type,
                'description': 'Full Academic IELTS Mock Test with updated 2026 format.',
                'difficulty': 'Medium-Hard',
                'sections': [
                    {
                        'id': 'sec_reading_01',
                        'skill': 'reading',
                        'title': 'Academic Reading Test 1',
                        'time_limit_minutes': 60,
                    },
                    {
                        'id': 'sec_listening_01',
                        'skill': 'listening',
                        'title': 'Academic Listening Test 1',
                        'time_limit_minutes': 30,
                    }
                ]
            }])
        return Response(MockExamPaperSerializer(papers, many=True).data)

    @action(detail=False, methods=['post'], url_path='submit')
    def submit_mock(self, request):
        serializer = MockExamSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        exam_paper_id = data['exam_paper_id']
        exam_type = data.get('exam_type', 'academic').lower()
        user_answers = data['user_answers']
        time_taken = data.get('time_taken_seconds', 0)

        raw_reading = 0
        raw_listening = 0
        total_reading = 0
        total_listening = 0

        for q_id, u_ans in user_answers.items():
            u_ans_clean = str(u_ans).strip().lower()
            if 'l' in q_id:
                total_listening += 1
                if u_ans_clean in ['b) £150', '200', 'true', 'c) £25', '6:00', 'b) 50-meter', 'false', 'fiber', 'b) oakridge hall']:
                    raw_listening += 1
            else:
                total_reading += 1
                if u_ans_clean in ['c) over 70%', 'false', 'phase-change', 'b) photovoltaic solar tiles and transparent solar glass', 'parallel', 'b) dorsolateral prefrontal cortex (dlpfc) and anterior cingulate cortex (acc)']:
                    raw_reading += 1

        reading_band = academic_reading_raw_to_band(raw_reading) if exam_type == 'academic' else general_reading_raw_to_band(raw_reading)
        listening_band = listening_raw_to_band(raw_listening)
        overall_band = calculate_overall_band([reading_band, listening_band, 6.5, 6.5])

        result = MockExamResultModel.objects.create(
            user=request.user,
            exam_paper_id=exam_paper_id,
            exam_title="IELTS Mock Practice Test",
            exam_type=exam_type,
            overall_band=overall_band,
            reading_band=reading_band,
            listening_band=listening_band,
            writing_band=6.5,
            speaking_band=6.5,
            reading_raw_score=raw_reading,
            listening_raw_score=raw_listening,
            total_reading_questions=total_reading if total_reading > 0 else 40,
            total_listening_questions=total_listening if total_listening > 0 else 40,
            time_taken_seconds=time_taken,
            user_answers=user_answers,
            detailed_feedback={'summary': f'Achieved Band {overall_band}. Keep practicing True/False/Not Given questions.'}
        )

        try:
            from django_app.features.daily_quest.services import DailyQuestService
            DailyQuestService.complete_daily_quest(request.user)
        except Exception:
            pass

        return Response(MockExamResultSerializer(result).data, status=status.HTTP_201_CREATED)


class MockExamResultViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Retrieves user's historical mock exam results.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MockExamResultSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return MockExamResultModel.objects.none()
        return MockExamResultModel.objects.filter(user=self.request.user).order_by('-created_at')


class AssessmentEngineViewSet(viewsets.ViewSet):
    """
    Centralized assessment scoring ViewSet.
    """
    basename = 'assessment'

    @action(detail=False, methods=['post'])
    def evaluate(self, request):
        """
        POST /api/v1/assessment/evaluate/ -> submit answers and get scored result
        """
        serializer = AssessmentSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        user = request.user
        result = AssessmentService.evaluate(
            user=user,
            module_type=serializer.validated_data['module_type'],
            content_id=serializer.validated_data['content_id'],
            user_answers=serializer.validated_data['user_answers'],
            metadata=serializer.validated_data.get('metadata')
        )
        
        result_serializer = AssessmentResultSerializer(data=result)
        result_serializer.is_valid(raise_exception=True)
        return Response(result_serializer.data)

    @action(detail=False, methods=['get'], url_path='rubric/(?P<module_type>[^/.]+)')
    def rubric(self, request, module_type=None):
        """
        GET /api/v1/assessment/rubric/<module_type>/ -> get scoring criteria
        """
        content_id = request.query_params.get('content_id')
        rubric_data = AssessmentService.get_rubric(module_type, content_id)
        return Response(rubric_data)
