import calendar
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone as dt_timezone
from threading import Barrier
from unittest import skipUnless
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.assessment.models import (
    MockExamPaperModel,
    MockExamQuestionModel,
    MockExamResultModel,
    MockExamSectionModel,
)
from django_app.features.daily_quest import store
from django_app.features.daily_quest.models import (
    DailyQuestRecord,
    DailyQuestSchedule,
    UserStreak,
)
from django_app.features.daily_quest.services import DailyQuestService
from django_app.features.identity.models import StudentProfile, User
from django_app.features.practice.models import PracticeAttempt, PracticeContent
from django_app.features.reading.models import ReadingLessonModel
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-daily-quest-test-secret')
class GraphDailyQuestTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')

        self.graph = get_graph_client()
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.username = 'neo4j_dailyquest_' + self.suffix
        self.email = f'neo4j-dailyquest-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'admin',
            'HTTP_X_GATEWAY_SECRET': 'graph-daily-quest-test-secret',
        }

        # Unique far-future days keep cleanups away from imported snapshot rows.
        offset = int(self.suffix[:6], 16)
        year = 2100 + (offset % 500)
        month = 1 + ((offset // 500) % 12)
        day_even = 2 + 2 * ((offset // 6000) % 9)
        self.year = year
        self.month = month
        self.day_even = date(year, month, day_even)
        self.day_odd = self.day_even + timedelta(days=1)
        self.days = [self.day_even + timedelta(days=i) for i in range(5)]

        self.keys = set()
        for target_date in self.days:
            self.keys.add(row_key('django_app_dailyquestschedule', [target_date.isoformat()]))
            for quest_type in ('reading', 'listening'):
                self.keys.add(
                    row_key(
                        'django_app_practicecontent',
                        [f'quest_{target_date.isoformat()}_{quest_type}'],
                    )
                )
        self.user_key = row_key('django_app_user', [str(self.user_id)])
        self.keys.add(self.user_key)
        self.addCleanup(self._cleanup_graph)

        GraphRepository(User).create(
            id=self.user_id,
            username=self.username,
            email=self.email,
            password='',
            first_name='Neo4j',
            last_name='DailyQuest',
        )
        self.user = GraphRepository(User).get_by_pk(self.user_id)

    # -- helpers ---------------------------------------------------------

    def _cleanup_graph(self):
        if not graph_backend_enabled():
            return
        self.graph.query(
            "MATCH (n:Row) WHERE n._key IN $keys "
            "OR n.user_id = $user_id "
            "OR n.username STARTS WITH 'neo4j_dailyquest_' "
            "OR n.email STARTS WITH 'neo4j-dailyquest-' "
            "OR n.id STARTS WITH 'neo4j-dailyquest-' "
            "OR n.id STARTS WITH 'neo4j_dailyquest_' "
            "DETACH DELETE n",
            {'keys': list(self.keys), 'user_id': str(self.user_id)},
        )
        self.graph.query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_userstreak', 'django_app_studentprofile'] DELETE s"
        )

    def _save_submission(
        self,
        day,
        skill,
        paper_id='test-paper',
        raw_score=1,
        questions=None,
    ):
        questions = questions or [{'id': 'q1', 'skill': skill}]
        repository = GraphRepository(MockExamResultModel)
        result = repository.create(
            user_id=self.user_id,
            exam_paper_id=paper_id,
            exam_title='Neo4j daily quest test',
            overall_band=0,
            all_questions=questions,
            user_answers={question['id']: 'answer' for question in questions},
            reading_raw_score=raw_score if skill == 'reading' else 0,
            listening_raw_score=raw_score if skill == 'listening' else 0,
        )
        repository.update(
            result,
            created_at=datetime.combine(day, time(12), tzinfo=dt_timezone.utc),
        )
        return result

    def _create_schedule(self, target_date, **fields):
        fields.setdefault('title', 'Neo4j scheduled quest')
        return GraphRepository(DailyQuestSchedule).create(date=target_date, **fields)

    # -- service tests ---------------------------------------------------

    def test_concurrent_quest_creation_returns_one_record(self):
        start = Barrier(6)

        def get_quest(index):
            start.wait(timeout=10)
            return store.get_or_create_quest(self.user, self.day_even, {'title': f'Quest {index}'})

        with ThreadPoolExecutor(max_workers=start.parties) as executor:
            results = list(executor.map(get_quest, range(start.parties)))

        repository = GraphRepository(DailyQuestRecord)
        quest = repository.get(user_id=self.user_id, date=self.day_even)
        self.assertEqual(sum(created for _, created in results), 1)
        self.assertEqual({item.pk for item, _ in results}, {quest.pk})
        self.assertEqual({item.title for item, _ in results}, {quest.title})

    def test_quest_creation_reuses_preexisting_record(self):
        existing = GraphRepository(DailyQuestRecord).create(
            user_id=self.user_id, date=self.day_even, title='Existing quest', is_completed=True,
        )

        quest, created = store.get_or_create_quest(self.user, self.day_even, {'title': 'New quest'})

        self.assertFalse(created)
        self.assertEqual(quest.pk, existing.pk)
        self.assertEqual(quest.title, 'Existing quest')
        self.assertTrue(quest.is_completed)

    def test_service_alternation_completion_and_streak_use_graph(self):
        even = DailyQuestService.get_or_create_daily_quest(self.user, target_date=self.day_even)
        self.assertEqual(even['quest']['quest_type'], 'listening')
        self.assertEqual(even['quest']['title'], '1 Listening Test')
        self.assertFalse(even['quest']['is_completed'])

        odd = DailyQuestService.get_or_create_daily_quest(self.user, target_date=self.day_odd)
        self.assertEqual(odd['quest']['quest_type'], 'reading')
        self.assertEqual(odd['quest']['title'], '1 Reading Test')
        self.assertEqual(len(odd['streak']['weekly_breakdown']), 7)
        self.assertEqual(
            [item['day'] for item in odd['streak']['weekly_breakdown']],
            ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
        )

        self._save_submission(self.day_even, 'listening')
        first = DailyQuestService.complete_daily_quest(self.user, target_date=self.day_even)
        self.assertTrue(first['quest']['is_completed'])
        self.assertEqual(first['streak']['streak_count'], 1)
        self.assertTrue(first['streak']['is_active_today'])
        self.assertEqual(first['quest']['paper_id'], f'daily-quest-{self.day_even.isoformat()}')

        # Completing twice does not double count or change completed_at.
        again = DailyQuestService.complete_daily_quest(self.user, target_date=self.day_even)
        self.assertEqual(again['quest']['completed_at'], first['quest']['completed_at'])
        self.assertEqual(again['streak']['streak_count'], 1)

        self._save_submission(self.day_odd, 'reading')
        second = DailyQuestService.complete_daily_quest(self.user, target_date=self.day_odd)
        self.assertTrue(second['quest']['is_completed'])
        self.assertEqual(second['streak']['streak_count'], 2)
        self.assertEqual(second['streak']['longest_streak'], 2)

        records = GraphRepository(DailyQuestRecord).filter(user_id=self.user_id)
        self.assertEqual(len(records), 2)
        self.assertEqual(GraphRepository(UserStreak).count(user_id=self.user_id), 1)
        profile = GraphRepository(StudentProfile).get(user_id=self.user_id)
        self.assertEqual(profile.last_active_date, self.day_odd)
        self.assertEqual(
            GraphRepository(UserStreak).first(user_id=self.user_id).last_active_date,
            self.day_odd,
        )

        # Nothing leaked into the relational database.
        self.assertFalse(DailyQuestRecord.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(UserStreak.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(StudentProfile.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())

        # A long gap resets the current streak but keeps the longest value.
        stale = DailyQuestService.get_or_sync_streak(
            self.user,
            self.day_odd + timedelta(days=10),
        )
        self.assertEqual(stale['streak_count'], 0)
        self.assertEqual(stale['longest_streak'], 2)
        self.assertEqual(
            GraphRepository(UserStreak).first(user_id=self.user_id).current_streak,
            0,
        )

    def test_completion_threshold_wrong_skill_and_custom_paper_in_graph(self):
        day = self.day_even
        self._create_schedule(
            day,
            quest_type='reading',
            title='Assigned custom test',
            target_id='assigned',
        )
        self.assertEqual(
            DailyQuestService.get_or_create_daily_quest(self.user, day)['quest']['quest_type'],
            'reading',
        )

        # A schedule with a target only accepts the daily-quest paper id.
        self._save_submission(day, 'reading', paper_id='other')
        self._save_submission(day - timedelta(days=1), 'reading', paper_id=f'daily-quest-{day}')
        self.assertFalse(
            DailyQuestService.complete_daily_quest(self.user, day)['quest']['is_completed']
        )

        # Correct paper but wrong assigned skill does not pass.
        self._save_submission(day, 'listening', paper_id=f'daily-quest-{day}')
        self.assertFalse(
            DailyQuestService.complete_daily_quest(self.user, day)['quest']['is_completed']
        )

        paper_id = f'daily-quest-{day.isoformat()}'
        reading_questions = [{'id': f'q{i}', 'skill': 'reading'} for i in range(4)]
        # Exactly 50% does not pass.
        self._save_submission(day, 'reading', paper_id=paper_id, raw_score=2, questions=reading_questions)
        self.assertFalse(
            DailyQuestService.complete_daily_quest(self.user, day)['quest']['is_completed']
        )

        # More than half correct passes, even with unanswered questions in the denominator.
        self._save_submission(day, 'reading', paper_id=paper_id, raw_score=3, questions=reading_questions)
        result = DailyQuestService.get_or_create_daily_quest(self.user, day)
        self.assertTrue(result['quest']['is_completed'])
        self.assertEqual(result['streak']['streak_count'], 1)
        self.assertEqual(
            GraphRepository(DailyQuestRecord).first(user_id=self.user_id, date=day).is_completed,
            True,
        )

        # A custom schedule without a target or questions accepts any graded submission.
        simple_day = self.day_odd
        self._create_schedule(
            simple_day,
            quest_type='reading',
            title='Custom simple',
            target_id='',
            questions=[],
        )
        self._save_submission(simple_day, 'reading', paper_id='other')
        self.assertTrue(
            DailyQuestService.complete_daily_quest(self.user, simple_day)['quest']['is_completed']
        )

    def test_weekly_breakdown_reads_graph_attempts_and_freeze_endpoint(self):
        attempt = GraphRepository(PracticeAttempt).create(
            user_id=self.user_id,
            module_type='reading',
            practice_type='reading',
            skill='reading',
            score=1,
            max_score=1,
        )
        GraphRepository(PracticeAttempt).update(
            attempt,
            created_at=datetime.combine(self.day_even, time(9), tzinfo=dt_timezone.utc),
        )

        info = DailyQuestService.get_or_sync_streak(self.user, self.day_even)
        self.assertTrue(info['is_active_today'])
        self.assertEqual(info['weekly_active_days_count'], 1)
        self.assertEqual(
            [day['date'] for day in info['weekly_breakdown'] if day['is_active']],
            [self.day_even.isoformat()],
        )
        self.assertFalse(PracticeAttempt.objects.filter(user_id=self.user_id).exists())

        frozen = self.client.post('/api/v1/daily-quest/freeze/', **self.headers)
        self.assertEqual(frozen.status_code, 200, frozen.data)
        self.assertEqual(frozen.data['status'], 'frozen')
        self.assertEqual(frozen.data['streak']['streak_freeze_count'], 0)
        self.assertFalse(frozen.data['streak']['streak_freeze_available'])
        today = timezone.localdate()
        self.assertEqual(
            [day['date'] for day in frozen.data['streak']['weekly_breakdown'] if day['is_frozen']],
            [today.isoformat()],
        )

        exhausted = self.client.post('/api/v1/daily-quest/freeze/', **self.headers)
        self.assertEqual(exhausted.status_code, 400, exhausted.data)
        self.assertEqual(exhausted.data['status'], 'failed')
        streak = GraphRepository(UserStreak).first(user_id=self.user_id)
        self.assertEqual(streak.streak_freeze_count, 0)
        self.assertEqual(streak.last_freeze_date, today)

    # -- admin endpoints -------------------------------------------------

    def test_admin_schedule_calendar_day_and_save_to_library_use_graph(self):
        # Pending quest record exists before the schedule overrides it.
        before = DailyQuestService.get_or_create_daily_quest(self.user, self.day_even)
        self.assertEqual(before['quest']['quest_type'], 'listening')  # even day default

        questions = [{
            'prompt': 'Choose one',
            'type': 'multiple_choice',
            'options': ['One', 'Two'],
            'correctAnswer': 'A',
        }]
        payload_day = self.day_even.isoformat()
        created = self.client.post(
            '/api/v1/daily-quest/schedule/',
            {
                'date': payload_day,
                'quest_type': 'reading',
                'title': 'Neo4j Curated Reading',
                'subtitle': 'Passage 1',
                'difficulty': 'band_7_plus',
                'duration_mins': 20,
                'passage_text': 'Graph passage',
                'questions': questions,
                'save_to_library': True,
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(created.status_code, 200, created.data)
        self.assertEqual(created.data['status'], 'scheduled')
        self.assertTrue(created.data['created'])
        content_id = f'quest_{payload_day}_reading'
        self.assertEqual(created.data['schedule']['target_id'], content_id)

        content = GraphRepository(PracticeContent).get_by_pk(content_id)
        self.assertTrue(content.is_published)
        self.assertEqual(content.module, 'reading')
        self.assertEqual(content.payload['passage_text'], 'Graph passage')
        self.assertFalse(PracticeContent.objects.filter(id=content_id).exists())

        record = GraphRepository(DailyQuestRecord).first(user_id=self.user_id, date=self.day_even)
        self.assertEqual(record.quest_type, 'reading')
        self.assertEqual(record.title, 'Neo4j Curated Reading')
        self.assertEqual(record.target_id, content_id)

        updated = self.client.post(
            '/api/v1/daily-quest/schedule/',
            {
                'date': payload_day,
                'quest_type': 'reading',
                'title': 'Updated Reading',
                'target_id': content_id,
                'passage_text': 'Updated passage',
                'questions': questions,
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertFalse(updated.data['created'])
        self.assertEqual(updated.data['schedule']['title'], 'Updated Reading')
        self.assertFalse(DailyQuestSchedule.objects.filter(date=self.day_even).exists())
        self.assertEqual(GraphRepository(DailyQuestSchedule).count(date=self.day_even), 1)

        # A second date verifies pending-record sync and schedule deletion reset.
        odd_payload = self.day_odd.isoformat()
        pending = DailyQuestService.get_or_create_daily_quest(self.user, self.day_odd)
        self.assertEqual(pending['quest']['quest_type'], 'reading')  # odd day default
        odd_schedule = self.client.post(
            '/api/v1/daily-quest/schedule/',
            {
                'date': odd_payload,
                'quest_type': 'listening',
                'title': 'Odd Listening',
                'audio_url': 'https://example.invalid/audio.mp3',
                'questions': [{
                    'prompt': 'Q',
                    'type': 'multiple_choice',
                    'options': ['A'],
                    'correctAnswer': 'A',
                }],
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(odd_schedule.status_code, 200, odd_schedule.data)
        odd_record = GraphRepository(DailyQuestRecord).first(user_id=self.user_id, date=self.day_odd)
        self.assertEqual(odd_record.quest_type, 'listening')
        self.assertEqual(odd_record.action_route, '/listening')

        # Complete the first day so calendar and day views report solvers.
        self._save_submission(
            self.day_even,
            'reading',
            paper_id=f'daily-quest-{payload_day}',
            questions=[{'id': 'q1', 'skill': 'reading'}],
        )
        completed = DailyQuestService.complete_daily_quest(self.user, self.day_even)
        self.assertTrue(completed['quest']['is_completed'])

        calendar_response = self.client.get(
            f'/api/v1/daily-quest/calendar/?year={self.year}&month={self.month}'
        )
        self.assertEqual(calendar_response.status_code, 200, calendar_response.data)
        self.assertEqual(
            len(calendar_response.data['days']),
            calendar.monthrange(self.year, self.month)[1],
        )
        day_entry = next(
            item for item in calendar_response.data['days'] if item['date'] == payload_day
        )
        self.assertTrue(day_entry['is_custom_scheduled'])
        self.assertEqual(day_entry['title'], 'Updated Reading')
        self.assertEqual(day_entry['passage_text'], 'Updated passage')
        self.assertEqual(day_entry['questions_count'], 1)
        self.assertEqual(day_entry['solved_count'], 1)
        stats = calendar_response.data['stats']
        self.assertGreaterEqual(stats['total_solvers_this_month'], 1)
        self.assertGreaterEqual(stats['scheduled_days_count'], 2)
        self.assertGreaterEqual(stats['active_streaks_count'], 1)

        day_response = self.client.get(
            f'/api/v1/daily-quest/day/?date={payload_day}',
            **self.headers,
        )
        self.assertEqual(day_response.status_code, 200, day_response.data)
        self.assertEqual(day_response.data['title'], 'Updated Reading')
        self.assertTrue(day_response.data['is_custom_scheduled'])
        self.assertEqual(day_response.data['solved_count'], 1)
        solver = day_response.data['solvers'][0]
        self.assertEqual(solver['id'], str(self.user_id))
        self.assertEqual(solver['username'], self.username)
        self.assertEqual(solver['email'], self.email)
        self.assertIsNotNone(solver['completed_at'])

        # Permissions are preserved in graph mode.
        self.assertEqual(
            self.client.get(f'/api/v1/daily-quest/day/?date={payload_day}').status_code,
            401,
        )
        student_headers = {**self.headers, 'HTTP_X_USER_ROLE': 'student'}
        self.assertEqual(
            self.client.get(
                f'/api/v1/daily-quest/day/?date={payload_day}',
                **student_headers,
            ).status_code,
            403,
        )

        deleted = self.client.delete(
            f'/api/v1/daily-quest/schedule/{odd_payload}/',
            **self.headers,
        )
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertEqual(deleted.data['status'], 'reset_to_default')
        reset_record = GraphRepository(DailyQuestRecord).first(
            user_id=self.user_id,
            date=self.day_odd,
        )
        self.assertEqual(reset_record.quest_type, 'reading')
        self.assertEqual(reset_record.title, '1 Reading Test')
        self.assertEqual(reset_record.action_route, '/reading')
        self.assertEqual(GraphRepository(DailyQuestSchedule).count(date=self.day_odd), 0)

    # -- content resolution ----------------------------------------------

    def test_resolve_paper_reads_schedule_library_and_catalog_from_graph(self):
        # 1. Scheduled questions bypass the content catalog entirely.
        questions_day = self.days[0]
        self._create_schedule(
            questions_day,
            quest_type='reading',
            title='Resolve Questions',
            passage_text='Assigned passage',
            questions=[{
                'prompt': 'Q1',
                'type': 'multiple_choice',
                'options': ['One', 'Two'],
                'correctAnswer': 'One',
            }],
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=questions_day,
        ):
            paper = DailyQuestService.resolve_paper(
                f'daily-quest-{questions_day.isoformat()}'
            )
        self.assertIsNotNone(paper)
        self.assertEqual(paper['id'], f'daily-quest-{questions_day.isoformat()}')
        self.assertEqual(paper['title'], 'Resolve Questions')
        self.assertEqual(paper['duration_minutes'], 15)
        self.assertEqual(paper['sections'][0]['skill'], 'reading')
        passage = paper['sections'][0]['passages'][0]
        self.assertEqual(passage['content'], 'Assigned passage')
        self.assertEqual(passage['questions'][0]['correct_answer'], 'One')

        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=questions_day,
        ):
            self.assertIsNone(
                DailyQuestService.resolve_paper(
                    f'daily-quest-{(questions_day - timedelta(days=1)).isoformat()}'
                )
            )

        # 2. A published library target resolves the exact PracticeContent item.
        library_day = self.days[1]
        content_id = f'neo4j-dailyquest-content-{self.suffix}'
        self.keys.add(row_key('django_app_practicecontent', [content_id]))
        GraphRepository(PracticeContent).create(
            id=content_id,
            module='reading',
            title='Library Chosen',
            is_published=True,
            payload={
                'passage_text': 'Chosen passage',
                'questions': [{'id': 'chosen-q', 'prompt': 'Q', 'correctAnswer': 'yes'}],
            },
        )
        self._create_schedule(
            library_day,
            quest_type='reading',
            title='Library day',
            target_id=content_id,
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=library_day,
        ):
            library_paper = DailyQuestService.resolve_paper(
                f'daily-quest-{library_day.isoformat()}'
            )
        self.assertIsNotNone(library_paper)
        library_passage = library_paper['sections'][0]['passages'][0]
        self.assertEqual(library_passage['content'], 'Chosen passage')
        self.assertEqual(library_passage['questions'][0]['id'], 'chosen-q')

        # 3. Unpublished library content is ignored and has no catalog match.
        hidden_day = self.days[2]
        hidden_id = f'neo4j-dailyquest-hidden-{self.suffix}'
        self.keys.add(row_key('django_app_practicecontent', [hidden_id]))
        GraphRepository(PracticeContent).create(
            id=hidden_id,
            module='reading',
            title='Hidden content',
            is_published=False,
            payload={
                'passage_text': 'Hidden passage',
                'questions': [{'id': 'hidden-q', 'prompt': 'Q', 'correctAnswer': 'no'}],
            },
        )
        self._create_schedule(
            hidden_day,
            quest_type='reading',
            title='Hidden day',
            target_id=hidden_id,
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=hidden_day,
        ):
            self.assertIsNone(
                DailyQuestService.resolve_paper(f'daily-quest-{hidden_day.isoformat()}')
            )

        # 4. Reading lessons enter the catalog through the graph repository.
        lesson_day = self.days[3]
        lesson_id = f'neo4j-dailyquest-lesson-{self.suffix}'
        self.keys.add(row_key('django_app_readinglessonmodel', [lesson_id]))
        GraphRepository(ReadingLessonModel).create(
            id=lesson_id,
            title='Graph Lesson',
            passage_text='Lesson passage',
            questions_data=[{'id': 'lesson-q', 'prompt': 'Q', 'correct_answer': 'yes'}],
        )
        self._create_schedule(
            lesson_day,
            quest_type='reading',
            title='Lesson day',
            target_id=f'reading-{lesson_id}',
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=lesson_day,
        ):
            lesson_paper = DailyQuestService.resolve_paper(
                f'daily-quest-{lesson_day.isoformat()}'
            )
        self.assertIsNotNone(lesson_paper)
        self.assertEqual(lesson_paper['sections'][0]['skill'], 'reading')
        lesson_passage = lesson_paper['sections'][0]['passages'][0]
        self.assertEqual(lesson_passage['content'], 'Lesson passage')
        self.assertEqual(lesson_passage['questions'][0]['id'], 'lesson-q')

        # 5. Published PracticeContent items group into catalog practice papers.
        practice_day = self.days[4]
        practice_id = f'neo4j-dailyquest-practice-{self.suffix}'
        test_name = f'neo4j-dailyquest-paper-{self.suffix}'
        self.keys.add(row_key('django_app_practicecontent', [practice_id]))
        GraphRepository(PracticeContent).create(
            id=practice_id,
            module='listening',
            title='Graph Practice',
            is_published=True,
            payload={
                'test_name': test_name,
                'audio_url': 'https://example.invalid/practice.mp3',
                'questions': [{
                    'id': 'practice-q',
                    'prompt': 'Q',
                    'options': ['A'],
                    'correctAnswer': 'A',
                }],
            },
        )
        self._create_schedule(
            practice_day,
            quest_type='listening',
            title='Practice day',
            target_id=f'practice-{test_name}',
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=practice_day,
        ):
            practice_paper = DailyQuestService.resolve_paper(
                f'daily-quest-{practice_day.isoformat()}'
            )
        self.assertIsNotNone(practice_paper)
        self.assertEqual(practice_paper['sections'][0]['skill'], 'listening')
        self.assertEqual(
            practice_paper['sections'][0]['audio_url'],
            'https://example.invalid/practice.mp3',
        )
        self.assertEqual(practice_paper['sections'][0]['questions'][0]['id'], 'practice-q')

        # 6. Static mock exam papers resolve through graph sections/questions.
        mock_day = self.day_even + timedelta(days=5)
        self.keys.add(row_key('django_app_dailyquestschedule', [mock_day.isoformat()]))
        paper_id = f'neo4j-dailyquest-mock-{self.suffix}'
        section_id = f'neo4j-dailyquest-mock-section-{self.suffix}'
        question_id = f'neo4j-dailyquest-mock-question-{self.suffix}'
        for table, pk in (
            ('django_app_mockexampapermodel', paper_id),
            ('django_app_mockexamsectionmodel', section_id),
            ('django_app_mockexamquestionmodel', question_id),
        ):
            self.keys.add(row_key(table, [pk]))
        GraphRepository(MockExamPaperModel).create(
            id=paper_id,
            title='Graph Mock Paper',
            exam_type='academic',
        )
        GraphRepository(MockExamSectionModel).create(
            id=section_id,
            paper_id=paper_id,
            skill='listening',
            title='Graph Mock Listening',
            time_limit_minutes=15,
            audio_url='https://example.invalid/mock.mp3',
        )
        GraphRepository(MockExamQuestionModel).create(
            id=question_id,
            section_id=section_id,
            order_index=1,
            question_type='multiple_choice',
            prompt='Mock question',
            options=['One', 'Two'],
            correct_answer='One',
        )
        self._create_schedule(
            mock_day,
            quest_type='listening',
            title='Mock day',
            target_id=paper_id,
        )
        with patch(
            'django_app.features.daily_quest.services.timezone.localdate',
            return_value=mock_day,
        ):
            mock_paper = DailyQuestService.resolve_paper(f'daily-quest-{mock_day.isoformat()}')
        self.assertIsNotNone(mock_paper)
        self.assertEqual(mock_paper['title'], 'Mock day')
        self.assertEqual(mock_paper['sections'][0]['skill'], 'listening')
        self.assertEqual(mock_paper['sections'][0]['audio_url'], 'https://example.invalid/mock.mp3')
        self.assertEqual(mock_paper['sections'][0]['questions'][0]['id'], question_id)
        self.assertFalse(MockExamPaperModel.objects.filter(pk=paper_id).exists())
        self.assertFalse(MockExamSectionModel.objects.filter(pk=section_id).exists())
        self.assertFalse(MockExamQuestionModel.objects.filter(pk=question_id).exists())
