from datetime import timedelta
from django.utils import timezone
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt
from .models import DailyQuestRecord, UserStreak, DailyQuestSchedule


class DailyQuestService:
    """
    Production-grade business logic engine for Daily Quest & Daily Streak.
    Strictly assigns either 1 reading test OR 1 listening test for any given day.
    """

    @staticmethod
    def resolve_today_quest_type(date):
        """
        Alternates between reading and listening based on day parity.
        Ensures strictly one test type per calendar day.
        """
        return 'listening' if date.day % 2 == 0 else 'reading'

    @classmethod
    def get_scheduled_or_default_quest(cls, target_date):
        schedule = DailyQuestSchedule.objects.filter(date=target_date).first()
        if schedule:
            return {
                'quest_type': schedule.quest_type,
                'title': schedule.title,
                'subtitle': schedule.subtitle or ('Section 1 Practice • ~12 mins' if schedule.quest_type == 'listening' else 'Academic Passage • ~15 mins'),
                'target_id': schedule.target_id,
                'action_route': schedule.action_route or ('/listening' if schedule.quest_type == 'listening' else '/reading'),
                'is_custom_scheduled': True,
                'difficulty': schedule.difficulty,
                'duration_mins': schedule.duration_mins,
                'passage_text': schedule.passage_text,
                'audio_url': schedule.audio_url,
                'transcript': schedule.transcript,
                'questions': schedule.questions,
            }
        q_type = cls.resolve_today_quest_type(target_date)
        return {
            'quest_type': q_type,
            'title': '1 Listening Test' if q_type == 'listening' else '1 Reading Test',
            'subtitle': 'Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins',
            'target_id': '',
            'action_route': '/listening' if q_type == 'listening' else '/reading',
            'is_custom_scheduled': False,
            'difficulty': 'medium',
            'duration_mins': 12 if q_type == 'listening' else 15,
            'passage_text': '',
            'audio_url': '',
            'transcript': '',
            'questions': [],
        }

    @classmethod
    def get_or_create_daily_quest(cls, user, target_date=None):
        if target_date is None:
            target_date = timezone.now().date()

        quest_info = cls.get_scheduled_or_default_quest(target_date)
        quest, created = DailyQuestRecord.objects.get_or_create(
            user=user,
            date=target_date,
            defaults={
                'quest_type': quest_info['quest_type'],
                'title': quest_info['title'],
                'subtitle': quest_info['subtitle'],
                'target_id': quest_info['target_id'],
                'action_route': quest_info['action_route'],
                'is_completed': False,
            }
        )

        # Check if user has an existing practice attempt for today that fulfills the quest
        if not quest.is_completed:
            has_attempt = PracticeAttempt.objects.filter(
                user=user,
                created_at__date=target_date,
                module_type=quest.quest_type,
            ).exists()
            if has_attempt:
                quest.is_completed = True
                quest.completed_at = timezone.now()
                quest.save(update_fields=['is_completed', 'completed_at', 'updated_at'])

        streak_data = cls.get_or_sync_streak(user, target_date)

        return {
            'quest': cls._serialize_quest(quest),
            'streak': streak_data,
        }

    @classmethod
    def complete_daily_quest(cls, user, target_date=None):
        if target_date is None:
            target_date = timezone.now().date()

        quest_info = cls.get_scheduled_or_default_quest(target_date)
        quest, _ = DailyQuestRecord.objects.get_or_create(
            user=user,
            date=target_date,
            defaults={
                'quest_type': quest_info['quest_type'],
                'title': quest_info['title'],
                'subtitle': quest_info['subtitle'],
                'target_id': quest_info['target_id'],
                'action_route': quest_info['action_route'],
            }
        )

        now = timezone.now()
        quest.is_completed = True
        quest.completed_at = now
        quest.save(update_fields=['is_completed', 'completed_at', 'updated_at'])

        # Record practice attempt ledger entry if none exists for today
        attempt_exists = PracticeAttempt.objects.filter(
            user=user,
            created_at__date=target_date,
            module_type=quest.quest_type,
        ).exists()
        if not attempt_exists:
            PracticeAttempt.objects.create(
                user=user,
                module_type=quest.quest_type,
                practice_type=quest.quest_type,
                skill=quest.quest_type,
                score=9.0,
                max_score=9.0,
                accuracy_rate=100.0,
                band_score=7.5,
                metadata={'source': 'daily_quest', 'quest_id': str(quest.id)},
            )

        # Update streak
        streak, _ = UserStreak.objects.get_or_create(user=user)
        yesterday = target_date - timedelta(days=1)

        if streak.last_active_date == target_date:
            # Already active today, streak count maintained
            pass
        elif streak.last_active_date == yesterday:
            streak.current_streak += 1
            streak.last_active_date = target_date
        else:
            # Streak broken or first active day
            streak.current_streak = 1
            streak.last_active_date = target_date

        if streak.current_streak > streak.longest_streak:
            streak.longest_streak = streak.current_streak

        streak.save()

        # Sync with StudentProfile
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        profile.last_active_date = target_date
        profile.save(update_fields=['last_active_date'])

        streak_data = cls.get_or_sync_streak(user, target_date)

        return {
            'quest': cls._serialize_quest(quest),
            'streak': streak_data,
        }

    @classmethod
    def activate_freeze(cls, user, target_date=None):
        if target_date is None:
            target_date = timezone.now().date()

        streak, _ = UserStreak.objects.get_or_create(user=user)
        if streak.streak_freeze_count > 0:
            streak.streak_freeze_count -= 1
            streak.last_freeze_date = target_date
            streak.save(update_fields=['streak_freeze_count', 'last_freeze_date', 'updated_at'])
            return True
        return False

    @classmethod
    def get_or_sync_streak(cls, user, today=None):
        if today is None:
            today = timezone.now().date()

        streak, _ = UserStreak.objects.get_or_create(
            user=user,
            defaults={'current_streak': 0, 'longest_streak': 0, 'streak_freeze_count': 1}
        )

        # Weekly breakdown (Monday - Sunday)
        start_of_week = today - timedelta(days=today.weekday())
        days_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        weekly_breakdown = []
        active_count = 0

        # Query completed daily quests and practice attempts in current week
        completed_quest_dates = set(
            DailyQuestRecord.objects.filter(
                user=user,
                date__gte=start_of_week,
                date__lte=today,
                is_completed=True,
            ).values_list('date', flat=True)
        )
        attempt_dates = set(
            PracticeAttempt.objects.filter(
                user=user,
                created_at__date__gte=start_of_week,
                created_at__date__lte=today,
            ).values_list('created_at__date', flat=True)
        )
        active_dates = completed_quest_dates | attempt_dates
        if streak.last_active_date and start_of_week <= streak.last_active_date <= today:
            active_dates.add(streak.last_active_date)

        for i, d_name in enumerate(days_names):
            d_date = start_of_week + timedelta(days=i)
            is_active = d_date in active_dates
            is_today = (d_date == today)
            is_future = (d_date > today)
            is_frozen = (streak.last_freeze_date == d_date)

            if is_active and not is_future:
                active_count += 1

            weekly_breakdown.append({
                'day': d_name,
                'date': d_date.isoformat(),
                'is_active': is_active,
                'is_today': is_today,
                'is_future': is_future,
                'is_frozen': is_frozen,
            })

        is_active_today = (today in active_dates) or (streak.last_active_date == today)

        # If streak was inactive yesterday and today is not completed yet, verify if broken
        yesterday = today - timedelta(days=1)
        if streak.last_active_date and streak.last_active_date < yesterday and not is_active_today:
            # Check freeze shield
            if streak.last_freeze_date != yesterday:
                streak.current_streak = 0
                streak.save(update_fields=['current_streak'])

        return {
            'streak_count': streak.current_streak,
            'longest_streak': streak.longest_streak,
            'is_active_today': is_active_today,
            'last_active_date': streak.last_active_date.isoformat() if streak.last_active_date else None,
            'streak_freeze_count': streak.streak_freeze_count,
            'streak_freeze_available': streak.streak_freeze_count > 0,
            'weekly_breakdown': weekly_breakdown,
            'weekly_active_days_count': active_count,
        }

    @staticmethod
    def _serialize_quest(quest):
        return {
            'id': str(quest.id),
            'date': quest.date.isoformat(),
            'quest_type': quest.quest_type,
            'title': quest.title,
            'subtitle': quest.subtitle,
            'target_id': quest.target_id,
            'action_route': quest.action_route,
            'is_completed': quest.is_completed,
            'completed_at': quest.completed_at.isoformat() if quest.completed_at else None,
        }
