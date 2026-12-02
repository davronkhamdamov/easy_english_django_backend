from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from django_app.features.identity.models import User
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.assessment.serializers import MockExamResultSerializer


class MockSubmissionAnswerTests(TestCase):
    @patch('django_app.features.daily_quest.services.DailyQuestService.complete_daily_quest')
    @patch('django_app.features.analytics.services.AnalyticsService.schedule_daily_summary')
    @patch('django_app.features.assessment.views.MockExamViewSet._practice_papers')
    def test_submission_persists_answer_keys_and_server_grading(self, papers, _summary, _quest):
        questions = [
            {'id': 'q1', 'correct_answer': 'TRUE', 'explanation': 'The passage confirms it.'},
            {'id': 'q2', 'correct_answer': 'FALSE'},
            {'id': 'q3', 'correct_answer': 'A', 'options': ['One', 'Two']},
            {'id': 'q4', 'correct_answer': 'NOT GIVEN'},
        ]
        papers.return_value = [{'id': 'practice-test', 'title': 'Test', 'sections': [
            {'skill': 'reading', 'passages': [{'questions': questions}]},
        ]}]
        user = User.objects.create_user(username='answers', email='answers@example.com', password='test-password')
        client = APIClient()
        client.force_authenticate(user)
        response = client.post('/api/v1/mock-exam/submit/', {
            'exam_paper_id': 'practice-test',
            'user_answers': {'q1': ' true ', 'q2': 'TRUE', 'q3': 'One'},
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        analysis = response.data['answer_analysis']
        self.assertEqual([row['is_correct'] for row in analysis], [True, False, True, False])
        self.assertEqual([row['correct_answer'] for row in analysis], ['TRUE', 'FALSE', 'A', 'NOT GIVEN'])
        self.assertEqual(analysis[0]['explanation'], 'The passage confirms it.')
        self.assertEqual(response.data['reading_raw_score'], 2)
        self.assertEqual(response.data['all_questions'][0]['correct_answer'], 'TRUE')
        saved = MockExamResultModel.objects.get(pk=response.data['id'])
        self.assertEqual(MockExamResultSerializer(saved).data['answer_analysis'], analysis)

    def test_legacy_result_without_analysis_serializes_safely(self):
        result = MockExamResultModel(exam_paper_id='old', overall_band=1, detailed_feedback={})
        self.assertEqual(MockExamResultSerializer(result).data['answer_analysis'], [])
