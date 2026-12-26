import datetime as dt
import os
import uuid
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.exceptions import ValidationError
from rest_framework.test import APITestCase

from django_app.features.analytics.models import (
    AnalyticsDailySummary,
    LearningActivity,
    LearningEvent,
)
from django_app.features.analytics.services import AnalyticsService
from django_app.features.analytics.skill_progress import (
    RECORDED_BAND_SOURCE,
    skill_progress_for,
    vocabulary_progress_for,
)
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import (
    VocabularyContextAnswer,
    VocabularyMastery,
    WordBankItem,
)
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository
from django_app.tasks.analytics_tasks import (
    aggregate_all_daily_summaries,
    async_aggregate_daily_summary,
)

User = get_user_model()

USER_SCOPED_LABELS = (
    'learningevent',
    'learningactivity',
    'analyticsdailysummary',
    'practiceattempt',
    'mockexamresultmodel',
    'studentprofile',
    'usergrammartopicprogress',
    'vocabularymastery',
    'vocabularycontextanswer',
    'chatgptpracticesession',
)

SEQUENCE_TABLES = (
    'django_app_studentprofile',
    'django_app_vocabularymastery',
    'django_app_usergrammartopicprogress',
    'django_app_vocabularycontextanswer',
)


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-analytics-test-secret')
class GraphAnalyticsTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.username = f'neo4j_analytics_{self.suffix}'
        self.email = f'neo4j-analytics-{self.suffix}@example.invalid'
        self.user_ids = [str(self.user_id)]
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-analytics-test-secret',
        }
        self.user = GraphRepository(User).create(
            id=self.user_id,
            email=self.email,
            username=self.username,
            password='test-only',
        )
        self.profile = GraphRepository(StudentProfile).create(
            user=self.user,
            target_overall_band=7.5,
            daily_goal_minutes=45,
        )
        self.addCleanup(self._cleanup)

    def _register_extra_user(self, prefix='other'):
        user_id = uuid.uuid4()
        email = f'neo4j-analytics-{prefix}-{self.suffix}@example.invalid'
        user = GraphRepository(User).create(
            id=user_id,
            email=email,
            username=f'neo4j_analytics_{prefix}_{self.suffix}',
            password='test-only',
        )
        self.user_ids.append(str(user_id))
        headers = {
            **self.headers,
            'HTTP_X_USER_ID': str(user_id),
            'HTTP_X_USER_EMAIL': email,
        }
        return user, user_id, headers

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_ids = [str(uid) for uid in self.user_ids]
        for label in USER_SCOPED_LABELS:
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id IN $user_ids DETACH DELETE n',
                {'user_ids': user_ids},
            )
        client.query(
            "MATCH (n:Row:T_django_app_grammartopicmodel) "
            "WHERE n.id STARTS WITH 'neo4j-analytics-' DETACH DELETE n"
        )
        client.query(
            "MATCH (n:Row:T_django_app_wordbankitem) "
            "WHERE n.word STARTS WITH 'neo4j_analytics_word_' DETACH DELETE n"
        )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key IN $keys "
            "OR u.email STARTS WITH 'neo4j-analytics-' DETACH DELETE u",
            {'keys': [row_key('django_app_user', [uid]) for uid in user_ids]},
        )
        client.query(
            'MATCH (s:Sequence) WHERE s.table IN $tables DELETE s',
            {'tables': list(SEQUENCE_TABLES)},
        )

    # -- event analytics -----------------------------------------------------

    def test_event_publish_feed_and_missing_type_use_graph(self):
        event_type_a = f'neo4j_analytics_evt_a_{self.suffix}'
        event_type_b = f'neo4j_analytics_evt_b_{self.suffix}'
        published = self.client.post(
            '/api/v1/analytics/publish/',
            {
                'event_type': event_type_a,
                'module_type': 'practice',
                'content_id': 'content-1',
                'payload': {'source': 'graph-test'},
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(published.status_code, 201, published.data)
        self.assertEqual(published.data['event_type'], event_type_a)
        self.assertEqual(published.data['payload'], {'source': 'graph-test'})
        self.assertEqual(str(published.data['user']), str(self.user_id))
        self.assertEqual(published.data['content_id'], 'content-1')
        self.assertFalse(LearningEvent.objects.filter(user_id=self.user_id).exists())
        self.assertTrue(
            GraphRepository(LearningEvent).exists(
                user_id=self.user_id, event_type=event_type_a
            )
        )

        missing = self.client.post('/api/v1/analytics/publish/', {}, format='json', **self.headers)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.data, {'error': 'event_type is required'})

        now = timezone.now()
        base = now - dt.timedelta(hours=2)
        repository = GraphRepository(LearningEvent)
        first = repository.create(
            user=self.user,
            event_type=event_type_a,
            module_type='grammar',
            content_id='e1',
            payload={'n': 1},
        )
        repository.update(first, created_at=base + dt.timedelta(minutes=1))
        second = repository.create(
            user=self.user,
            event_type=event_type_b,
            module_type='reading',
            content_id='e2',
            payload={'n': 2},
        )
        repository.update(second, created_at=base + dt.timedelta(minutes=2))
        third = repository.create(
            user=self.user,
            event_type=event_type_a,
            module_type='writing',
            content_id='e3',
            payload={'n': 3},
        )
        repository.update(third, created_at=base)

        paged = self.client.get('/api/v1/analytics/events/?limit=2&offset=1', **self.headers)
        self.assertEqual(paged.status_code, 200, paged.data)
        self.assertEqual(
            [item['content_id'] for item in paged.data['events']], ['e2', 'e1']
        )

        filtered = self.client.get(
            f'/api/v1/analytics/events/?event_type={event_type_a}', **self.headers
        )
        self.assertEqual(filtered.status_code, 200, filtered.data)
        self.assertEqual(
            [item['content_id'] for item in filtered.data['events']],
            ['content-1', 'e1', 'e3'],
        )
        self.assertTrue(
            all(item['event_type'] == event_type_a for item in filtered.data['events'])
        )

    def test_daily_and_weekly_views_use_graph_summaries(self):
        daily = self.client.get('/api/v1/analytics/daily/?date=2027-06-15', **self.headers)
        self.assertEqual(daily.status_code, 200, daily.data)
        self.assertEqual(daily.data['date'], '2027-06-15')
        self.assertEqual(str(daily.data['user']), str(self.user_id))
        summary_id = daily.data['id']
        self.assertTrue(GraphRepository(AnalyticsDailySummary).exists(id=summary_id))
        self.assertFalse(AnalyticsDailySummary.objects.filter(user_id=self.user_id).exists())

        again = self.client.get('/api/v1/analytics/daily/?date=2027-06-15', **self.headers)
        self.assertEqual(again.data['id'], summary_id)
        self.assertEqual(GraphRepository(AnalyticsDailySummary).count(user_id=self.user_id), 1)

        repository = GraphRepository(AnalyticsDailySummary)
        repository.create(
            user=self.user,
            date=dt.date(2027, 6, 14),
            total_practice_attempts=2,
            total_time_spent_seconds=100,
            average_accuracy_rate=70.0,
            events_count=2,
            vocabulary_reviewed_count=1,
        )
        repository.create(
            user=self.user,
            date=dt.date(2027, 6, 16),
            total_practice_attempts=3,
            total_time_spent_seconds=200,
            average_accuracy_rate=80.0,
            events_count=4,
            vocabulary_reviewed_count=2,
        )
        repository.create(
            user=self.user,
            date=dt.date(2027, 6, 20),
            total_practice_attempts=4,
            total_time_spent_seconds=400,
            average_accuracy_rate=90.0,
            events_count=6,
            vocabulary_reviewed_count=3,
        )
        repository.create(
            user=self.user,
            date=dt.date(2027, 6, 21),
            total_practice_attempts=10,
            total_time_spent_seconds=1000,
            average_accuracy_rate=100.0,
            events_count=10,
            vocabulary_reviewed_count=10,
        )

        weekly = self.client.get(
            '/api/v1/analytics/weekly/?week_start=2027-06-14', **self.headers
        )
        self.assertEqual(weekly.status_code, 200, weekly.data)
        self.assertEqual(weekly.data['total_practice_attempts'], 9)
        self.assertEqual(weekly.data['total_time_spent_seconds'], 700)
        self.assertEqual(weekly.data['average_accuracy_rate'], 60.0)
        self.assertEqual(weekly.data['events_count'], 12)
        self.assertEqual(weekly.data['vocabulary_reviewed_count'], 6)
        self.assertEqual(len(weekly.data['summaries']), 4)
        self.assertEqual(
            {row['date'] for row in weekly.data['summaries']},
            {'2027-06-14', '2027-06-15', '2027-06-16', '2027-06-20'},
        )
        self.assertTrue(
            all(str(row['user']) == str(self.user_id) for row in weekly.data['summaries'])
        )
        self.assertFalse(AnalyticsDailySummary.objects.filter(user_id=self.user_id).exists())

        with patch(
            'django.utils.timezone.now',
            return_value=dt.datetime(2027, 6, 16, 12, 0, tzinfo=dt.timezone.utc),
        ):
            default_weekly = self.client.get('/api/v1/analytics/weekly/', **self.headers)
        self.assertEqual(default_weekly.status_code, 200, default_weekly.data)
        self.assertEqual(default_weekly.data['total_practice_attempts'], 9)
        self.assertEqual(default_weekly.data['total_time_spent_seconds'], 700)

    # -- dashboard overview --------------------------------------------------

    def test_overview_uses_graph_mastery_weekly_time_and_timezone_activity(self):
        fixed_now = dt.datetime(2027, 6, 15, 23, 30, tzinfo=dt.timezone.utc)
        before = skill_progress_for(self.user)['grammar']

        topic = GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-a',
            type='grammar',
            title='Articles',
            cefr_level='A1',
        )
        GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-b',
            type='grammar',
            title='Pronouns',
            cefr_level='A1',
        )
        GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-c',
            type='general',
            title='Study tips',
            cefr_level='A1',
        )
        GraphRepository(UserGrammarTopicProgress).create(
            user=self.user, topic=topic, status='completed', mastery_percentage=95
        )
        word = GraphRepository(WordBankItem).create(
            word=f'neo4j_analytics_word_{self.suffix}',
            cefr_level='C1',
            meanings=[],
        )
        GraphRepository(VocabularyMastery).create(
            user=self.user, word_item=word, mastery_level=4
        )

        attempt = GraphRepository(PracticeAttempt).create(
            user=self.user,
            module_type='reading',
            practice_type='reading',
            skill='reading',
            score=8,
            max_score=10,
            accuracy_rate=80.0,
            band_score=8.0,
            time_spent_seconds=120,
        )
        GraphRepository(PracticeAttempt).update(
            attempt, created_at=dt.datetime(2027, 6, 15, 23, 30, tzinfo=dt.timezone.utc)
        )
        GraphRepository(LearningActivity).create(
            user=self.user,
            activity_type='review_completed',
            module_type='vocabulary',
            duration_seconds=60,
            occurred_at=dt.datetime(2027, 6, 15, 10, 0, tzinfo=dt.timezone.utc),
        )
        GraphRepository(LearningActivity).create(
            user=self.user,
            activity_type='exercise_completed',
            module_type='grammar',
            duration_seconds=15,
            occurred_at=dt.datetime(2026, 12, 31, 18, 0, tzinfo=dt.timezone.utc),
        )

        recent_mock = GraphRepository(MockExamResultModel).create(
            user=self.user,
            exam_paper_id=f'neo4j-analytics-paper-{self.suffix}-recent',
            exam_title='Academic mock',
            exam_type='academic',
            overall_band=7.5,
            reading_band=8.0,
            listening_band=7.0,
            writing_band=6.5,
            speaking_band=7.0,
            reading_raw_score=35,
            listening_raw_score=33,
            total_reading_questions=40,
            total_listening_questions=40,
            time_taken_seconds=40,
        )
        GraphRepository(MockExamResultModel).update(
            recent_mock, created_at=dt.datetime(2027, 6, 10, 12, 0, tzinfo=dt.timezone.utc)
        )
        old_mock = GraphRepository(MockExamResultModel).create(
            user=self.user,
            exam_paper_id=f'neo4j-analytics-paper-{self.suffix}-old',
            exam_title='General Training',
            exam_type='general_training',
            overall_band=5.0,
            reading_band=5.0,
            listening_band=5.0,
            writing_band=5.0,
            speaking_band=5.0,
            reading_raw_score=0,
            listening_raw_score=0,
            total_reading_questions=40,
            total_listening_questions=40,
            time_taken_seconds=30,
        )
        GraphRepository(MockExamResultModel).update(
            old_mock, created_at=dt.datetime(2026, 12, 31, 23, 0, tzinfo=dt.timezone.utc)
        )

        with patch('django.utils.timezone.now', return_value=fixed_now):
            response = self.client.get(
                '/api/v1/dashboard/overview/?timezone_offset_minutes=300', **self.headers
            )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['predicted_overall_band'], 7.5)
        self.assertEqual(response.data['target_band'], 7.5)
        self.assertEqual(response.data['daily_goal_minutes'], 45)
        self.assertEqual(response.data['mastered_words_count'], 1)
        self.assertEqual(response.data['mastered_grammar_count'], 1)
        self.assertEqual(response.data['learning_time_week_seconds'], 180)
        self.assertEqual(response.data['activity_year'], 2027)
        self.assertEqual(
            response.data['daily_activity'],
            [
                {'date': '2027-01-01', 'duration_seconds': 30, 'activity_count': 1},
                {'date': '2027-06-10', 'duration_seconds': 40, 'activity_count': 1},
                {'date': '2027-06-15', 'duration_seconds': 60, 'activity_count': 1},
                {'date': '2027-06-16', 'duration_seconds': 120, 'activity_count': 1},
            ],
        )
        self.assertEqual(
            response.data['skill_pyramid'],
            {'reading': 8.0, 'listening': 7.0, 'writing': 6.5, 'speaking': 7.0},
        )
        progress = response.data['skill_progress']
        self.assertEqual(progress['skills']['reading'], {'band': 8.0, 'foundation': True})
        self.assertEqual(progress['skills']['listening'], {'band': 7.0, 'foundation': True})
        self.assertEqual(progress['skills']['writing'], {'band': 6.5, 'foundation': True})
        self.assertEqual(progress['skills']['speaking'], {'band': 7.0, 'foundation': True})
        before_a1 = before.get('A1', {'completed': 0, 'total': 0})
        self.assertEqual(
            progress['grammar']['A1'],
            {'completed': before_a1['completed'] + 1, 'total': before_a1['total'] + 2},
        )
        self.assertEqual(
            progress['vocabulary'],
            {'learned_words': 1, 'correct_context_answers': 0, 'words_used_correctly': 0},
        )
        self.assertFalse(StudentProfile.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(AnalyticsDailySummary.objects.filter(user_id=self.user_id).exists())

    def test_overview_rejects_invalid_timezone_offsets(self):
        for value, expected in (('not-a-number', 'Must be an integer offset in minutes.'),
                                ('900', 'Must be between -840 and 840.'),
                                ('-900', 'Must be between -840 and 840.')):
            with self.subTest(value=value):
                response = self.client.get(
                    f'/api/v1/dashboard/overview/?timezone_offset_minutes={value}',
                    **self.headers,
                )
                self.assertEqual(response.status_code, 400, response.data)
                self.assertEqual(response.data['timezone_offset_minutes'], expected)

    def test_skill_progress_uses_graph_mock_sections_and_grammar_completion(self):
        before = skill_progress_for(self.user)['grammar']
        for band in (7.0, 5.0):
            GraphRepository(MockExamResultModel).create(
                user=self.user,
                exam_paper_id=f'neo4j-analytics-paper-{self.suffix}-{band}',
                exam_title='Academic mock',
                overall_band=band,
                reading_band=band,
                total_reading_questions=40,
                reading_raw_score=30,
                listening_band=5.5,
                total_listening_questions=10,
                listening_raw_score=8,
            )
        GraphRepository(MockExamResultModel).create(
            user=self.user,
            exam_paper_id=f'neo4j-analytics-paper-{self.suffix}-general',
            exam_title='General Training',
            exam_type='general_training',
            overall_band=9,
            reading_band=9,
            reading_raw_score=35,
            total_reading_questions=40,
        )
        topic = GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-articles',
            type='grammar',
            title='Articles',
            cefr_level='A1',
        )
        GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-pronouns',
            type='grammar',
            title='Pronouns',
            cefr_level='A1',
        )
        GraphRepository(GrammarTopicModel).create(
            id=f'neo4j-analytics-grammar-{self.suffix}-tips',
            type='general',
            title='Study tips',
            cefr_level='A1',
        )
        GraphRepository(UserGrammarTopicProgress).create(
            user=self.user, topic=topic, status='completed'
        )

        response = self.client.get('/api/v1/dashboard/overview/', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        progress = response.data['skill_progress']
        self.assertEqual(progress['skills']['reading'], {'band': 7.0, 'foundation': True})
        self.assertEqual(progress['skills']['listening'], {'band': None, 'foundation': True})
        self.assertEqual(progress['skills']['writing'], {'band': None, 'foundation': False})
        self.assertEqual(progress['skills']['speaking'], {'band': None, 'foundation': False})
        before_a1 = before.get('A1', {'completed': 0, 'total': 0})
        self.assertEqual(
            progress['grammar']['A1'],
            {'completed': before_a1['completed'] + 1, 'total': before_a1['total'] + 2},
        )

    # -- skill bands ---------------------------------------------------------

    def test_recorded_band_is_separate_and_idempotent_in_graph(self):
        GraphRepository(PracticeAttempt).create(
            user=self.user,
            module_type='writing',
            practice_type='writing',
            skill='writing',
            score=9,
            max_score=10,
            accuracy_rate=90.0,
            band_score=9.0,
        )
        route = '/api/v1/dashboard/skill-band/'
        bad_skill = self.client.post(
            route, {'skill': 'reading', 'band': 8}, format='json', **self.headers
        )
        self.assertEqual(bad_skill.status_code, 400)
        bad_band = self.client.post(
            route, {'skill': 'writing', 'band': 6.7}, format='json', **self.headers
        )
        self.assertEqual(bad_band.status_code, 400)

        for _ in range(2):
            result = self.client.post(
                route, {'skill': 'writing', 'band': 6.5}, format='json', **self.headers
            )
            self.assertEqual(result.status_code, 200, result.data)
            self.assertEqual(
                result.data['skills']['writing'],
                {'band': 6.5, 'foundation': True, 'recorded': True},
            )
        self.assertEqual(GraphRepository(PracticeAttempt).count(user_id=self.user_id), 2)
        self.assertFalse(PracticeAttempt.objects.filter(user_id=self.user_id).exists())

        event_id = uuid.uuid5(
            uuid.NAMESPACE_URL, 'easy-english/recorded-band/writing/6.5'
        )
        recorded = GraphRepository(PracticeAttempt).first(
            user=self.user, client_event_id=event_id
        )
        self.assertIsNotNone(recorded)
        self.assertEqual(recorded.metadata, {'source': RECORDED_BAND_SOURCE})
        self.assertEqual(recorded.module_type, 'writing')
        self.assertEqual(recorded.practice_type, 'writing')
        self.assertEqual(recorded.skill, 'writing')
        self.assertAlmostEqual(recorded.accuracy_rate, 72.22, places=2)
        self.assertEqual(
            GraphRepository(LearningEvent).count(
                user_id=self.user_id, event_type='practice_completed'
            ),
            1,
        )
        profile_row = GraphRepository(StudentProfile).get_by_pk(self.profile.pk)
        self.assertEqual(profile_row.last_active_date, timezone.now().date())

        _, _, other_headers = self._register_extra_user()
        other_overview = self.client.get(
            '/api/v1/dashboard/overview/', **other_headers
        )
        self.assertEqual(other_overview.status_code, 200, other_overview.data)
        self.assertIsNone(
            other_overview.data['skill_progress']['skills']['writing']['band']
        )

    def test_vocabulary_progress_counts_distinct_correct_uses_from_graph_reports(self):
        flashcard = GraphRepository(WordBankItem).create(
            word=f'neo4j_analytics_word_{self.suffix}',
            cefr_level='C1',
            meanings=[],
        )
        GraphRepository(VocabularyMastery).create(
            user=self.user, word_item=flashcard, mastery_level=5
        )
        GraphRepository(VocabularyContextAnswer).create(
            user=self.user, question_id=uuid.uuid4()
        )

        def save_report(label, *, correct=True, imported=True, kind='vocabulary'):
            GraphRepository(ChatGPTPracticeSession).create(
                user=self.user,
                content=[],
                prompt='',
                imported_at=timezone.now() if imported else None,
                report={
                    'items': [
                        {
                            'kind': kind,
                            'label': label,
                            'usages': [{'is_correct': correct}],
                        }
                    ]
                },
            )

        save_report('take part')
        save_report('Take   Part')
        save_report('resilient', correct=False)
        save_report('run', imported=False)
        save_report('relative clauses', kind='grammar')

        progress = vocabulary_progress_for(self.user)
        self.assertEqual(
            progress,
            {'learned_words': 1, 'correct_context_answers': 1, 'words_used_correctly': 1},
        )
        response = self.client.get('/api/v1/dashboard/overview/', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['skill_progress']['vocabulary'], progress)
        self.assertFalse(ChatGPTPracticeSession.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(VocabularyMastery.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(VocabularyContextAnswer.objects.filter(user_id=self.user_id).exists())

    # -- activity and summaries ----------------------------------------------

    def test_record_completed_activity_is_idempotent_and_queues_summary(self):
        fixed_now = dt.datetime(2027, 6, 15, 12, 0, tzinfo=dt.timezone.utc)
        event_id = uuid.uuid4()
        task = MagicMock()
        with patch('django_app.tasks.analytics_tasks.async_aggregate_daily_summary', task):
            with patch('django.utils.timezone.now', return_value=fixed_now):
                with self.captureOnCommitCallbacks(execute=True):
                    first, created_first = AnalyticsService.record_completed_activity(
                        self.user, 'exercise_completed', 'grammar', 90, event_id
                    )
                    second, created_second = AnalyticsService.record_completed_activity(
                        self.user, 'exercise_completed', 'grammar', 90, event_id
                    )

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.activity_type, 'exercise_completed')
        self.assertEqual(first.module_type, 'grammar')
        self.assertEqual(first.duration_seconds, 90)
        self.assertEqual(GraphRepository(LearningActivity).count(user_id=self.user_id), 1)
        self.assertFalse(LearningActivity.objects.filter(user_id=self.user_id).exists())
        task.delay.assert_called_once_with(
            user_id=str(self.user_id), date_str='2027-06-15'
        )

        with self.assertRaises(ValidationError) as bad_id:
            AnalyticsService.record_completed_activity(
                self.user, 'exercise_completed', 'grammar', 10, 'not-a-uuid'
            )
        self.assertIn('Idempotency-Key', bad_id.exception.detail)
        with self.assertRaises(ValidationError) as bad_duration:
            AnalyticsService.record_completed_activity(
                self.user, 'exercise_completed', 'grammar', 'not-a-number'
            )
        self.assertIn('time_spent_seconds', bad_duration.exception.detail)
        with self.assertRaises(ValidationError) as too_long:
            AnalyticsService.record_completed_activity(
                self.user, 'exercise_completed', 'grammar', 86401
            )
        self.assertIn('time_spent_seconds', too_long.exception.detail)
        self.assertEqual(GraphRepository(LearningActivity).count(user_id=self.user_id), 1)

    def test_compute_daily_summary_is_deterministic_from_graph_rows(self):
        fixed_now = dt.datetime(2027, 6, 15, 12, 0, tzinfo=dt.timezone.utc)
        with patch('django.utils.timezone.now', return_value=fixed_now):
            GraphRepository(PracticeAttempt).create(
                user=self.user,
                module_type='writing',
                practice_type='writing',
                skill='writing',
                score=7,
                max_score=10,
                accuracy_rate=70.0,
                band_score=7.0,
                time_spent_seconds=120,
            )
            previous_day = GraphRepository(PracticeAttempt).create(
                user=self.user,
                module_type='reading',
                practice_type='reading',
                skill='reading',
                score=8,
                max_score=10,
                accuracy_rate=80.0,
                band_score=8.0,
                time_spent_seconds=500,
            )
            GraphRepository(PracticeAttempt).update(
                previous_day,
                created_at=dt.datetime(2027, 6, 14, 12, 0, tzinfo=dt.timezone.utc),
            )
            GraphRepository(LearningActivity).create(
                user=self.user,
                activity_type='review_completed',
                module_type='vocabulary',
                duration_seconds=30,
                occurred_at=fixed_now,
            )
            GraphRepository(LearningActivity).create(
                user=self.user,
                activity_type='exercise_completed',
                module_type='grammar',
                duration_seconds=15,
                occurred_at=fixed_now,
            )
            GraphRepository(MockExamResultModel).create(
                user=self.user,
                exam_paper_id=f'neo4j-analytics-paper-{self.suffix}',
                exam_title='Academic mock',
                overall_band=6.5,
                time_taken_seconds=60,
            )
            first = AnalyticsService.compute_daily_summary(self.user, fixed_now.date())
            second = AnalyticsService.compute_daily_summary(self.user, fixed_now.date())

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(second.total_practice_attempts, 1)
        self.assertEqual(second.total_time_spent_seconds, 120 + 30 + 15 + 60)
        self.assertEqual(second.average_accuracy_rate, 70.0)
        self.assertEqual(second.best_band_score, 7.0)
        self.assertEqual(second.modules_practiced, ['writing'])
        self.assertEqual(second.skills_practiced, ['writing'])
        self.assertEqual(second.events_count, 1 + 2 + 1)
        self.assertEqual(second.vocabulary_reviewed_count, 1)
        self.assertEqual(GraphRepository(AnalyticsDailySummary).count(user_id=self.user_id), 1)
        self.assertFalse(AnalyticsDailySummary.objects.filter(user_id=self.user_id).exists())
        stored = GraphRepository(AnalyticsDailySummary).first(
            user=self.user, date=fixed_now.date()
        )
        self.assertEqual(stored.pk, first.pk)
        self.assertEqual(stored.total_time_spent_seconds, 225)
        self.assertEqual(stored.total_practice_attempts, 1)

    # -- Celery tasks --------------------------------------------------------

    def test_async_aggregate_daily_summary_task_uses_graph(self):
        fixed_now = dt.datetime(2027, 6, 15, 12, 0, tzinfo=dt.timezone.utc)
        with patch('django.utils.timezone.now', return_value=fixed_now):
            GraphRepository(PracticeAttempt).create(
                user=self.user,
                module_type='writing',
                practice_type='writing',
                skill='writing',
                score=80.0,
                max_score=100.0,
                accuracy_rate=80.0,
                band_score=7.0,
                time_spent_seconds=600,
            )
            GraphRepository(PracticeAttempt).create(
                user=self.user,
                module_type='reading',
                practice_type='reading',
                skill='reading',
                score=85.0,
                max_score=100.0,
                accuracy_rate=85.0,
                band_score=7.5,
                time_spent_seconds=900,
            )
            res1 = async_aggregate_daily_summary.delay(
                user_id=str(self.user_id),
                date_str=fixed_now.date().isoformat(),
                request_id='neo4j-analytics-req',
            )
            res2 = async_aggregate_daily_summary.delay(
                user_id=str(self.user_id),
                date_str=fixed_now.date().isoformat(),
                request_id='neo4j-analytics-req',
            )

        self.assertEqual(res1.result['status'], 'success')
        self.assertEqual(res2.result['status'], 'success')
        self.assertEqual(res1.result['user_id'], str(self.user_id))
        self.assertEqual(res1.result['date'], '2027-06-15')
        self.assertEqual(res1.result['total_attempts'], 2)
        self.assertEqual(res1.result['average_accuracy'], 82.5)
        self.assertEqual(res1.result['request_id'], 'neo4j-analytics-req')
        self.assertEqual(GraphRepository(AnalyticsDailySummary).count(user_id=self.user_id), 1)
        self.assertFalse(AnalyticsDailySummary.objects.filter(user_id=self.user_id).exists())
        summary = GraphRepository(AnalyticsDailySummary).first(
            user=self.user, date=fixed_now.date()
        )
        self.assertEqual(summary.total_practice_attempts, 2)
        self.assertEqual(summary.total_time_spent_seconds, 1500)
        self.assertEqual(summary.average_accuracy_rate, 82.5)
        self.assertEqual(summary.events_count, 2)
        self.assertEqual(summary.summary_data['aggregation_engine'], 'Celery Analytics Worker')
        self.assertTrue(summary.summary_data['updated_at'])

        with self.assertRaises(ValueError):
            async_aggregate_daily_summary.delay(
                user_id=str(uuid.uuid4()), date_str='2027-06-15'
            )

    def test_aggregate_all_daily_summaries_discovers_graph_active_users(self):
        fixed_now = dt.datetime(2027, 6, 15, 12, 0, tzinfo=dt.timezone.utc)
        activity_user, activity_user_id, _ = self._register_extra_user('activity')
        mock_user, mock_user_id, _ = self._register_extra_user('mock')
        with patch('django.utils.timezone.now', return_value=fixed_now):
            GraphRepository(PracticeAttempt).create(
                user=self.user,
                module_type='writing',
                practice_type='writing',
                skill='writing',
                score=7,
                max_score=10,
                accuracy_rate=70.0,
                time_spent_seconds=60,
            )
            GraphRepository(LearningActivity).create(
                user=activity_user,
                activity_type='review_completed',
                module_type='vocabulary',
                duration_seconds=30,
                occurred_at=fixed_now,
            )
            GraphRepository(MockExamResultModel).create(
                user=mock_user,
                exam_paper_id=f'neo4j-analytics-paper-{self.suffix}-beat',
                exam_title='Academic mock',
                overall_band=6.5,
                time_taken_seconds=40,
            )
            downstream = MagicMock()
            with patch(
                'django_app.tasks.analytics_tasks.async_aggregate_daily_summary',
                downstream,
            ):
                result = aggregate_all_daily_summaries.delay()

        self.assertEqual(result.result['status'], 'completed')
        self.assertEqual(result.result['date'], '2027-06-15')
        calls = downstream.delay.call_args_list
        self.assertEqual(result.result['active_users_processed'], len(calls))
        self.assertGreaterEqual(len(calls), 3)
        called_user_ids = {call.kwargs['user_id'] for call in calls}
        self.assertTrue(
            {
                str(self.user_id),
                str(activity_user_id),
                str(mock_user_id),
            }.issubset(called_user_ids)
        )
        for call in calls:
            self.assertEqual(call.kwargs['date_str'], '2027-06-15')
