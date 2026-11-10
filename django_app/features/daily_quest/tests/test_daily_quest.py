from datetime import date, timedelta
from django.test import TestCase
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
        res1 = DailyQuestService.complete_daily_quest(self.user, target_date=day1)
        self.assertTrue(res1['quest']['is_completed'])
        self.assertEqual(res1['streak']['streak_count'], 1)
        self.assertTrue(res1['streak']['is_active_today'])

        # Next consecutive day
        day2 = date(2026, 11, 9)
        res2 = DailyQuestService.complete_daily_quest(self.user, target_date=day2)
        self.assertTrue(res2['quest']['is_completed'])
        self.assertEqual(res2['streak']['streak_count'], 2)

    def test_completing_quest_twice_on_same_day_does_not_double_count_streak(self):
        day = date(2026, 11, 8)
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

    def test_calendar_and_schedule_api_endpoints(self):
        from rest_framework.test import APIClient
        client = APIClient()

        # 1. Test calendar endpoint
        cal_res = client.get('/api/v1/daily-quest/calendar/?year=2026&month=11')
        self.assertEqual(cal_res.status_code, 200)
        self.assertEqual(cal_res.data['year'], 2026)
        self.assertEqual(cal_res.data['month'], 11)
        self.assertEqual(len(cal_res.data['days']), 30)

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
