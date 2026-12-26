import uuid
from urllib.parse import urlsplit
from django.db import transaction
from django.conf import settings
from django.http import Http404
from django.utils import timezone
from rest_framework import viewsets, permissions, status
from rest_framework.exceptions import ValidationError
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
from .store import (
    attach_paper_children,
    create_user_result,
    get_mock_paper,
    get_or_create_profile,
    get_user_result,
    list_mock_papers,
    list_user_results,
    published_practice_contents,
    reading_lessons,
    save_mock_result,
    save_profile,
    using_graph,
)
from django_app.shared.ai import AIEngineError
from django_app.shared.graph_views import GraphModelViewSet
from django_app.shared.permissions import IsGatewayAdmin
from django_app.shared.utils import (
    academic_reading_raw_to_band,
    general_reading_raw_to_band,
    listening_raw_to_band,
    calculate_overall_band
)


class TestResultViewSet(GraphModelViewSet):
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = TestResultSerializer
    queryset = TestResult.objects.all()

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return TestResult.objects.none()
        if self.graph_enabled():
            return list_user_results(TestResult, self.request.user)
        return TestResult.objects.filter(user=self.request.user).order_by('-created_at')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs[lookup_url_kwarg]
        try:
            instance = get_user_result(TestResult, self.request.user, pk)
        except TestResult.DoesNotExist:
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance

    def perform_create(self, serializer):
        if not self.graph_enabled():
            serializer.save(user=self.request.user)
            return
        serializer.instance = create_user_result(
            TestResult, self.request.user, **dict(serializer.validated_data)
        )


# Keep this versioned catalog and its grading key together. Options are zero-indexed.
PLACEMENT_V1 = (
    ('q1_grammar', 'grammar', 'If I had known, I ___ earlier.',
     ['would leave', 'would have left', 'will have left'], 1, {}),
    ('q2_grammar', 'grammar', 'Which sentence uses the passive voice?',
     ['The team finished the report.', 'The team is writing the report.',
      'The report was finished on Friday.'], 2, {}),
    ('q3_vocab', 'vocabulary', 'Which word means “able to recover after difficulty”?',
     ['rigid', 'resilient', 'reluctant'], 1, {}),
    ('q4_vocab', 'vocabulary', 'Complete the collocation: ___ a decision.',
     ['do', 'make', 'put'], 1, {}),
    ('q5_reading', 'reading', 'When is the library open later than usual?',
     ['Monday', 'Wednesday', 'Thursday'], 2,
     {'passage': 'The library closes at six on weekdays, except on Thursdays, when it stays open until eight.'}),
    ('q6_reading', 'reading', 'Why did the council change the bus route?',
     ['To reduce fares', 'To reach the new hospital', 'To shorten the weekend service'], 1,
     {'passage': 'The council extended route 14 after the new hospital opened so that patients could travel there by bus.'}),
    ('q7_listening', 'listening', 'On which day will the museum tour now take place?',
     ['Tuesday', 'Wednesday', 'Thursday'], 2, {}),
    ('q8_listening', 'listening', 'Where should visitors meet?',
     ['At the ticket office', 'At the east entrance', 'At the main café'], 1, {}),
)


class PlacementDiagnosticViewSet(GraphModelViewSet):
    """
    Handles submitting placement diagnostic answers and calculating band scores & personalized study plan.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PlacementDiagnosticResultSerializer
    queryset = PlacementDiagnosticResult.objects.all()

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return PlacementDiagnosticResult.objects.none()
        if self.graph_enabled():
            return list_user_results(PlacementDiagnosticResult, self.request.user)
        return PlacementDiagnosticResult.objects.filter(user=self.request.user).order_by('-created_at')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs[lookup_url_kwarg]
        try:
            instance = get_user_result(
                PlacementDiagnosticResult, self.request.user, pk
            )
        except PlacementDiagnosticResult.DoesNotExist:
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance

    def perform_create(self, serializer):
        if not self.graph_enabled():
            serializer.save()
            return
        serializer.instance = create_user_result(
            PlacementDiagnosticResult,
            self.request.user,
            **dict(serializer.validated_data),
        )

    @staticmethod
    def catalog():
        audio_url = settings.PLACEMENT_V1_AUDIO_URL
        try:
            parsed = urlsplit(audio_url)
            has_audio = parsed.scheme == 'https' and bool(parsed.hostname)
        except ValueError:
            has_audio = False
        return [question for question in PLACEMENT_V1 if has_audio or question[1] != 'listening']

    @action(detail=False, methods=['get'])
    def questions(self, request):
        return Response([
            {
                'id': question_id, 'section': skill, 'question_text': prompt, 'options': options, **extra,
                **({'audio_url': settings.PLACEMENT_V1_AUDIO_URL} if skill == 'listening' else {}),
            }
            for question_id, skill, prompt, options, _, extra in self.catalog()
        ])

    @action(detail=False, methods=['post'], url_path='submit')
    def submit(self, request):
        return self.submit_diagnostic(request)

    @action(detail=False, methods=['post'])
    @transaction.atomic
    def submit_diagnostic(self, request):
        serializer = PlacementDiagnosticSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        user_answers = data.get('user_answers', {})
        target_band = data.get('target_band', 7.5)

        catalog = {question[0]: question for question in self.catalog()}
        if any(qid not in catalog or index < 0 or index >= len(catalog[qid][3])
               for qid, index in user_answers.items()):
            raise ValidationError({'user_answers': 'Invalid question ID or option index.'})

        correct_counts = dict.fromkeys(('grammar', 'vocabulary', 'reading', 'listening'), 0)
        total_counts = correct_counts.copy()
        for q_id, skill, _, _, correct_idx, _ in catalog.values():
            total_counts[skill] += 1
            if user_answers.get(q_id) == correct_idx:
                correct_counts[skill] += 1

        def calc_skill_band(skill_name):
            tot = total_counts[skill_name]
            ratio = correct_counts[skill_name] / tot
            raw = 4.0 + (ratio * 5.0)
            return round(raw * 2) / 2.0

        skill_bands = {skill: calc_skill_band(skill) for skill, total in total_counts.items() if total}
        grammar_band = skill_bands['grammar']
        vocab_band = skill_bands['vocabulary']
        reading_band = skill_bands['reading']
        listening_band = skill_bands.get('listening', 0.0)

        raw_overall = sum(skill_bands.values()) / len(skill_bands)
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
        elif listening_band:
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

        profile, _ = get_or_create_profile(request.user)
        save_profile(
            profile,
            current_level=level_str,
            daily_goal_minutes=daily_mins,
            target_overall_band=target_band,
        )

        result = create_user_result(
            PlacementDiagnosticResult,
            request.user,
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
            skill_breakdown={skill.title(): band for skill, band in skill_bands.items()},
            strengths=strengths,
            weaknesses=weaknesses,
            weekly_schedule=weekly_schedule,
            key_milestones=key_milestones,
        )

        payload = PlacementDiagnosticResultSerializer(result).data
        payload['accuracy_percentage'] = sum(correct_counts.values()) * 100 / len(catalog)
        payload['section_scores'] = {
            skill.title(): {
                'score': correct_counts[skill] * 100 / total,
                'band': skill_bands[skill],
                'level': f'Band {skill_bands[skill]:g}',
            }
            for skill, total in total_counts.items() if total
        }
        payload['recommended_starting_point'] = f'{level_str} study plan · {daily_mins} minutes per day'
        return Response(payload, status=status.HTTP_201_CREATED)


class MockExamViewSet(GraphModelViewSet):
    """
    Manages fetching mock exam papers, section details, and processing test submissions.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MockExamPaperSerializer
    queryset = MockExamPaperModel.objects.all()

    def get_queryset(self):
        if not self.graph_enabled():
            return super().get_queryset()
        if getattr(self, 'swagger_fake_view', False):
            return []
        return list_mock_papers()

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        return attach_paper_children(super().get_object())

    def perform_create(self, serializer):
        super().perform_create(serializer)
        if self.graph_enabled():
            attach_paper_children(serializer.instance)

    def perform_update(self, serializer):
        super().perform_update(serializer)
        if self.graph_enabled():
            attach_paper_children(serializer.instance)

    def update(self, request, *args, **kwargs):
        if not self.graph_enabled():
            return super().update(request, *args, **kwargs)
        # UpdateModelMixin clears the prefetch cache after perform_update, which
        # would drop the graph-loaded sections/questions before serialization.
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(instance, data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        attach_paper_children(serializer.instance)
        return Response(serializer.data)

    def get_permissions(self):
        if self.action in {'create', 'update', 'partial_update', 'destroy'}:
            return [IsGatewayAdmin()]
        return super().get_permissions()

    @staticmethod
    def _learner_content(value):
        if isinstance(value, dict):
            return {
                key: MockExamViewSet._learner_content(item)
                for key, item in value.items()
                if key not in {'correct_answer', 'correctAnswer', 'correct_option_index',
                               'correct_index', 'answer', 'answer_key', 'explanation',
                               'sample_answer', 'sampleAnswer', 'transcript'}
            }
        if isinstance(value, (list, tuple)):
            return [MockExamViewSet._learner_content(item) for item in value]
        return value

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        response.data = self._learner_content(response.data)
        return response

    @staticmethod
    def _practice_papers(exam_type='academic', module=None):
        items = [item.as_payload() for item in published_practice_contents()]
        grouped = {}
        supported_modules = {'reading', 'listening', 'writing', 'speaking'}
        for item in items:
            skill = str(item.get('module') or '').lower()
            item_exam_type = str(item.get('exam_type') or item.get('examType') or 'academic').lower().replace('-', '_')
            if item_exam_type == 'generaltraining':
                item_exam_type = 'general_training'
            if skill not in supported_modules or item_exam_type != exam_type:
                continue
            if module and skill != module:
                continue
            test_name = item.get('test_name') or item.get('testName')
            test_number = item.get('test_number') or item.get('testNumber')
            # Items without test metadata remain individually available instead of
            # being silently lost from the mobile exam catalog.
            group_key = test_name or (f"test-{test_number}" if test_number else f"item-{item.get('id')}")
            paper = grouped.setdefault(group_key, {
                'id': f"practice-{group_key.lower().replace(' ', '-')}",
                'title': test_name or item.get('title') or 'IELTS Practice',
                'exam_type': item_exam_type,
                'description': item.get('test_series') or item.get('testSeries') or 'Practice content',
                'difficulty': item.get('difficulty') or 'Medium',
                'sections': [],
                'duration_minutes': 0,
                'total_questions': 0,
            })
            questions = item.get('questions') or []
            if not isinstance(questions, list):
                questions = []
            normalized_questions = []
            for index, question in enumerate(questions, start=1):
                if not isinstance(question, dict):
                    continue
                normalized_questions.append({
                    'id': str(question.get('id') or f"{item.get('id')}-q{index}"),
                    'order_index': question.get('order_index') or question.get('orderIndex') or question.get('question_number') or index,
                    'section_number': question.get('section_number') or question.get('sectionNumber') or question.get('part') or index,
                    'question_type': question.get('question_type') or question.get('questionType') or question.get('type') or item.get('question_type') or item.get('questionType') or 'multiple_choice',
                    'prompt': question.get('prompt') or question.get('question_text') or question.get('questionText') or question.get('text') or '',
                    'options': question.get('options') or question.get('answer_options') or question.get('choices') or [],
                    'correct_answer': question.get('correct_answer') or question.get('correctAnswer') or question.get('answer') or '',
                    'explanation': question.get('explanation') or '',
                })
            if not normalized_questions and (item.get('question_prompt') or item.get('questionPrompt')):
                prompt_text = item.get('question_prompt') or item.get('questionPrompt') or ''
                if skill in {'writing', 'speaking'} and item.get('title'):
                    prompt_text = f"{item['title']}\n\n{prompt_text}"
                if skill == 'speaking':
                    cue_points = item.get('cue_card_points') or item.get('cueCardPoints') or []
                    if cue_points:
                        prompt_text += '\n\n' + '\n'.join(f"• {point}" for point in cue_points)
                normalized_questions = [{
                    'id': str(item.get('id')),
                    'order_index': 1,
                    'section_number': 2 if skill == 'speaking' else 1,
                    'question_type': item.get('question_type') or item.get('questionType') or 'multiple_choice',
                    'prompt': prompt_text,
                    'options': [],
                    'correct_answer': '',
                    'explanation': '',
                }]
            section = next((s for s in paper['sections'] if s['skill'] == skill), None)
            if section is None:
                section = {
                    'id': f"{paper['id']}-{skill}",
                    'skill': skill,
                    'title': f"{skill.title()} Practice",
                    'time_limit_minutes': 0,
                    'passages': [],
                    'questions': [],
                    'audio_url': '',
                    'transcript': '',
                }
                paper['sections'].append(section)
            item_questions = normalized_questions
            if skill == 'reading':
                passage_content = next((item.get(key) for key in (
                    'passage_text', 'passageText', 'passage_content', 'passageContent',
                    'content', 'text', 'body'
                ) if isinstance(item.get(key), str) and item.get(key).strip()), '')
                section['passages'].append({
                    'id': str(item.get('id')),
                    'title': item.get('title') or 'Reading passage',
                    'content': passage_content,
                    'section_number': len(section['passages']) + 1,
                    'questions': item_questions,
                })
            else:
                section['questions'].extend(item_questions)
            section['time_limit_minutes'] += int(item.get('duration_mins') or item.get('durationMins') or 0)
            section['audio_url'] = section['audio_url'] or item.get('audio_url') or item.get('audioUrl') or ''
            section['transcript'] = section['transcript'] or item.get('transcript') or ''
            paper['duration_minutes'] += int(item.get('duration_mins') or item.get('durationMins') or 0)
            paper['total_questions'] += len(item_questions)
        return list(grouped.values())

    @staticmethod
    def _reading_lesson_papers(exam_type='academic'):
        """Expose persisted reading lessons, including their passage text, as tests."""
        papers = []
        for lesson in reading_lessons():
            questions = []
            raw_questions = lesson.questions_data if isinstance(lesson.questions_data, list) else []
            for index, question in enumerate(raw_questions, 1):
                if not isinstance(question, dict):
                    continue
                questions.append({
                    'id': str(question.get('id') or f'{lesson.pk}-q{index}'),
                    'order_index': question.get('order_index') or question.get('question_number') or index,
                    'question_type': question.get('question_type') or question.get('type') or 'multiple_choice',
                    'prompt': question.get('prompt') or question.get('question_text') or question.get('question') or '',
                    'options': question.get('options') or [],
                    'correct_answer': question.get('correct_answer') or question.get('answer') or '',
                    'explanation': question.get('explanation') or '',
                })
            papers.append({
                'id': f'reading-{lesson.pk}', 'title': lesson.title,
                'exam_type': exam_type, 'description': 'Reading practice',
                'difficulty': lesson.cefr_level or 'Medium',
                'duration_minutes': 20, 'total_questions': len(questions),
                'sections': [{
                    'id': f'reading-{lesson.pk}-section', 'skill': 'reading',
                    'title': lesson.title, 'time_limit_minutes': 20, 'questions': [],
                    'passages': [{
                        'id': str(lesson.pk), 'title': lesson.title,
                        'content': lesson.passage_text or '', 'section_number': 1,
                        'questions': questions,
                    }],
                }],
            })
        return papers

    @staticmethod
    def _paper_summary(paper):
        summary = {
            key: paper.get(key)
            for key in ('id', 'title', 'exam_type', 'description', 'difficulty',
                        'duration_minutes', 'total_questions')
        }
        summary['sections'] = []
        for section in paper.get('sections', []):
            question_count = len(section.get('questions') or [])
            if question_count == 0:
                question_count = sum(
                    len(passage.get('questions') or [])
                    for passage in section.get('passages') or []
                )
            summary['sections'].append({
                'id': section.get('id'),
                'skill': section.get('skill'),
                'title': section.get('title'),
                'time_limit_minutes': section.get('time_limit_minutes', 0),
                'question_count': question_count,
            })
        if not summary.get('duration_minutes'):
            summary['duration_minutes'] = sum(
                section['time_limit_minutes'] or 0
                for section in summary['sections']
            )
        if not summary.get('total_questions'):
            summary['total_questions'] = sum(
                section['question_count'] for section in summary['sections']
            )
        return summary

    def retrieve(self, request, *args, **kwargs):
        paper_id = kwargs.get(self.lookup_field, kwargs.get('pk'))
        exam_type = request.query_params.get('exam_type', 'academic').lower()
        if str(paper_id).startswith('daily-quest-'):
            if using_graph():
                # Daily quest assignment/resolution is still ORM-only.
                return Response({'detail': 'Daily quest content is unavailable.'}, status=404)
            from django_app.features.daily_quest.services import DailyQuestService
            paper = DailyQuestService.resolve_paper(paper_id)
            if paper is None:
                return Response({'detail': 'Daily quest content is unavailable.'}, status=404)
            return Response(self._learner_content(paper))
        practice_paper = next((paper for paper in self._practice_papers(exam_type)
                               if paper['id'] == paper_id), None)
        if practice_paper:
            return Response(self._learner_content(practice_paper))
        lesson_paper = next((paper for paper in self._reading_lesson_papers(exam_type)
                             if paper['id'] == paper_id), None)
        if lesson_paper:
            return Response(self._learner_content(lesson_paper))
        return Response(self._learner_content(self.get_serializer(self.get_object()).data))

    @action(detail=True, methods=['get'], url_path=r'skills/(?P<skill>[^/.]+)')
    def skill_content(self, request, pk=None, skill=None):
        skill = (skill or '').lower()
        if skill not in {'reading', 'listening', 'writing', 'speaking'}:
            return Response({'detail': 'Unknown exam skill.'}, status=status.HTTP_404_NOT_FOUND)

        paper_id = str(pk)
        exam_type = request.query_params.get('exam_type', 'academic').lower()
        practice_paper = next(
            (paper for paper in self._practice_papers(exam_type)
             if paper['id'] == paper_id),
            None,
        )
        if practice_paper:
            section = next(
                (section for section in practice_paper['sections']
                 if section['skill'] == skill),
                None,
            )
            if section:
                return Response(self._learner_content(section))
            return Response({'detail': 'Skill is not included in this test.'}, status=status.HTTP_404_NOT_FOUND)

        lesson_paper = next((paper for paper in self._reading_lesson_papers(exam_type)
                             if paper['id'] == paper_id), None)
        if lesson_paper:
            section = next((section for section in lesson_paper['sections']
                            if section['skill'] == skill), None)
            if section:
                return Response(self._learner_content(section))
            return Response({'detail': 'Skill is not included in this test.'}, status=status.HTTP_404_NOT_FOUND)

        paper = self.get_object()
        section = next(
            (section for section in MockExamPaperSerializer(paper).data['sections']
             if section['skill'] == skill),
            None,
        )
        if section:
            return Response(self._learner_content(section))
        return Response({'detail': 'Skill is not included in this test.'}, status=status.HTTP_404_NOT_FOUND)

    @action(detail=False, methods=['get'], url_path='papers')
    def list_papers(self, request):
        exam_type = request.query_params.get('exam_type', 'academic').lower()
        module = request.query_params.get('module', '').lower()
        papers = list_mock_papers(exam_type=exam_type)
        serialized_papers = MockExamPaperSerializer(papers, many=True).data
        available = list(serialized_papers)
        available.extend(self._practice_papers(exam_type, module or None))
        if not module or module == 'reading':
            available.extend(self._reading_lesson_papers(exam_type))
        if module:
            available = [paper for paper in available if any(
                str(section.get('skill', '')).lower() == module
                for section in paper.get('sections', [])
            )]
        if available:
            summaries = [self._paper_summary(paper) for paper in available]
            unique = {paper['id']: paper for paper in summaries}
            return Response(list(unique.values()))
        return Response([])

    @action(detail=False, methods=['post'], url_path='submit')
    @transaction.atomic
    def submit_mock(self, request):
        serializer = MockExamSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        exam_paper_id = data['exam_paper_id']
        exam_type = data.get('exam_type', 'academic').lower()
        user_answers = data['user_answers']
        time_taken = data.get('time_taken_seconds', 0)

        paper = get_mock_paper(exam_paper_id)
        if paper:
            paper_data = MockExamPaperSerializer(paper).data
        else:
            paper_data = next((p for p in self._practice_papers(exam_type)
                               if p['id'] == exam_paper_id), None)
            if paper_data is None:
                paper_data = next((p for p in self._reading_lesson_papers(exam_type)
                                   if p['id'] == exam_paper_id), None)
        if exam_paper_id.startswith('daily-quest-'):
            if using_graph():
                # Daily quest assignment/resolution is still ORM-only.
                paper_data = None
            else:
                from django_app.features.daily_quest.services import DailyQuestService
                paper_data = DailyQuestService.resolve_paper(exam_paper_id)
        if paper_data is None:
            raise ValidationError({'exam_paper_id': 'Test content is unavailable.'})
        question_rows = []
        for section in (paper_data or {}).get('sections', []):
            skill = str(section.get('skill', '')).lower()
            questions = list(section.get('questions') or [])
            for passage in section.get('passages') or []:
                questions.extend(passage.get('questions') or [])
            question_rows.extend((skill, question) for question in questions)

        def normalized_answer(value):
            return ' '.join(str(value or '').strip().casefold().split())

        counts = {'reading': [0, 0], 'listening': [0, 0]}
        answer_analysis = []
        for skill, question in question_rows:
            if skill not in counts:
                continue
            qid = str(question.get('id', ''))
            answer_key = normalized_answer(question.get('correct_answer') or question.get('correctAnswer'))
            submitted = normalized_answer(user_answers.get(qid))
            if not answer_key:
                continue
            counts[skill][1] += 1
            options = question.get('options') or []
            selected_index = next((i for i, option in enumerate(options)
                                   if normalized_answer(option) == submitted), None)
            correct_letter = chr(ord('a') + selected_index) if selected_index is not None else None
            correct_option = (normalized_answer(options[selected_index])
                              if selected_index is not None else None)
            is_correct = bool(submitted and (submitted == answer_key or
                              (correct_letter and answer_key in {correct_letter, f'{correct_letter})', f'{correct_letter}.'}) or
                              (correct_option and answer_key == correct_option)))
            answer_analysis.append({
                'question_id': qid,
                'user_answer': str(user_answers.get(qid, '')),
                'correct_answer': str(question.get('correct_answer') or question.get('correctAnswer') or ''),
                'is_correct': is_correct,
                'explanation': question.get('explanation') or '',
            })
            if is_correct:
                counts[skill][0] += 1

        raw_reading, total_reading = counts['reading']
        raw_listening, total_listening = counts['listening']
        reading_band = (academic_reading_raw_to_band(raw_reading) if exam_type == 'academic'
                        else general_reading_raw_to_band(raw_reading)) if total_reading else 0.0
        listening_band = listening_raw_to_band(raw_listening) if total_listening else 0.0
        scored_bands = [band for band, total in ((reading_band, total_reading),
                                                  (listening_band, total_listening)) if total]
        # Writing and speaking require examiner evaluation; never fabricate bands.
        overall_band = calculate_overall_band(scored_bands) if scored_bands else 0.0

        client_event_id = request.headers.get('Idempotency-Key')
        if client_event_id:
            try:
                client_event_id = uuid.UUID(client_event_id)
            except (ValueError, TypeError):
                raise ValidationError({'Idempotency-Key': 'Must be a UUID.'})
        result_values = dict(
            exam_paper_id=exam_paper_id,
            exam_title=(paper_data or {}).get('title', 'IELTS Mock Practice Test'),
            exam_type=exam_type,
            overall_band=overall_band,
            reading_band=reading_band,
            listening_band=listening_band,
            writing_band=0.0,
            speaking_band=0.0,
            reading_raw_score=raw_reading,
            listening_raw_score=raw_listening,
            total_reading_questions=total_reading,
            total_listening_questions=total_listening,
            time_taken_seconds=time_taken,
            user_answers=user_answers,
            all_questions=[{**q, 'id': str(q.get('id', '')), 'skill': skill,
                            'question_type': q.get('question_type', q.get('questionType', ''))}
                           for skill, q in question_rows],
            detailed_feedback={
                'answer_analysis': answer_analysis,
                'summary': (f'Objective score: Band {overall_band}.' if scored_bands
                            else 'Answers saved. This test has no objectively scored answer key.'),
                'writing_speaking_status': 'pending_manual_or_ai_evaluation',
            }
        )
        result, created = save_mock_result(
            request.user, client_event_id, result_values
        )

        if not created:
            return Response(MockExamResultSerializer(result).data, status=status.HTTP_200_OK)

        from django_app.features.analytics.services import AnalyticsService
        AnalyticsService.schedule_daily_summary(request.user.pk, timezone.localdate())

        if not using_graph():
            from django_app.features.daily_quest.services import DailyQuestService
            DailyQuestService.complete_daily_quest(request.user)

        return Response(MockExamResultSerializer(result).data, status=status.HTTP_201_CREATED)


class MockExamResultViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Retrieves user's historical mock exam results.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = MockExamResultSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if using_graph():
                return []
            return MockExamResultModel.objects.none()
        if using_graph():
            return list_user_results(MockExamResultModel, self.request.user)
        return MockExamResultModel.objects.filter(user=self.request.user).order_by('-created_at')

    def get_object(self):
        if not using_graph():
            return super().get_object()
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        pk = self.kwargs[lookup_url_kwarg]
        try:
            instance = get_user_result(MockExamResultModel, self.request.user, pk)
        except MockExamResultModel.DoesNotExist:
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance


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
        
        data = serializer.validated_data
        module = data['module_type']
        if module in {'writing', 'speaking'}:
            answers = data['user_answers']
            key = 'text' if module == 'writing' else 'transcript'
            value = answers.get(key) if isinstance(answers, dict) else None
            if not isinstance(value, str) or not value.strip():
                raise ValidationError({'user_answers': f'Provide a non-empty {key}.'})

        try:
            result = AssessmentService.evaluate(
                user=request.user,
                module_type=module,
                content_id=data['content_id'],
                user_answers=data['user_answers'],
                metadata=data.get('metadata'),
                time_spent_seconds=data.get('time_spent_seconds', 0),
                client_event_id=request.headers.get('Idempotency-Key'),
            )
        except AIEngineError:
            return Response({'detail': 'Evaluation is temporarily unavailable.'},
                            status=status.HTTP_503_SERVICE_UNAVAILABLE)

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
