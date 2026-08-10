from django.utils import timezone
from django_app.features.identity.models import StudentProfile
from django_app.features.assessment.models import PlacementDiagnosticResult
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.features.practice.models import PracticeAttempt


class LearningPathEngine:
    """
    Engine generating personalized Today & Tomorrow daily study plans
    based on student profile, target score, weakness profile, SM-2 due flashcards, and grammar progress.
    """
    @staticmethod
    def generate_plans(user):
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        now = timezone.now()
        today_date = now.date()
        tomorrow_date = today_date + timezone.timedelta(days=1)

        diagnostic = PlacementDiagnosticResult.objects.filter(user=user).order_by('-created_at').first()
        memory = UserLearningMemory.objects.filter(user=user).first()

        weak_topics = []
        if memory and memory.weak_grammar_topics:
            weak_topics = list(memory.weak_grammar_topics)
        elif diagnostic and diagnostic.weaknesses:
            weak_topics = list(diagnostic.weaknesses)
        else:
            weak_topics = ['Conditionals & Mixed Clauses', 'Complex Sentence Structures', 'Academic Collocations']

        due_vocab_count = VocabularyMastery.objects.filter(user=user, next_review_at__lte=now).count()
        if due_vocab_count == 0:
            due_vocab_count = 15

        attempts_today = PracticeAttempt.objects.filter(user=user, created_at__date=today_date)
        completed_modules = set(attempts_today.values_list('module_type', flat=True))

        daily_mins = profile.daily_goal_minutes or 30

        today_tasks = [
            {
                'id': 'task_today_vocab',
                'module_type': 'vocabulary',
                'title': 'Spaced Repetition Flashcards',
                'description': f'Review {min(20, max(10, due_vocab_count))} C1/C2 academic vocabulary flashcards.',
                'duration_minutes': 10,
                'target_objective': 'Maintain >85% recall accuracy',
                'is_completed': ('vocabulary' in completed_modules or 'flashcard' in completed_modules),
                'action_route': '/word_bank',
            },
            {
                'id': 'task_today_grammar',
                'module_type': 'grammar',
                'title': f'Grammar Focus: {weak_topics[0]}',
                'description': f'Complete interactive exercises targeting {weak_topics[0]}.',
                'duration_minutes': 10,
                'target_objective': 'Scoring >=80% on targeted exercises',
                'is_completed': 'grammar' in completed_modules,
                'action_route': '/grammar',
            },
            {
                'id': 'task_today_writing',
                'module_type': 'writing',
                'title': 'IELTS Writing Task 2 Practice',
                'description': 'Draft an academic essay response & evaluate with AI Band Examiner.',
                'duration_minutes': 15 if daily_mins >= 45 else 10,
                'target_objective': f'Targeting Band {profile.target_writing_band} Cohesion & Vocabulary',
                'is_completed': 'writing' in completed_modules,
                'action_route': '/writing',
            },
            {
                'id': 'task_today_sentence',
                'module_type': 'sentence_builder',
                'title': 'Sentence Builder Prompt',
                'description': 'Construct advanced complex sentences using active target vocabulary.',
                'duration_minutes': 5,
                'target_objective': 'Use passive voice and conditional clauses',
                'is_completed': 'sentence_builder' in completed_modules,
                'action_route': '/sentence_builder',
            },
        ]

        completed_count = sum(1 for t in today_tasks if t['is_completed'])
        total_count = len(today_tasks)
        completion_pct = round((completed_count / total_count) * 100.0, 1)

        today_plan = {
            'date': today_date.isoformat(),
            'focus_skill': 'Writing & Grammar Remediation',
            'daily_goal_minutes': daily_mins,
            'tasks': today_tasks,
            'total_estimated_minutes': sum(t['duration_minutes'] for t in today_tasks),
            'completed_tasks_count': completed_count,
            'total_tasks_count': total_count,
            'completion_percentage': completion_pct,
        }

        second_weakness = weak_topics[1] if len(weak_topics) > 1 else 'Academic Listening Comprehension'
        tomorrow_tasks = [
            {
                'id': 'task_tom_vocab',
                'module_type': 'vocabulary',
                'title': 'C1 Collocations & Idioms',
                'description': 'Learn 10 new high-frequency IELTS academic collocations.',
                'duration_minutes': 10,
                'target_objective': 'Memorize collocations with contextual examples',
                'is_completed': False,
                'action_route': '/word_bank',
            },
            {
                'id': 'task_tom_speaking',
                'module_type': 'speaking',
                'title': 'Speaking Part 2 Simulation',
                'description': 'Record 2-minute response & get instant AI pronunciation and lexical feedback.',
                'duration_minutes': 10,
                'target_objective': f'Achieve Band {profile.target_speaking_band} fluency & minimal pause time',
                'is_completed': False,
                'action_route': '/speaking',
            },
            {
                'id': 'task_tom_reading',
                'module_type': 'reading',
                'title': 'Academic Reading Passage Practice',
                'description': f'Solve passage exercises focusing on {second_weakness}.',
                'duration_minutes': 15,
                'target_objective': 'Complete passage under 18 minutes',
                'is_completed': False,
                'action_route': '/reading',
            },
        ]

        tomorrow_plan = {
            'date': tomorrow_date.isoformat(),
            'focus_skill': 'Speaking Fluency & Reading Comprehension',
            'daily_goal_minutes': daily_mins,
            'tasks': tomorrow_tasks,
            'total_estimated_minutes': sum(t['duration_minutes'] for t in tomorrow_tasks),
            'completed_tasks_count': 0,
            'total_tasks_count': len(tomorrow_tasks),
            'completion_percentage': 0.0,
        }

        return {
            'today': today_plan,
            'tomorrow': tomorrow_plan,
        }
