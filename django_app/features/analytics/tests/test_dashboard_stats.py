import uuid
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from django_app.features.analytics.models import LearningActivity
from django_app.features.analytics.services import AnalyticsService
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.identity.models import User
from django_app.features.practice.models import PracticeAttempt
from django_app.features.practice.services import PracticeAttemptService
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem


class DashboardStatsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='analytics_student', email='analytics@example.test', password='Pass12345!'
        )
        self.client = APIClient()
        self.client.force_authenticate(self.user)

    def test_overview_returns_real_mastery_weekly_time_and_daily_activity(self):
        topic = GrammarTopicModel.objects.create(id='present-perfect', title='Present perfect')
        UserGrammarTopicProgress.objects.create(
            user=self.user, topic=topic, status='completed', mastery_percentage=95
        )
        item = WordBankItem.objects.create(word='resilient')
        VocabularyMastery.objects.create(user=self.user, word_item=item, mastery_level=4)
        PracticeAttempt.objects.create(
            user=self.user, module_type='reading', practice_type='reading', skill='reading',
            score=8, max_score=10, time_spent_seconds=120,
        )
        LearningActivity.objects.create(
            user=self.user, activity_type='review_completed', module_type='vocabulary',
            duration_seconds=60,
        )

        response = self.client.get('/api/v1/dashboard/overview/')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['mastered_grammar_count'], 1)
        self.assertEqual(response.data['mastered_words_count'], 1)
        self.assertEqual(response.data['learning_time_week_seconds'], 180)
        today = timezone.localdate().isoformat()
        today_activity = next(row for row in response.data['daily_activity'] if row['date'] == today)
        self.assertEqual(today_activity['duration_seconds'], 180)
        self.assertEqual(today_activity['activity_count'], 2)

    def test_activity_idempotency_key_prevents_double_counting(self):
        event_id = uuid.uuid4()
        first, created_first = AnalyticsService.record_completed_activity(
            self.user, 'exercise_completed', 'grammar', 90, event_id
        )
        second, created_second = AnalyticsService.record_completed_activity(
            self.user, 'exercise_completed', 'grammar', 90, event_id
        )

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(LearningActivity.objects.filter(user=self.user).count(), 1)

    def test_skill_progress_uses_saved_sections_and_grammar_completion(self):
        empty = self.client.get('/api/v1/dashboard/overview/').data['skill_progress']
        self.assertIsNone(empty['skills']['speaking']['band'])
        self.assertFalse(empty['skills']['reading']['foundation'])

        for band in (7.0, 5.0):
            MockExamResultModel.objects.create(
                user=self.user, exam_paper_id=f'academic-{band}', exam_title='Academic mock',
                overall_band=band, reading_band=band, total_reading_questions=40, reading_raw_score=30,
                listening_band=5.5, total_listening_questions=10, listening_raw_score=8,
            )
        MockExamResultModel.objects.create(
            user=self.user, exam_paper_id='general-9', exam_title='General Training',
            exam_type='general_training', overall_band=9, reading_band=9,
        )
        topic = GrammarTopicModel.objects.create(id='articles', title='Articles', cefr_level='A1')
        GrammarTopicModel.objects.create(id='pronouns', title='Pronouns', cefr_level='A1')
        GrammarTopicModel.objects.create(
            id='study-tips', title='Study tips', cefr_level='A1', type='general',
        )
        UserGrammarTopicProgress.objects.create(user=self.user, topic=topic, status='completed')

        response = self.client.get('/api/v1/dashboard/overview/')
        progress = response.data['skill_progress']
        self.assertEqual(progress['skills']['reading'], {'band': 7, 'foundation': True})
        self.assertEqual(progress['skills']['listening'], {'band': None, 'foundation': True})
        self.assertEqual(progress['grammar']['A1'], {'completed': 1, 'total': 2})

    def test_recorded_band_is_separate_from_qualitative_practice_and_idempotent(self):
        route = '/api/v1/dashboard/skill-band/'
        PracticeAttempt.objects.create(
            user=self.user, module_type='writing', practice_type='writing', skill='writing',
            score=9, band_score=9,
        )
        self.assertEqual(
            self.client.post(route, {'skill': 'reading', 'band': 8}, format='json').status_code, 400
        )
        self.assertEqual(
            self.client.post(route, {'skill': 'writing', 'band': 6.7}, format='json').status_code, 400
        )
        for _ in range(2):
            result = self.client.post(route, {'skill': 'writing', 'band': 6.5}, format='json')
            self.assertEqual(result.status_code, 200)
            self.assertEqual(
                result.data['skills']['writing'],
                {'band': 6.5, 'foundation': True, 'recorded': True},
            )
        self.assertEqual(PracticeAttempt.objects.filter(user=self.user).count(), 2)

        other = User.objects.create_user(username='other_student', email='other@example.test')
        self.client.force_authenticate(other)
        overview = self.client.get('/api/v1/dashboard/overview/').data
        self.assertIsNone(overview['skill_progress']['skills']['writing']['band'])

    def test_vocabulary_progress_counts_distinct_correct_uses_from_saved_reports(self):
        flashcard = WordBankItem.objects.create(word='learn')
        VocabularyMastery.objects.create(user=self.user, word_item=flashcard, mastery_level=5)

        def save_report(label, *, correct=True, imported=True, kind='vocabulary'):
            ChatGPTPracticeSession.objects.create(
                user=self.user, content=[], prompt='',
                imported_at=timezone.now() if imported else None,
                report={'items': [{
                    'kind': kind, 'label': label, 'usages': [{'is_correct': correct}],
                }]},
            )

        save_report('take part')
        save_report('Take   Part')
        save_report('resilient', correct=False)
        save_report('run', imported=False)
        save_report('relative clauses', kind='grammar')

        progress = self.client.get('/api/v1/dashboard/overview/').data['skill_progress']
        self.assertEqual(progress['vocabulary'], {'learned_words': 1, 'correct_context_answers': 0, 'words_used_correctly': 1})

    def test_practice_submission_idempotency_key_prevents_duplicate_attempts(self):
        event_id = uuid.uuid4()
        first = PracticeAttemptService.log_attempt(
            user=self.user, module_type='reading', score=8, max_score=10,
            time_spent_seconds=120, client_event_id=event_id,
        )
        second = PracticeAttemptService.log_attempt(
            user=self.user, module_type='reading', score=8, max_score=10,
            time_spent_seconds=120, client_event_id=event_id,
        )

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(PracticeAttempt.objects.filter(user=self.user).count(), 1)

    def test_daily_summary_rebuild_is_deterministic(self):
        today = timezone.localdate()
        PracticeAttempt.objects.create(
            user=self.user, module_type='writing', practice_type='writing', skill='writing',
            score=7, max_score=10, time_spent_seconds=120,
        )
        LearningActivity.objects.create(
            user=self.user, activity_type='review_completed', module_type='vocabulary',
            duration_seconds=30,
        )

        first = AnalyticsService.compute_daily_summary(self.user, today)
        second = AnalyticsService.compute_daily_summary(self.user, today)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.total_practice_attempts, 1)
        self.assertEqual(second.total_time_spent_seconds, 150)
        self.assertEqual(second.vocabulary_reviewed_count, 1)
