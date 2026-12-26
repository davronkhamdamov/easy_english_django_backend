import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.analytics.models import LearningEvent
from django_app.features.assessment.models import (
    MockExamPaperModel,
    MockExamQuestionModel,
    MockExamResultModel,
    MockExamSectionModel,
    PlacementDiagnosticResult,
    TestResult,
)
from django_app.features.assessment.views import PLACEMENT_V1
from django_app.features.daily_quest.models import DailyQuestRecord
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt, PracticeContent
from django_app.features.reading.models import ReadingLessonModel
from django_app.shared.ai import AIEngineUnavailable
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository
from django_app.shared.utils import (
    academic_reading_raw_to_band,
    calculate_overall_band,
    listening_raw_to_band,
)

GATEWAY_SECRET = 'graph-assessment-test-secret'
LEARNER_HIDDEN_KEYS = {
    'correct_answer', 'correctAnswer', 'correct_option_index', 'correct_index',
    'answer', 'answer_key', 'explanation', 'sample_answer', 'sampleAnswer',
    'transcript',
}


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(
    GATEWAY_SECRET=GATEWAY_SECRET,
    PLACEMENT_V1_AUDIO_URL='https://media.example.test/placement.mp3',
)
class GraphAssessmentTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.prefix = f'neo4j-assessment-{self.suffix}'
        self.content_prefix = f'neo4j_assessment_{self.suffix}'
        self.user_ids = []
        self.headers = self._new_headers('student')
        self.addCleanup(self._cleanup)

    # -- fixtures and cleanup -------------------------------------------

    def _new_headers(self, role):
        user_id = uuid.uuid4()
        email = f'graph-assessment-{self.suffix}-{len(self.user_ids)}@example.invalid'
        self.user_ids.append(str(user_id))
        return {
            'HTTP_X_USER_ID': str(user_id),
            'HTTP_X_USER_EMAIL': email,
            'HTTP_X_USER_ROLE': role,
            'HTTP_X_GATEWAY_SECRET': GATEWAY_SECRET,
        }

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_ids = list(self.user_ids)
        if user_ids:
            for label in (
                'learningevent', 'learningactivity', 'practiceattempt',
                'mockexamresultmodel', 'placementdiagnosticresult', 'testresult',
                'dailyquestrecord', 'userstreak', 'userlearningmemory',
                'studentprofile',
            ):
                client.query(
                    f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id IN $user_ids '
                    'DETACH DELETE n',
                    {'user_ids': user_ids},
                )
            client.query(
                'MATCH (u:Row:T_django_app_user) '
                'WHERE u._key IN $keys OR u.email STARTS WITH $email_prefix '
                'DETACH DELETE u',
                {
                    'keys': [row_key('django_app_user', [uid]) for uid in user_ids],
                    'email_prefix': f'graph-assessment-{self.suffix}-',
                },
            )
        # Delete only nodes created with this test's unique prefixes.
        for label in (
            'mockexamquestionmodel', 'mockexamsectionmodel', 'mockexampapermodel',
            'practicecontent', 'readinglessonmodel',
        ):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.id STARTS WITH $prefix '
                'DETACH DELETE n',
                {'prefix': self.prefix if 'mockexam' in label else self.content_prefix},
            )
        # Auto-increment Sequence side effect from StudentProfile rows created by
        # gateway auth. Reset to the current max instead of deleting global state.
        rows = client.query(
            'MATCH (n:Row:T_django_app_studentprofile) RETURN max(toInteger(n.id)) AS max_id'
        )
        maximum = int(rows[0]['max_id'] or 0) if rows else 0
        if maximum:
            client.query(
                "MERGE (s:Sequence {table: 'django_app_studentprofile'}) "
                'SET s.value = $value',
                {'value': maximum},
            )
        else:
            client.query(
                "MATCH (s:Sequence {table: 'django_app_studentprofile'}) DELETE s"
            )

    def _create_mock_paper(self):
        paper_id = f'{self.prefix}-paper'
        paper = GraphRepository(MockExamPaperModel).create(
            id=paper_id,
            title='Graph Assessment Mock',
            exam_type='academic',
            description='Graph-backed mock paper',
            difficulty='Hard',
        )
        reading = GraphRepository(MockExamSectionModel).create(
            id=f'{paper_id}-reading',
            paper=paper,
            skill='reading',
            title='Reading',
            time_limit_minutes=60,
            passages=[{
                'id': f'{paper_id}-passage',
                'title': 'Passage',
                'content': 'Graph reading passage text.',
                'section_number': 1,
                'questions': [{
                    'id': f'{paper_id}-pq1',
                    'prompt': 'Passage question',
                    'options': ['One', 'Two'],
                    'correct_answer': 'One',
                    'explanation': 'Hidden passage rationale.',
                }],
            }],
            audio_url='https://example.test/reading.mp3',
            transcript='Hidden reading transcript.',
        )
        GraphRepository(MockExamQuestionModel).create(
            id=f'{paper_id}-q1',
            section=reading,
            order_index=1,
            question_type='true_false',
            prompt='The graph statement is true.',
            options=[],
            correct_answer='TRUE',
            explanation='The passage confirms it.',
            passage_id=f'{paper_id}-passage',
            section_number=1,
        )
        listening = GraphRepository(MockExamSectionModel).create(
            id=f'{paper_id}-listening',
            paper=paper,
            skill='listening',
            title='Listening',
            time_limit_minutes=30,
            passages=[],
            audio_url='https://example.test/listening.mp3',
            transcript='Hidden listening transcript.',
        )
        GraphRepository(MockExamQuestionModel).create(
            id=f'{paper_id}-l1',
            section=listening,
            order_index=1,
            question_type='multiple_choice',
            prompt='Choose the answer you hear.',
            options=['A', 'B'],
            correct_answer='A',
            explanation='The audio says A.',
            section_number=1,
        )
        return paper_id

    def _assert_no_hidden_keys(self, payload):
        if isinstance(payload, dict):
            for key, value in payload.items():
                self.assertNotIn(key, LEARNER_HIDDEN_KEYS)
                self._assert_no_hidden_keys(value)
        elif isinstance(payload, (list, tuple)):
            for item in payload:
                self._assert_no_hidden_keys(item)

    def _graph_attempts(self, user_id=None):
        return GraphRepository(PracticeAttempt).filter(
            user_id=user_id or self.user_ids[0]
        )

    # -- placement diagnostics ------------------------------------------

    def test_placement_diagnostic_submit_reads_and_writes_graph(self):
        self.assertEqual(
            self.client.get('/api/v1/placement/questions/').status_code, 401
        )
        questions = self.client.get(
            '/api/v1/placement/questions/', **self.headers
        ).data
        self.assertEqual([item['id'] for item in questions], [item[0] for item in PLACEMENT_V1])
        self.assertTrue(all('correct_option_index' not in item for item in questions))
        self.assertTrue(all(
            item.get('audio_url') for item in questions if item['section'] == 'listening'
        ))

        invalid = self.client.post(
            '/api/v1/placement/submit/',
            {'user_answers': {questions[0]['id']: 99}},
            format='json',
            **self.headers,
        )
        self.assertEqual(invalid.status_code, 400)

        answers = {qid: correct for qid, _, _, _, correct, _ in PLACEMENT_V1}
        response = self.client.post(
            '/api/v1/placement/submit/',
            {'user_answers': answers, 'target_band': 8.0},
            format='json',
            **self.headers,
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['overall_band'], 9)
        self.assertEqual(response.data['accuracy_percentage'], 100)
        self.assertEqual(response.data['target_band'], 8.0)
        self.assertEqual(str(response.data['user']), self.user_ids[0])
        self.assertEqual(
            response.data['section_scores']['Reading']['score'], 100.0
        )
        result_id = response.data['id']

        stored = GraphRepository(PlacementDiagnosticResult).get_by_pk(result_id)
        self.assertEqual(stored.overall_band, 9.0)
        self.assertEqual(stored.user_id, uuid.UUID(self.user_ids[0]))
        self.assertEqual(stored.target_band, 8.0)
        self.assertEqual(
            PlacementDiagnosticResult.objects.filter(
                user_id=self.user_ids[0]
            ).count(),
            0,
        )

        profile = GraphRepository(StudentProfile).first(user_id=self.user_ids[0])
        self.assertIsNotNone(profile)
        self.assertEqual(profile.current_level, 'Advanced')
        self.assertEqual(profile.daily_goal_minutes, 30)
        self.assertEqual(profile.target_overall_band, 8.0)
        self.assertEqual(StudentProfile.objects.count(), 0)

        listed = self.client.get('/api/v1/placement/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertIn(result_id, [item['id'] for item in listed.data['results']])

        retrieved = self.client.get(
            f'/api/v1/placement/{result_id}/', **self.headers
        )
        self.assertEqual(retrieved.status_code, 200, retrieved.data)
        self.assertEqual(str(retrieved.data['user']), self.user_ids[0])

        other_headers = self._new_headers('student')
        self.assertEqual(
            self.client.get(
                f'/api/v1/placement/{result_id}/', **other_headers
            ).status_code,
            404,
        )

    @override_settings(PLACEMENT_V1_AUDIO_URL='')
    def test_placement_without_audio_skips_listening_in_graph(self):
        questions = self.client.get(
            '/api/v1/placement/questions/', **self.headers
        ).data
        self.assertEqual(len(questions), 6)
        self.assertNotIn('listening', {item['section'] for item in questions})
        answers = {
            qid: correct for qid, skill, _, _, correct, _ in PLACEMENT_V1
            if skill != 'listening'
        }
        response = self.client.post(
            '/api/v1/placement/submit/',
            {'user_answers': answers},
            format='json',
            **self.headers,
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['overall_band'], 9)
        self.assertNotIn('Listening', response.data['section_scores'])
        self.assertEqual(
            GraphRepository(PlacementDiagnosticResult).count(
                user_id=self.user_ids[0]
            ),
            1,
        )

    # -- TestResult CRUD ------------------------------------------------

    def test_test_result_crud_is_user_scoped_in_graph(self):
        payload = {
            'skill': 'writing',
            'overall_band': 7.5,
            'sub_scores': {'task_achievement': 8.0},
            'ai_feedback': {'summary': 'Strong argument.'},
            'user_submission': 'Graph essay text.',
        }
        created = self.client.post(
            '/api/v1/test-results/', payload, format='json', **self.headers
        )
        self.assertEqual(created.status_code, 201, created.data)
        result_id = created.data['id']
        self.assertEqual(str(created.data['user']), self.user_ids[0])
        self.assertEqual(created.data['sub_scores'], {'task_achievement': 8.0})

        stored = GraphRepository(TestResult).get_by_pk(result_id)
        self.assertEqual(stored.overall_band, 7.5)
        self.assertEqual(stored.user_id, uuid.UUID(self.user_ids[0]))
        self.assertEqual(stored.sub_scores, {'task_achievement': 8.0})
        self.assertEqual(TestResult.objects.count(), 0)

        listed = self.client.get('/api/v1/test-results/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertIn(result_id, [item['id'] for item in listed.data['results']])

        retrieved = self.client.get(
            f'/api/v1/test-results/{result_id}/', **self.headers
        )
        self.assertEqual(retrieved.status_code, 200, retrieved.data)
        self.assertEqual(str(retrieved.data['user']), self.user_ids[0])

        other_headers = self._new_headers('student')
        self.assertEqual(
            self.client.get(
                f'/api/v1/test-results/{result_id}/', **other_headers
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(
                f'/api/v1/test-results/{result_id}/', **other_headers
            ).status_code,
            404,
        )

        updated = self.client.patch(
            f'/api/v1/test-results/{result_id}/',
            {'overall_band': 8.0},
            format='json',
            **self.headers,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['overall_band'], 8.0)
        stored = GraphRepository(TestResult).get_by_pk(result_id)
        self.assertEqual(stored.overall_band, 8.0)

        deleted = self.client.delete(
            f'/api/v1/test-results/{result_id}/', **self.headers
        )
        self.assertEqual(deleted.status_code, 204)
        with self.assertRaises(TestResult.DoesNotExist):
            GraphRepository(TestResult).get_by_pk(result_id)
        self.assertEqual(TestResult.objects.count(), 0)

    # -- mock exam catalog ----------------------------------------------

    def test_mock_exam_catalog_reads_papers_practice_and_lessons_from_graph(self):
        paper_id = self._create_mock_paper()

        practice_id = f'{self.content_prefix}-practice'
        GraphRepository(PracticeContent).create(
            id=practice_id,
            module='reading',
            title='Graph Practice',
            difficulty='Medium',
            is_published=True,
            payload={
                'test_name': f'Graph Practice {self.suffix}',
                'duration_mins': 12,
                'passage_text': 'Graph practice passage text.',
                'questions': [{
                    'id': f'{practice_id}-q1',
                    'prompt': 'Practice question',
                    'options': ['One', 'Two'],
                    'correct_answer': 'One',
                    'explanation': 'Hidden practice rationale.',
                }],
            },
        )
        practice_paper_id = f'practice-graph-practice-{self.suffix}'

        draft_id = f'{self.content_prefix}-draft'
        GraphRepository(PracticeContent).create(
            id=draft_id,
            module='reading',
            title='Unpublished Graph Practice',
            is_published=False,
            payload={'passage_text': 'Draft passage.', 'questions': []},
        )

        lesson_id = f'{self.content_prefix}-lesson'
        GraphRepository(ReadingLessonModel).create(
            id=lesson_id,
            title='Graph Reading Lesson',
            skill_category='scanning',
            cefr_level='B2',
            passage_text='Graph lesson passage text.',
            questions_data=[{
                'id': f'{lesson_id}-q1',
                'prompt': 'Lesson question',
                'options': ['X', 'Y'],
                'correct_answer': 'X',
                'explanation': 'Hidden lesson rationale.',
            }],
            target_word_ids=[],
        )
        lesson_paper_id = f'reading-{lesson_id}'

        papers = self.client.get(
            '/api/v1/mock-exam/papers/?exam_type=academic', **self.headers
        )
        self.assertEqual(papers.status_code, 200, papers.data)
        by_id = {item['id']: item for item in papers.data}
        self.assertIn(paper_id, by_id)
        self.assertIn(practice_paper_id, by_id)
        self.assertIn(lesson_paper_id, by_id)
        self.assertNotIn(f'practice-item-{draft_id}', by_id)
        self.assertEqual(
            {section['skill'] for section in by_id[paper_id]['sections']},
            {'reading', 'listening'},
        )
        practice_paper = by_id[practice_paper_id]
        self.assertEqual(practice_paper['total_questions'], 1)
        self.assertEqual(practice_paper['sections'][0]['question_count'], 1)

        listed = self.client.get('/api/v1/mock-exam/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self._assert_no_hidden_keys(listed.data)
        self.assertIn(paper_id, [item['id'] for item in listed.data['results']])

        detail = self.client.get(f'/api/v1/mock-exam/{paper_id}/', **self.headers)
        self.assertEqual(detail.status_code, 200, detail.data)
        self._assert_no_hidden_keys(detail.data)
        self.assertEqual(
            {section['skill'] for section in detail.data['sections']},
            {'reading', 'listening'},
        )
        reading = next(
            section for section in detail.data['sections']
            if section['skill'] == 'reading'
        )
        self.assertEqual(reading['questions'][0]['id'], f'{paper_id}-q1')
        self.assertNotIn('correct_answer', reading['questions'][0])

        reading_skill = self.client.get(
            f'/api/v1/mock-exam/{paper_id}/skills/reading/', **self.headers
        )
        self.assertEqual(reading_skill.status_code, 200, reading_skill.data)
        self.assertEqual(reading_skill.data['skill'], 'reading')
        self._assert_no_hidden_keys(reading_skill.data)
        self.assertEqual(
            reading_skill.data['passages'][0]['content'],
            'Graph reading passage text.',
        )

        listening_skill = self.client.get(
            f'/api/v1/mock-exam/{paper_id}/skills/listening/', **self.headers
        )
        self.assertEqual(listening_skill.status_code, 200, listening_skill.data)
        self.assertEqual(listening_skill.data['skill'], 'listening')
        self._assert_no_hidden_keys(listening_skill.data)
        self.assertEqual(
            self.client.get(
                f'/api/v1/mock-exam/{paper_id}/skills/writing/', **self.headers
            ).status_code,
            404,
        )

        practice_detail = self.client.get(
            f'/api/v1/mock-exam/{practice_paper_id}/', **self.headers
        )
        self.assertEqual(practice_detail.status_code, 200, practice_detail.data)
        self._assert_no_hidden_keys(practice_detail.data)
        self.assertEqual(
            practice_detail.data['sections'][0]['passages'][0]['content'],
            'Graph practice passage text.',
        )

        lesson_detail = self.client.get(
            f'/api/v1/mock-exam/{lesson_paper_id}/', **self.headers
        )
        self.assertEqual(lesson_detail.status_code, 200, lesson_detail.data)
        self._assert_no_hidden_keys(lesson_detail.data)
        self.assertEqual(
            lesson_detail.data['sections'][0]['passages'][0]['content'],
            'Graph lesson passage text.',
        )

        self.assertEqual(MockExamPaperModel.objects.count(), 0)
        self.assertEqual(PracticeContent.objects.count(), 0)
        self.assertEqual(ReadingLessonModel.objects.count(), 0)

        # Practice-content papers also submit and grade through the graph.
        submitted = self.client.post(
            '/api/v1/mock-exam/submit/',
            {
                'exam_paper_id': practice_paper_id,
                'user_answers': {f'{practice_id}-q1': ' One '},
                'time_taken_seconds': 20,
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(submitted.status_code, 201, submitted.data)
        self.assertEqual(submitted.data['reading_raw_score'], 1)
        self.assertEqual(
            GraphRepository(MockExamResultModel).count(user_id=self.user_ids[0]),
            1,
        )

    # -- mock exam submission -------------------------------------------

    def test_mock_exam_submission_grades_and_is_idempotent_in_graph(self):
        paper_id = self._create_mock_paper()
        answers = {
            f'{paper_id}-q1': ' true ',
            f'{paper_id}-pq1': 'Two',
            f'{paper_id}-l1': 'A',
        }
        idempotency_key = str(uuid.uuid4())
        headers = {**self.headers, 'HTTP_IDEMPOTENCY_KEY': idempotency_key}

        response = self.client.post(
            '/api/v1/mock-exam/submit/',
            {
                'exam_paper_id': paper_id,
                'user_answers': answers,
                'time_taken_seconds': 42,
            },
            format='json',
            **headers,
        )
        self.assertEqual(response.status_code, 201, response.data)
        result_id = response.data['id']
        self.assertEqual(response.data['exam_title'], 'Graph Assessment Mock')
        self.assertEqual(str(response.data['user']), self.user_ids[0])
        self.assertEqual(response.data['reading_raw_score'], 1)
        self.assertEqual(response.data['listening_raw_score'], 1)
        self.assertEqual(response.data['total_reading_questions'], 2)
        self.assertEqual(response.data['total_listening_questions'], 1)
        self.assertEqual(response.data['time_taken_seconds'], 42)
        expected_reading = academic_reading_raw_to_band(1)
        expected_listening = listening_raw_to_band(1)
        self.assertEqual(response.data['reading_band'], expected_reading)
        self.assertEqual(response.data['listening_band'], expected_listening)
        self.assertEqual(
            response.data['overall_band'],
            calculate_overall_band([expected_reading, expected_listening]),
        )
        analysis = {row['question_id']: row for row in response.data['answer_analysis']}
        self.assertEqual(
            set(analysis),
            {f'{paper_id}-q1', f'{paper_id}-pq1', f'{paper_id}-l1'},
        )
        self.assertTrue(analysis[f'{paper_id}-q1']['is_correct'])
        self.assertFalse(analysis[f'{paper_id}-pq1']['is_correct'])
        self.assertTrue(analysis[f'{paper_id}-l1']['is_correct'])
        self.assertEqual(analysis[f'{paper_id}-q1']['correct_answer'], 'TRUE')
        self.assertEqual(
            response.data['all_questions'][0]['correct_answer'] in {'TRUE', 'One', 'A'},
            True,
        )

        stored = GraphRepository(MockExamResultModel).get_by_pk(result_id)
        self.assertEqual(stored.user_id, uuid.UUID(self.user_ids[0]))
        self.assertEqual(stored.reading_raw_score, 1)
        self.assertEqual(stored.listening_raw_score, 1)
        self.assertEqual(
            stored.detailed_feedback.get('answer_analysis'),
            response.data['answer_analysis'],
        )
        self.assertEqual(
            MockExamResultModel.objects.filter(user_id=self.user_ids[0]).count(), 0
        )
        self.assertEqual(DailyQuestRecord.objects.count(), 0)

        replay = self.client.post(
            '/api/v1/mock-exam/submit/',
            {
                'exam_paper_id': paper_id,
                'user_answers': answers,
                'time_taken_seconds': 99,
            },
            format='json',
            **headers,
        )
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(replay.data['id'], result_id)
        self.assertEqual(replay.data['time_taken_seconds'], 42)
        self.assertEqual(
            GraphRepository(MockExamResultModel).count(user_id=self.user_ids[0]),
            1,
        )

        bad_key = self.client.post(
            '/api/v1/mock-exam/submit/',
            {'exam_paper_id': paper_id, 'user_answers': answers},
            format='json',
            **{**self.headers, 'HTTP_IDEMPOTENCY_KEY': 'not-a-uuid'},
        )
        self.assertEqual(bad_key.status_code, 400)
        self.assertEqual(
            GraphRepository(MockExamResultModel).count(user_id=self.user_ids[0]),
            1,
        )

        listed = self.client.get('/api/v1/mock-results/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertIn(result_id, [item['id'] for item in listed.data['results']])
        retrieved = self.client.get(
            f'/api/v1/mock-results/{result_id}/', **self.headers
        )
        self.assertEqual(retrieved.status_code, 200, retrieved.data)
        self.assertEqual(str(retrieved.data['user']), self.user_ids[0])
        self.assertEqual(
            retrieved.data['answer_analysis'], response.data['answer_analysis']
        )

        other_headers = self._new_headers('student')
        self.assertEqual(
            self.client.get(
                f'/api/v1/mock-results/{result_id}/', **other_headers
            ).status_code,
            404,
        )

    # -- mock exam admin CRUD -------------------------------------------

    def test_mock_exam_admin_crud_cascades_in_graph(self):
        admin_headers = self._new_headers('admin')
        paper_id = f'{self.prefix}-admin'

        self.assertEqual(
            self.client.post(
                '/api/v1/mock-exam/',
                {'id': paper_id, 'title': 'Forbidden Paper'},
                format='json',
                **self.headers,
            ).status_code,
            403,
        )

        created = self.client.post(
            '/api/v1/mock-exam/',
            {
                'id': paper_id,
                'title': 'Admin Paper',
                'exam_type': 'academic',
                'description': 'Admin-created graph paper',
                'difficulty': 'Easy',
            },
            format='json',
            **admin_headers,
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['id'], paper_id)
        self.assertEqual(created.data['sections'], [])
        stored = GraphRepository(MockExamPaperModel).get_by_pk(paper_id)
        self.assertEqual(stored.title, 'Admin Paper')
        self.assertEqual(MockExamPaperModel.objects.count(), 0)

        section_id = f'{paper_id}-section'
        question_id = f'{paper_id}-question'
        section = GraphRepository(MockExamSectionModel).create(
            id=section_id,
            paper=stored,
            skill='reading',
            title='Admin Reading',
            time_limit_minutes=45,
            passages=[],
        )
        GraphRepository(MockExamQuestionModel).create(
            id=question_id,
            section=section,
            order_index=1,
            prompt='Admin question',
            options=['A', 'B'],
            correct_answer='A',
            explanation='Admin explanation',
            section_number=1,
        )

        retrieved = self.client.get(
            f'/api/v1/mock-exam/{paper_id}/', **admin_headers
        )
        self.assertEqual(retrieved.status_code, 200, retrieved.data)
        self._assert_no_hidden_keys(retrieved.data)
        self.assertEqual(retrieved.data['sections'][0]['id'], section_id)
        self.assertEqual(
            retrieved.data['sections'][0]['questions'][0]['id'], question_id
        )

        updated = self.client.patch(
            f'/api/v1/mock-exam/{paper_id}/',
            {'title': 'Updated Admin Paper'},
            format='json',
            **admin_headers,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['title'], 'Updated Admin Paper')
        self.assertEqual(updated.data['sections'][0]['id'], section_id)
        self.assertEqual(
            GraphRepository(MockExamPaperModel).get_by_pk(paper_id).title,
            'Updated Admin Paper',
        )

        deleted = self.client.delete(
            f'/api/v1/mock-exam/{paper_id}/', **admin_headers
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(GraphRepository(MockExamPaperModel).exists(id=paper_id))
        self.assertFalse(GraphRepository(MockExamSectionModel).exists(id=section_id))
        self.assertFalse(GraphRepository(MockExamQuestionModel).exists(id=question_id))
        self.assertEqual(
            self.client.get(
                f'/api/v1/mock-exam/{paper_id}/', **admin_headers
            ).status_code,
            404,
        )

    # -- assessment engine ----------------------------------------------

    @patch('django_app.shared.ai.client.AIEngineClient._make_request')
    def test_assessment_engine_writing_logs_graph_attempt_and_event(self, engine_request):
        engine_request.return_value = {
            'overall_band': 7.5,
            'strengths': ['Clear thesis'],
            'weaknesses': ['Tone'],
            'sub_scores': {'task_achievement': 8.0},
            'feedback': {'summary': 'Strong argument.'},
        }
        content_id = f'{self.prefix}-essay'
        idempotency_key = str(uuid.uuid4())
        headers = {**self.headers, 'HTTP_IDEMPOTENCY_KEY': idempotency_key}
        payload = {
            'module_type': 'writing',
            'content_id': content_id,
            'user_answers': {'text': 'A complete graph-mode essay.'},
            'metadata': {'target_band': 7.0},
            'time_spent_seconds': 90,
        }
        response = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **headers
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['band_score'], 7.5)
        self.assertEqual(response.data['score'], 75.0)
        self.assertAlmostEqual(response.data['accuracy_rate'], 83.3333333, places=5)
        self.assertEqual(response.data['feedback']['strengths'], ['Clear thesis'])
        self.assertEqual(response.data['weakness_tags'], ['Tone'])
        self.assertEqual(response.data['sub_scores'], {'task_achievement': 8.0})
        self.assertEqual(response.data['metadata'], {'target_band': 7.0})

        attempts = self._graph_attempts()
        self.assertEqual(len(attempts), 1)
        attempt = attempts[0]
        self.assertEqual(attempt.module_type, 'writing')
        self.assertEqual(attempt.practice_type, 'writing')
        self.assertEqual(attempt.skill, 'writing')
        self.assertEqual(attempt.score, 75.0)
        self.assertEqual(attempt.max_score, 100.0)
        self.assertAlmostEqual(attempt.accuracy_rate, 75.0, places=2)
        self.assertEqual(attempt.band_score, 7.5)
        self.assertEqual(attempt.total_questions, 1)
        self.assertEqual(attempt.time_spent_seconds, 90)
        self.assertEqual(
            attempt.metadata, {'content_id': content_id, 'target_band': 7.0}
        )
        self.assertEqual(attempt.client_event_id, uuid.UUID(idempotency_key))

        events = GraphRepository(LearningEvent).filter(user_id=self.user_ids[0])
        self.assertEqual(len(events), 1)
        event = events[0]
        self.assertEqual(event.event_type, 'practice_completed')
        self.assertEqual(event.module_type, 'writing')
        self.assertEqual(event.content_id, content_id)
        self.assertEqual(event.payload['attempt_id'], str(attempt.id))
        self.assertEqual(event.payload['band_score'], 7.5)

        profile = GraphRepository(StudentProfile).first(user_id=self.user_ids[0])
        self.assertEqual(profile.last_active_date, timezone.now().date())
        self.assertEqual(PracticeAttempt.objects.count(), 0)
        self.assertEqual(LearningEvent.objects.count(), 0)

        replay = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **headers
        )
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(replay.data['band_score'], 7.5)
        self.assertEqual(len(self._graph_attempts()), 1)
        self.assertEqual(
            GraphRepository(LearningEvent).count(user_id=self.user_ids[0]), 1
        )

    def test_assessment_engine_objective_scoring_and_idempotency_use_graph(self):
        content_id = f'{self.prefix}-grammar'
        idempotency_key = str(uuid.uuid4())
        headers = {**self.headers, 'HTTP_IDEMPOTENCY_KEY': idempotency_key}
        payload = {
            'module_type': 'grammar',
            'content_id': content_id,
            'user_answers': {
                'q1': {'is_correct': True},
                'q2': {'is_correct': False},
            },
            'metadata': {'correct_answers': 1},
            'time_spent_seconds': 15,
        }
        response = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **headers
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['score'], 50.0)
        self.assertEqual(response.data['accuracy_rate'], 50.0)
        self.assertEqual(response.data['band_score'], 6.5)
        self.assertEqual(response.data['metadata'], {'correct_answers': 1})

        attempts = self._graph_attempts()
        self.assertEqual(len(attempts), 1)
        attempt = attempts[0]
        self.assertEqual(attempt.module_type, 'grammar')
        self.assertEqual(attempt.skill, 'grammar')
        self.assertEqual(attempt.correct_answers, 1)
        self.assertEqual(attempt.total_questions, 2)
        self.assertEqual(attempt.metadata['content_id'], content_id)
        self.assertEqual(attempt.client_event_id, uuid.UUID(idempotency_key))

        replay = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **headers
        )
        self.assertEqual(replay.status_code, 200, replay.data)
        self.assertEqual(len(self._graph_attempts()), 1)

        invalid = self.client.post(
            '/api/v1/assessment/evaluate/',
            {**payload, 'content_id': f'{self.prefix}-second'},
            format='json',
            **{**self.headers, 'HTTP_IDEMPOTENCY_KEY': 'not-a-uuid'},
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(len(self._graph_attempts()), 1)
        self.assertEqual(PracticeAttempt.objects.count(), 0)

        rubric = self.client.get(
            '/api/v1/assessment/rubric/writing/?content_id=essay-1', **self.headers
        )
        self.assertEqual(rubric.status_code, 200, rubric.data)
        self.assertEqual(rubric.data['criteria'], 'Standard IELTS Rubric')
        self.assertEqual(rubric.data['content_id'], 'essay-1')

    @patch('django_app.shared.ai.client.AIEngineClient._make_request')
    def test_assessment_engine_qualitative_and_outage_do_not_log_attempts(self, engine_request):
        payload = {
            'module_type': 'writing',
            'content_id': f'{self.prefix}-qualitative',
            'user_answers': {'text': 'An essay with only qualitative feedback.'},
        }
        engine_request.return_value = {'strengths': ['Clear thesis']}
        response = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **self.headers
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data['band_score'])
        self.assertEqual(response.data['feedback']['strengths'], ['Clear thesis'])
        self.assertFalse(
            GraphRepository(PracticeAttempt).exists(user_id=self.user_ids[0])
        )

        engine_request.side_effect = AIEngineUnavailable('Offline')
        unavailable = self.client.post(
            '/api/v1/assessment/evaluate/', payload, format='json', **self.headers
        )
        self.assertEqual(unavailable.status_code, 503)
        self.assertFalse(
            GraphRepository(PracticeAttempt).exists(user_id=self.user_ids[0])
        )
        self.assertEqual(PracticeAttempt.objects.count(), 0)
