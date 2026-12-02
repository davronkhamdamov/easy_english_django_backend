from datetime import timedelta
from django.utils import timezone
from django.db import transaction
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
            target_date = timezone.localdate()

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

        if not quest.is_completed and cls.has_matching_submission(quest):
            return cls.complete_daily_quest(user, target_date)

        streak_data = cls.get_or_sync_streak(user, target_date)

        return {
            'quest': cls._serialize_quest(quest),
            'streak': streak_data,
        }

    @classmethod
    @transaction.atomic
    def complete_daily_quest(cls, user, target_date=None):
        if target_date is None:
            target_date = timezone.localdate()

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

        quest = DailyQuestRecord.objects.select_for_update().get(pk=quest.pk)
        if quest.is_completed or not cls.has_matching_submission(quest):
            return {'quest': cls._serialize_quest(quest),
                    'streak': cls.get_or_sync_streak(user, target_date)}

        quest.is_completed = True
        quest.completed_at = timezone.now()
        quest.save(update_fields=['is_completed', 'completed_at', 'updated_at'])

        # Update streak
        streak, _ = UserStreak.objects.get_or_create(user=user)
        streak = UserStreak.objects.select_for_update().get(pk=streak.pk)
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
    def has_matching_submission(cls, quest):
        from django_app.features.assessment.models import MockExamResultModel
        results = MockExamResultModel.objects.filter(
            user=quest.user, created_at__date=quest.date)
        schedule = DailyQuestSchedule.objects.filter(date=quest.date).first()
        if quest.target_id or (schedule and schedule.questions):
            results = results.filter(exam_paper_id=f'daily-quest-{quest.date.isoformat()}')
        for result in results:
            ids = [str(q.get('id', '')) for q in result.all_questions
                   if q.get('skill') == quest.quest_type]
            # Use the server-graded score for the assigned skill. Unanswered
            # questions remain in the denominator; exactly 50% does not pass.
            correct_count = getattr(result, f'{quest.quest_type}_raw_score', 0)
            if ids and correct_count * 2 > len(ids):
                return True
        return False

    @classmethod
    def resolve_paper(cls, paper_id):
        """Resolve today's assignment through the same content path for opening and grading."""
        today = timezone.localdate()
        if paper_id != f'daily-quest-{today.isoformat()}':
            return None
        from django_app.features.assessment.views import MockExamViewSet
        from django_app.features.assessment.models import MockExamPaperModel
        from django_app.features.assessment.serializers import MockExamPaperSerializer
        from django_app.features.practice.content_store import PracticeContentStore
        info = cls.get_scheduled_or_default_quest(today)
        skill = info['quest_type']
        item = None
        if info['questions']:
            item = info
        elif info['target_id']:
            item = next((item for item in PracticeContentStore.list_items()
                         if str(item.get('id')) == info['target_id']), None)
        if item is not None:
            if item.get('module', skill) != skill:
                return None
            questions = []
            for index, question in enumerate(item.get('questions') or [], 1):
                questions.append({
                    **question,
                    'id': str(question.get('id') or f'{paper_id}-q{index}'),
                    'question_type': question.get('question_type') or question.get('questionType') or question.get('type') or 'multiple_choice',
                    'prompt': question.get('prompt') or question.get('question_text') or question.get('questionText') or question.get('text') or '',
                    'options': question.get('options') or question.get('answer_options') or question.get('choices') or [],
                    'correct_answer': question.get('correct_answer') or question.get('correctAnswer') or question.get('answer') or '',
                })
            section = {
                'id': f'{paper_id}-{skill}', 'skill': skill, 'title': info['title'],
                'time_limit_minutes': info['duration_mins'],
                'audio_url': item.get('audio_url') or item.get('audioUrl'),
                'questions': questions if skill == 'listening' else [],
                'passages': [{'id': f'{paper_id}-passage', 'title': info['title'],
                              'content': item.get('passage_text') or item.get('passageText') or item.get('content') or '',
                              'questions': questions}] if skill == 'reading' else [],
            }
            paper = {'sections': [section], 'exam_type': 'academic'}
        else:
            papers = list(MockExamPaperSerializer(MockExamPaperModel.objects.all(), many=True).data)
            papers += MockExamViewSet._practice_papers()
            papers += MockExamViewSet._reading_lesson_papers()
            if info['target_id']:
                papers = [paper for paper in papers if paper['id'] == info['target_id']]
            paper = next((paper for paper in sorted(papers, key=lambda p: p['id'])
                          if cls._has_playable_content(paper, skill)), None)
            if paper is None:
                return None
        if not cls._has_playable_content(paper, skill):
            return None
        sections = [section for section in paper['sections'] if section.get('skill') == skill]
        return {**paper, 'id': paper_id, 'title': info['title'],
                'duration_minutes': info['duration_mins'], 'sections': sections}

    @staticmethod
    def _has_playable_content(paper, skill):
        sections = [section for section in paper.get('sections', [])
                    if section.get('skill') == skill]
        questions = [question for section in sections
                     for question in (section.get('questions') or [])]
        passages = [passage for section in sections
                    for passage in section.get('passages', [])]
        questions += [question for passage in passages
                      for question in passage.get('questions', [])]
        if not questions:
            return False
        if skill == 'listening':
            audio_urls = {section.get('audio_url') for section in sections}
            return len(audio_urls) == 1 and bool(next(iter(audio_urls)))
        return any(str(passage.get('content', '')).strip() for passage in passages)

    @classmethod
    def activate_freeze(cls, user, target_date=None):
        if target_date is None:
            target_date = timezone.localdate()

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
            today = timezone.localdate()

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
            'paper_id': f'daily-quest-{quest.date.isoformat()}',
            'action_route': quest.action_route,
            'is_completed': quest.is_completed,
            'completed_at': quest.completed_at.isoformat() if quest.completed_at else None,
        }
