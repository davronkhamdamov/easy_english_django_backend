import uuid
import datetime
from unittest.mock import patch, MagicMock
from django.test import TestCase
from django.utils import timezone

from django_app.features.identity.models import User, StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.features.analytics.models import LearningEvent, AnalyticsDailySummary
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.vocabulary.models import WordBankItem, VocabularyMastery

from django_app.tasks.ai_tasks import async_synthesize_learning_memory
from django_app.tasks.analytics_tasks import async_aggregate_daily_summary, aggregate_all_daily_summaries
from django_app.tasks.srs_tasks import async_recalculate_due_reviews, maintain_srs_due_queues


class CeleryTasksTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='celeryuser', email='celeryuser@example.com', password='password123')
        self.profile = StudentProfile.objects.create(user=self.user, target_overall_band=7.5, daily_goal_minutes=45)

    @patch('django_app.tasks.ai_tasks.AIEngineClient')
    def test_async_synthesize_learning_memory_execution(self, mock_ai_client_class):
        mock_client_inst = MagicMock()
        mock_synth_res = MagicMock()
        mock_synth_res.to_dict.return_value = {
            'predicted_overall_band': 7.0,
            'skill_mastery_vector': {'reading': 7.5, 'writing': 6.5},
            'retention_rate': 0.90,
            'weak_grammar_topics': ['Conditionals'],
            'vocabulary_gaps': ['Academic Collocations'],
            'critical_weaknesses': [],
            'scheduled_reviews': [],
            'remediation_plan': {'daily_focus': 'Task 2 Essay'},
            'long_term_memory': {'engine': 'Celery Worker'},
            'ai_coach_notes': 'Celery task execution successful.'
        }
        mock_client_inst.synthesize_learning_memory.return_value = mock_synth_res
        mock_ai_client_class.return_value = mock_client_inst

        req_id = "celery-req-101"
        res = async_synthesize_learning_memory.delay(user_id=str(self.user.id), request_id=req_id)

        self.assertEqual(res.result['status'], 'success')
        self.assertEqual(res.result['predicted_overall_band'], 7.0)

        # Verify PostgreSQL database state
        memory = UserLearningMemory.objects.get(user=self.user)
        self.assertEqual(memory.predicted_overall_band, 7.0)
        self.assertEqual(memory.retention_rate, 0.90)

    def test_async_aggregate_daily_summary_idempotency(self):
        today = timezone.now().date()

        PracticeAttempt.objects.create(
            user=self.user,
            module_type='writing',
            practice_type='essay',
            score=80.0,
            max_score=100.0,
            time_spent_seconds=600
        )
        PracticeAttempt.objects.create(
            user=self.user,
            module_type='reading',
            practice_type='passage',
            score=85.0,
            max_score=100.0,
            time_spent_seconds=900
        )
        LearningEvent.objects.create(
            user=self.user,
            event_type='practice_completed',
            module_type='writing'
        )

        # Run aggregation twice to verify idempotency
        res1 = async_aggregate_daily_summary.delay(user_id=str(self.user.id), date_str=today.isoformat())
        res2 = async_aggregate_daily_summary.delay(user_id=str(self.user.id), date_str=today.isoformat())

        self.assertEqual(res1.result['status'], 'success')
        self.assertEqual(res2.result['status'], 'success')

        # Verify single summary record in database
        summaries = AnalyticsDailySummary.objects.filter(user=self.user, date=today)
        self.assertEqual(summaries.count(), 1)

        summary = summaries.first()
        self.assertEqual(summary.total_practice_attempts, 2)
        self.assertEqual(summary.total_time_spent_seconds, 1500)
        self.assertEqual(summary.average_accuracy_rate, 82.5)

    def test_async_recalculate_due_reviews(self):
        word = WordBankItem.objects.create(word='mitigate', cefr_level='C1')
        VocabularyMastery.objects.create(
            user=self.user,
            word_item=word,
            mastery_level=1,
            next_review_at=timezone.now() - timezone.timedelta(hours=5)
        )

        res = async_recalculate_due_reviews.delay(user_id=str(self.user.id))
        self.assertEqual(res.result['status'], 'success')
        self.assertEqual(res.result['due_vocab_count'], 1)

    def test_aggregate_all_daily_summaries_periodic_beat(self):
        today = timezone.now().date()
        PracticeAttempt.objects.create(user=self.user, module_type='grammar', score=8.0, max_score=10.0)

        beat_res = aggregate_all_daily_summaries.delay()
        self.assertEqual(beat_res.result['status'], 'completed')
        self.assertEqual(beat_res.result['active_users_processed'], 1)

    def test_non_retryable_error_raises_exception_without_infinite_retry(self):
        fake_uuid = str(uuid.uuid4())
        with self.assertRaises(ValueError):
            async_synthesize_learning_memory.delay(user_id=fake_uuid)
