from django.utils import timezone
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.grammar.models import UserGrammarTopicProgress
from django_app.features.assessment.models import PlacementDiagnosticResult, MockExamResultModel
from django_app.features.achievements.models import AchievementModel, UserAchievementModel


class AchievementMotivationEngine:
    """
    Engine handling activity tracking, milestone badges, and encouraging message generator.
    """
    @staticmethod
    def process_streak_and_freeze(user):
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        today = timezone.now().date()

        start_of_week = today - timezone.timedelta(days=today.weekday())
        days_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
        weekly_breakdown = []
        active_count = 0

        attempts = PracticeAttempt.objects.filter(
            user=user, created_at__date__gte=start_of_week, created_at__date__lte=today
        ).values_list('created_at__date', flat=True)
        active_dates_set = set(attempts)
        if profile.last_active_date:
            active_dates_set.add(profile.last_active_date)

        for i, d_name in enumerate(days_names):
            d_date = start_of_week + timezone.timedelta(days=i)
            is_active = d_date in active_dates_set
            is_today = (d_date == today)
            is_future = (d_date > today)
            if is_active and not is_future:
                active_count += 1
            weekly_breakdown.append({
                'day': d_name,
                'date': d_date.isoformat(),
                'is_active': is_active,
                'is_today': is_today,
                'is_future': is_future,
            })

        return {
            'is_active_today': profile.last_active_date == today,
            'last_active_date': profile.last_active_date.isoformat() if profile.last_active_date else None,
            'weekly_breakdown': weekly_breakdown,
            'weekly_active_days_count': active_count,
        }

    @staticmethod
    def evaluate_milestones(user):
        mastered_vocab = VocabularyMastery.objects.filter(user=user, mastery_level__gte=3).count()
        mastered_grammar = UserGrammarTopicProgress.objects.filter(user=user, status='completed').count()
        has_placement = PlacementDiagnosticResult.objects.filter(user=user).exists()
        has_mock = MockExamResultModel.objects.filter(user=user).exists()

        badge_definitions = [
            {'id': 'badge_vocab_10', 'title': 'Lexical Apprentice', 'description': 'Master 10 academic words', 'badge_icon': 'book', 'category': 'vocabulary', 'target': 10, 'current': min(mastered_vocab, 10)},
            {'id': 'badge_vocab_50', 'title': 'Vocabulary Master', 'description': 'Master 50 C1/C2 academic words', 'badge_icon': 'target', 'category': 'vocabulary', 'target': 50, 'current': min(mastered_vocab, 50)},
            {'id': 'badge_grammar_3', 'title': 'Grammar Architect', 'description': 'Master 3 key grammar topics', 'badge_icon': 'architecture', 'category': 'grammar', 'target': 3, 'current': min(mastered_grammar, 3)},
            {'id': 'badge_placement', 'title': 'Diagnostic Pioneer', 'description': 'Complete Placement Diagnostic Test', 'badge_icon': 'compass', 'category': 'diagnostic', 'target': 1, 'current': 1 if has_placement else 0},
            {'id': 'badge_mock_1', 'title': 'Mock Challenger', 'description': 'Complete 1 Full IELTS Mock Exam', 'badge_icon': 'trophy', 'category': 'mock', 'target': 1, 'current': 1 if has_mock else 0},
        ]

        unlocked_badges = []
        locked_badges = []
        now = timezone.now()

        for b in badge_definitions:
            is_unlocked = (b['current'] >= b['target'])
            pct = round((b['current'] / b['target']) * 100.0, 1)

            ach_obj, _ = AchievementModel.objects.get_or_create(
                id=b['id'],
                defaults={
                    'title': b['title'],
                    'description': b['description'],
                    'badge_icon': b['badge_icon'],
                    'category': b['category'],
                    'required_points': b['target'] * 10,
                }
            )

            if is_unlocked:
                user_ach, created = UserAchievementModel.objects.get_or_create(
                    user=user, achievement=ach_obj
                )
                unlocked_badges.append({
                    'id': b['id'],
                    'title': b['title'],
                    'description': b['description'],
                    'badge_icon': b['badge_icon'],
                    'category': b['category'],
                    'is_unlocked': True,
                    'unlocked_at': user_ach.unlocked_at.isoformat() if user_ach.unlocked_at else now.isoformat(),
                    'progress_percentage': 100.0,
                    'current_value': b['target'],
                    'target_value': b['target'],
                })
            else:
                locked_badges.append({
                    'id': b['id'],
                    'title': b['title'],
                    'description': b['description'],
                    'badge_icon': b['badge_icon'],
                    'category': b['category'],
                    'is_unlocked': False,
                    'unlocked_at': None,
                    'progress_percentage': pct,
                    'current_value': b['current'],
                    'target_value': b['target'],
                })

        return {
            'unlocked_badges': unlocked_badges,
            'locked_badges': locked_badges,
        }

    @staticmethod
    def generate_encouraging_messages(user, streak_info, badges_info):
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        target_band = profile.target_overall_band

        cards = [
            {
                'id': 'card_daily_goal',
                'title': "🎯 Ready for Today's Goal?",
                'message': f"Dedicate {profile.daily_goal_minutes} minutes today towards your Band {target_band} goal!",
                'card_type': 'daily_motivation',
                'icon_name': 'emoji_events',
                'accent_color': 'blue',
                'action_label': "Begin Today's Plan",
            },
            {
                'id': 'card_quote',
                'title': '💡 Coach IELTS Quote',
                'message': '"Do not memorize canned answers. Focus on natural cohesion, precise vocabulary, and accurate grammar."',
                'card_type': 'ai_coach_tip',
                'icon_name': 'lightbulb',
                'accent_color': 'purple',
                'action_label': 'Got It',
            }
        ]

        return cards
