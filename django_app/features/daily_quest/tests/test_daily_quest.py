from datetime import date, timedelta, datetime, time, timezone as datetime_timezone
from django.utils import timezone
from unittest.mock import patch
from rest_framework.test import APIClient
from django_app.features.assessment.models import MockExamResultModel
from django_app.features.practice.models import PracticeAttempt, PracticeContent
from django_app.features.daily_quest.models import DailyQuestSchedule
from django.test import TestCase, override_settings
from django_app.features.identity.models import User
from django_app.features.daily_quest.models import DailyQuestRecord, UserStreak
from django_app.features.daily_quest.services import DailyQuestService


class DailyQuestFeatureTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='dailyquest_tester',
            email='tester@easyenglish.uz',
            password='Password123!',
        )

    def save_submission(self, day, skill=None, paper_id='test-paper', answers=None):
        skill = skill or DailyQuestService.resolve_today_quest_type(day)
        result = MockExamResultModel.objects.create(
            user=self.user, exam_paper_id=paper_id, exam_title='Test', overall_band=0,
            all_questions=[{'id': 'q1', 'skill': skill}],
            user_answers={'q1': 'answer'} if answers is None else answers,
            **{f'{skill}_raw_score': int(answers is None or bool(str(answers.get('q1', '')).strip()))},
        )
        MockExamResultModel.objects.filter(pk=result.pk).update(
            created_at=timezone.make_aware(datetime.combine(day, time(12))))
        return result

    def test_daily_quest_alternates_strictly_one_type_per_day(self):
        # Even day -> listening
        even_date = date(2026, 11, 8)
        even_result = DailyQuestService.get_or_create_daily_quest(self.user, target_date=even_date)
        self.assertEqual(even_result['quest']['quest_type'], 'listening')
        self.assertEqual(even_result['quest']['title'], '1 Listening Test')
        self.assertFalse(even_result['quest']['is_completed'])

        # Odd day -> reading
        odd_date = date(2026, 11, 9)
        odd_result = DailyQuestService.get_or_create_daily_quest(self.user, target_date=odd_date)
        self.assertEqual(odd_result['quest']['quest_type'], 'reading')
        self.assertEqual(odd_result['quest']['title'], '1 Reading Test')
        self.assertFalse(odd_result['quest']['is_completed'])

    def test_daily_quest_completion_advances_streak(self):
        day1 = date(2026, 11, 8)
        self.save_submission(day1)
        res1 = DailyQuestService.complete_daily_quest(self.user, target_date=day1)
        self.assertTrue(res1['quest']['is_completed'])
        self.assertEqual(res1['streak']['streak_count'], 1)
        self.assertTrue(res1['streak']['is_active_today'])

        # Next consecutive day
        day2 = date(2026, 11, 9)
        self.save_submission(day2)
        res2 = DailyQuestService.complete_daily_quest(self.user, target_date=day2)
        self.assertTrue(res2['quest']['is_completed'])
        self.assertEqual(res2['streak']['streak_count'], 2)

    def test_completing_quest_twice_on_same_day_does_not_double_count_streak(self):
        day = date(2026, 11, 8)
        self.save_submission(day)
        res1 = DailyQuestService.complete_daily_quest(self.user, target_date=day)
        self.assertEqual(res1['streak']['streak_count'], 1)

        res2 = DailyQuestService.complete_daily_quest(self.user, target_date=day)
        self.assertEqual(res2['streak']['streak_count'], 1)

    def test_weekly_breakdown_contains_all_seven_days(self):
        res = DailyQuestService.get_or_create_daily_quest(self.user)
        breakdown = res['streak']['weekly_breakdown']
        self.assertEqual(len(breakdown), 7)
        days = [d['day'] for d in breakdown]
        self.assertEqual(days, ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'])

    def test_custom_daily_quest_schedule_overrides_default_parity(self):
        target_date = date(2026, 11, 10)  # Even day, would default to listening
        from django_app.features.daily_quest.models import DailyQuestSchedule
        DailyQuestSchedule.objects.create(
            date=target_date,
            quest_type='reading',
            title='Curated Reading Passage: AI in Education',
            subtitle='Passage 2 • Band 7+',
            target_id='prc_rea_test',
        )

        res = DailyQuestService.get_or_create_daily_quest(self.user, target_date=target_date)
        self.assertEqual(res['quest']['quest_type'], 'reading')
        self.assertEqual(res['quest']['title'], 'Curated Reading Passage: AI in Education')
        self.assertEqual(res['quest']['target_id'], 'prc_rea_test')

    @override_settings(GATEWAY_SECRET='test-gateway-secret')
    def test_calendar_and_schedule_api_endpoints(self):
        from rest_framework.test import APIClient
        client = APIClient()

        # 1. Test calendar endpoint
        cal_res = client.get('/api/v1/daily-quest/calendar/?year=2026&month=11')
        self.assertEqual(cal_res.status_code, 200)
        self.assertEqual(cal_res.data['year'], 2026)
        self.assertEqual(cal_res.data['month'], 11)
        self.assertEqual(len(cal_res.data['days']), 30)

        for method, path in [
            ('post', '/api/v1/daily-quest/schedule/'),
            ('get', '/api/v1/daily-quest/day/?date=2026-11-15'),
            ('delete', '/api/v1/daily-quest/schedule/2026-11-15/'),
        ]:
            self.assertEqual(getattr(client, method)(path).status_code, 401)
            self.assertEqual(getattr(client, method)(
                path, HTTP_X_USER_ID=str(self.user.pk), HTTP_X_USER_ROLES='student',
                HTTP_X_GATEWAY_SECRET='test-gateway-secret',
            ).status_code, 403)
        client.credentials(HTTP_X_USER_ID=str(self.user.pk), HTTP_X_USER_ROLES='admin',
                           HTTP_X_GATEWAY_SECRET='test-gateway-secret')
        # 2. Test schedule creation endpoint
        sched_res = client.post('/api/v1/daily-quest/schedule/', {
            'date': '2026-11-15',
            'quest_type': 'reading',
            'title': 'Evolution of Linguistic Cognitive Networks',
            'subtitle': 'Academic Passage 3',
            'target_id': 'prc_rea_301',
            'difficulty': 'band_7_plus',
            'duration_mins': 20,
            'questions': [{'prompt': 'Q1', 'type': 'true_false_not_given', 'correctAnswer': 'TRUE'}],
        }, format='json')
        self.assertEqual(sched_res.status_code, 200)
        self.assertEqual(sched_res.data['status'], 'scheduled')

        # 3. Test day details endpoint
        day_res = client.get('/api/v1/daily-quest/day/?date=2026-11-15')
        self.assertEqual(day_res.status_code, 200)
        self.assertEqual(day_res.data['title'], 'Evolution of Linguistic Cognitive Networks')
        self.assertTrue(day_res.data['is_custom_scheduled'])

        # 4. Test delete schedule endpoint
        del_res = client.delete('/api/v1/daily-quest/schedule/2026-11-15/')
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.data['status'], 'reset_to_default')

        # Verify day reset to default
        day_res_after = client.get('/api/v1/daily-quest/day/?date=2026-11-15')
        self.assertFalse(day_res_after.data['is_custom_scheduled'])

    def test_completion_requires_correct_answers_for_assigned_skill(self):
        day = timezone.localdate()
        expected = DailyQuestService.resolve_today_quest_type(day)
        wrong = 'reading' if expected == 'listening' else 'listening'
        for skill, answers in [(wrong, {'q1': 'answer'}), (expected, {}), (expected, {'q1': ' '})]:
            self.save_submission(day, skill=skill, answers=answers)
            result = DailyQuestService.complete_daily_quest(self.user)
            self.assertFalse(result['quest']['is_completed'])
            self.assertEqual(result['streak']['streak_count'], 0)
        self.assertFalse(PracticeAttempt.objects.filter(user=self.user).exists())
        self.save_submission(day)
        result = DailyQuestService.get_or_create_daily_quest(self.user)
        self.assertTrue(result['quest']['is_completed'])
        self.assertEqual(result['streak']['streak_count'], 1)
        self.assertFalse(PracticeAttempt.objects.filter(user=self.user).exists())

    def test_completion_requires_strictly_more_than_half_correct(self):
        day = timezone.localdate()
        skill = DailyQuestService.resolve_today_quest_type(day)
        other_skill = 'reading' if skill == 'listening' else 'listening'
        submission = self.save_submission(day)
        submission.all_questions = [{'id': f'q{i}', 'skill': skill} for i in range(4)]
        submission.user_answers = {f'q{i}': 'answer' for i in range(4)}
        setattr(submission, f'{other_skill}_raw_score', 40)
        for correct in [0, 1, 2, 3]:
            with self.subTest(correct=correct):
                setattr(submission, f'{skill}_raw_score', correct)
                submission.save()
                result = DailyQuestService.complete_daily_quest(self.user)
                self.assertEqual(result['quest']['is_completed'], correct > 2)
                self.assertEqual(result['streak']['streak_count'], int(correct > 2))

    def test_unanswered_questions_count_against_threshold(self):
        day = timezone.localdate()
        skill = DailyQuestService.resolve_today_quest_type(day)
        submission = self.save_submission(day)
        submission.all_questions = [{'id': f'q{i}', 'skill': skill} for i in range(3)]
        submission.user_answers = {'q0': 'answer', 'q1': 'answer'}
        setattr(submission, f'{skill}_raw_score', 2)
        submission.save()
        result = DailyQuestService.get_or_create_daily_quest(self.user)
        self.assertTrue(result['quest']['is_completed'])

    def test_custom_quest_rejects_unrelated_test_and_previous_day(self):
        day = timezone.localdate()
        DailyQuestSchedule.objects.create(date=day, quest_type='reading', title='Assigned', target_id='assigned')
        self.save_submission(day, skill='reading', paper_id='other')
        self.save_submission(day - timedelta(days=1), skill='reading', paper_id=f'daily-quest-{day}')
        self.assertFalse(DailyQuestService.complete_daily_quest(self.user)['quest']['is_completed'])
        self.save_submission(day, skill='reading', paper_id=f'daily-quest-{day}')
        result = DailyQuestService.complete_daily_quest(self.user)
        again = DailyQuestService.complete_daily_quest(self.user)
        self.assertTrue(result['quest']['is_completed'])
        self.assertEqual(result['quest']['completed_at'], again['quest']['completed_at'])
        self.assertEqual(again['streak']['streak_count'], 1)

    def test_complete_endpoint_without_submission_does_not_award_quest(self):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.post('/api/v1/daily-quest/complete/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.data['quest']['is_completed'])
        self.assertEqual(response.data['streak']['streak_count'], 0)

    @patch('django_app.features.analytics.services.AnalyticsService.schedule_daily_summary')
    def test_scheduled_test_opens_and_submission_completes_quest(self, _schedule):
        client = APIClient()
        client.force_authenticate(self.user)
        day = timezone.localdate()
        for skill in ['reading', 'listening']:
            with self.subTest(skill=skill):
                DailyQuestRecord.objects.filter(user=self.user).delete()
                MockExamResultModel.objects.filter(user=self.user).delete()
                DailyQuestSchedule.objects.update_or_create(date=day, defaults={
                    'quest_type': skill, 'title': 'Assigned test',
                    'passage_text': 'Assigned passage', 'audio_url': 'https://example.com/audio.mp3',
                    'questions': [{'prompt': 'Choose one', 'type': 'multiple_choice',
                                   'options': ['One', 'Two'], 'correctAnswer': 'A'}],
                })
                today = client.get('/api/v1/daily-quest/today/').data
                paper_id = today['quest']['paper_id']
                response = client.get(f'/api/v1/mock-exam/{paper_id}/')
                self.assertEqual(response.status_code, 200)
                section = response.data['sections'][0]
                self.assertEqual(section['skill'], skill)
                if skill == 'reading':
                    self.assertEqual(section['passages'][0]['content'], 'Assigned passage')
                    question = section['passages'][0]['questions'][0]
                else:
                    self.assertEqual(section['audio_url'], 'https://example.com/audio.mp3')
                    question = section['questions'][0]
                response = client.post('/api/v1/mock-exam/submit/', {
                    'exam_paper_id': paper_id, 'user_answers': {question['id']: 'One'},
                    'time_taken_seconds': 30,
                }, format='json')
                self.assertEqual(response.status_code, 201, response.data)
                refreshed = client.get('/api/v1/daily-quest/today/').data
                self.assertTrue(refreshed['quest']['is_completed'])
                self.assertFalse(PracticeAttempt.objects.filter(user=self.user).exists())

    def test_library_target_resolves_exact_item(self):
        day = timezone.localdate()
        DailyQuestSchedule.objects.create(date=day, quest_type='reading', title='Library', target_id='chosen')
        PracticeContent.objects.create(
            id='chosen', module='reading', title='Chosen', is_published=True,
            payload={'passage_text': 'Chosen passage',
                     'questions': [{'id': 'chosen-q', 'prompt': 'Q', 'correctAnswer': 'yes'}]},
        )
        paper = DailyQuestService.resolve_paper(f'daily-quest-{day}')
        self.assertEqual(paper['sections'][0]['passages'][0]['content'], 'Chosen passage')
        self.assertEqual(paper['sections'][0]['passages'][0]['questions'][0]['id'], 'chosen-q')
        self.assertIsNone(DailyQuestService.resolve_paper(f'daily-quest-{day - timedelta(days=1)}'))

    @patch('django_app.features.assessment.views.MockExamViewSet._reading_lesson_papers', return_value=[])
    @patch('django_app.features.assessment.views.MockExamViewSet._practice_papers')
    def test_default_skips_empty_tests_and_opens_matching_skill(self, papers, _lessons):
        day = timezone.localdate()
        skill = DailyQuestService.resolve_today_quest_type(day)
        papers.return_value = [
            {'id': 'a-empty', 'sections': [{'skill': skill, 'questions': []}]},
            {'id': 'b-valid', 'sections': [{
                'skill': skill, 'audio_url': 'https://example.com/audio.mp3',
                'passages': [{'content': 'Default passage', 'questions': [{'id': 'q1'}]}],
            }]},
        ]
        paper = DailyQuestService.resolve_paper(f'daily-quest-{day}')
        self.assertIsNotNone(paper)
        self.assertEqual(paper['sections'][0]['skill'], skill)
        self.assertEqual(paper['sections'][0]['passages'][0]['content'], 'Default passage')
        papers.return_value = []
        self.assertIsNone(DailyQuestService.resolve_paper(f'daily-quest-{day}'))

    @patch('django_app.features.assessment.views.MockExamViewSet._reading_lesson_papers', return_value=[])
    @patch('django_app.features.assessment.views.MockExamViewSet._practice_papers', return_value=[])
    def test_empty_catalog_does_not_return_static_sample(self, _papers, _lessons):
        client = APIClient()
        client.force_authenticate(self.user)
        response = client.get('/api/v1/mock-exam/papers/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])
        self.assertEqual(client.get('/api/v1/mock-exam/paper_academic_01/').status_code, 404)

    def test_dashboard_and_quest_roll_over_at_utc_midnight(self):
        client = APIClient()
        client.force_authenticate(self.user)
        for moment in (
            datetime(2026, 12, 31, 23, 59, tzinfo=datetime_timezone.utc),
            datetime(2027, 1, 1, 0, 1, tzinfo=datetime_timezone.utc),
        ):
            with self.subTest(moment=moment), patch('django.utils.timezone.now', return_value=moment):
                dashboard = client.get('/api/v1/dashboard/overview/')
                quest = client.get('/api/v1/daily-quest/today/')
                self.assertEqual(dashboard.status_code, 200)
                self.assertEqual(quest.status_code, 200)
                self.assertEqual(dashboard.data['activity_year'], moment.year)
                self.assertTrue(DailyQuestRecord.objects.filter(user=self.user, date=moment.date()).exists())
