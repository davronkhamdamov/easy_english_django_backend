"""Backend-neutral persistence helpers for Daily Quest, streaks, and schedules.

Local environments without ``NEO4J_URI`` keep using the Django ORM. When the
graph backend is enabled (VPS Aura deployment or opt-in graph tests), every
daily-quest read and write goes through ``GraphRepository`` / feature-local
Cypher. Queries that need reverse relations, aggregations, or date transforms
are implemented with repository filters and Python, or small Cypher helpers.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta

from django.utils import timezone

from django_app.shared.graph import encode_value, get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import (
    MockExamPaperModel,
    MockExamQuestionModel,
    MockExamResultModel,
    MockExamSectionModel,
)
from django_app.features.identity.models import StudentProfile, User
from django_app.features.practice.models import PracticeAttempt, PracticeContent
from django_app.features.reading.models import ReadingLessonModel

from .models import DailyQuestRecord, DailyQuestSchedule, UserStreak


def using_graph() -> bool:
    return graph_backend_enabled()


def _user_pk(user):
    return getattr(user, 'pk', user)


def _day_start(day):
    """Return the current-timezone start of a calendar day as an aware datetime."""
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_current_timezone())


# -- DailyQuestSchedule -----------------------------------------------------


def get_schedule(target_date):
    if using_graph():
        return GraphRepository(DailyQuestSchedule).first(date=target_date)
    return DailyQuestSchedule.objects.filter(date=target_date).first()


def schedules_between(start_date, end_date):
    if using_graph():
        return GraphRepository(DailyQuestSchedule).filter(
            date__gte=start_date,
            date__lte=end_date,
            order_by='-date',
        )
    return DailyQuestSchedule.objects.filter(date__gte=start_date, date__lte=end_date)


def upsert_schedule(target_date, defaults):
    if using_graph():
        repository = GraphRepository(DailyQuestSchedule)
        schedule = repository.first(date=target_date)
        if schedule is None:
            return repository.create(date=target_date, **defaults), True
        return repository.update(schedule, **defaults), False
    return DailyQuestSchedule.objects.update_or_create(
        date=target_date,
        defaults=defaults,
    )


def delete_schedule(target_date):
    if using_graph():
        repository = GraphRepository(DailyQuestSchedule)
        schedule = repository.first(date=target_date)
        if schedule is not None:
            repository.delete(schedule)
        return
    DailyQuestSchedule.objects.filter(date=target_date).delete()


# -- DailyQuestRecord -------------------------------------------------------


def get_quest(user, target_date):
    if using_graph():
        return GraphRepository(DailyQuestRecord).first(
            user_id=_user_pk(user),
            date=target_date,
        )
    return DailyQuestRecord.objects.filter(user=user, date=target_date).first()


def get_or_create_quest(user, target_date, defaults):
    if using_graph():
        user_id = _user_pk(user)
        with get_graph_client().atomic() as client:
            # Neo4j holds the user's write lock until this transaction ends.
            rows = client.query(
                "MATCH (u:Row:T_django_app_user {_key: $key}) "
                "SET u._daily_quest_lock = true REMOVE u._daily_quest_lock "
                "RETURN count(u) AS matched",
                {'key': row_key(User._meta.db_table, [encode_value(user_id)])},
            )
            if not rows[0]['matched']:
                raise User.DoesNotExist('Cannot assign a daily quest without a stored user')

            repository = GraphRepository(DailyQuestRecord, client=client)
            quest = repository.first(user_id=user_id, date=target_date)
            if quest is not None:
                return quest, False
            return repository.create(user_id=user_id, date=target_date, **defaults), True
    return DailyQuestRecord.objects.get_or_create(
        user=user,
        date=target_date,
        defaults=defaults,
    )


def lock_quest(quest):
    """Reload the quest under a row lock on the ORM; a no-op on the graph."""
    if using_graph():
        return quest
    return DailyQuestRecord.objects.select_for_update().get(pk=quest.pk)


def update_quest(quest, **changes):
    if using_graph():
        return GraphRepository(DailyQuestRecord).update(quest, **changes)
    for key, value in changes.items():
        setattr(quest, key, value)
    update_fields = list(changes)
    if 'updated_at' not in update_fields:
        update_fields.append('updated_at')
    quest.save(update_fields=update_fields)
    return quest


def update_pending_quests(target_date, **changes):
    """Apply the same schedule changes to every uncompleted quest on a date."""
    if using_graph():
        properties = {}
        for key, value in changes.items():
            field = DailyQuestRecord._meta.get_field(key)
            properties[field.column] = encode_value(value)
        rows = GraphRepository(DailyQuestRecord).client.query(
            "MATCH (n:Row:T_django_app_dailyquestrecord) "
            "WHERE n.date = $date AND coalesce(n.is_completed, false) = false "
            "SET n += $props "
            "REMOVE n._hash "
            "RETURN count(n) AS updated",
            {'date': target_date.isoformat(), 'props': properties},
        )
        return int(rows[0]['updated']) if rows else 0
    return DailyQuestRecord.objects.filter(
        date=target_date,
        is_completed=False,
    ).update(**changes)


def solved_records_for_day(target_date, limit=50):
    if using_graph():
        return GraphRepository(DailyQuestRecord).filter(
            date=target_date,
            is_completed=True,
            order_by='-completed_at',
            limit=limit,
            select_related='user',
        )
    return list(
        DailyQuestRecord.objects.filter(
            date=target_date,
            is_completed=True,
        )
        .select_related('user')
        .order_by('-completed_at')[:limit]
    )


def completed_quest_counts(start_date, end_date):
    if using_graph():
        records = GraphRepository(DailyQuestRecord).filter(
            date__gte=start_date,
            date__lte=end_date,
            is_completed=True,
        )
        counts: dict = {}
        for record in records:
            counts[record.date] = counts.get(record.date, 0) + 1
        return counts
    from django.db.models import Count

    rows = (
        DailyQuestRecord.objects.filter(
            date__gte=start_date,
            date__lte=end_date,
            is_completed=True,
        )
        .values('date')
        .annotate(solved_count=Count('id'))
    )
    return {row['date']: row['solved_count'] for row in rows}


def completed_quest_dates(user, start_date, end_date):
    if using_graph():
        records = GraphRepository(DailyQuestRecord).filter(
            user_id=_user_pk(user),
            date__gte=start_date,
            date__lte=end_date,
            is_completed=True,
        )
        return {record.date for record in records}
    return set(
        DailyQuestRecord.objects.filter(
            user=user,
            date__gte=start_date,
            date__lte=end_date,
            is_completed=True,
        ).values_list('date', flat=True)
    )


def matching_daily_quest_submission(quest):
    """Return whether a graded mock submission satisfied the quest."""
    schedule = get_schedule(quest.date)
    requires_daily_paper = bool(quest.target_id or (schedule and schedule.questions))
    if using_graph():
        lookups = {'user_id': _user_pk(quest.user_id)}
        if requires_daily_paper:
            lookups['exam_paper_id'] = f'daily-quest-{quest.date.isoformat()}'
        results = GraphRepository(MockExamResultModel).filter(
            created_at__gte=_day_start(quest.date),
            created_at__lt=_day_start(quest.date + timedelta(days=1)),
            **lookups,
        )
    else:
        results = MockExamResultModel.objects.filter(
            user=quest.user,
            created_at__date=quest.date,
        )
        if requires_daily_paper:
            results = results.filter(exam_paper_id=f'daily-quest-{quest.date.isoformat()}')

    for result in results:
        ids = [
            str(question.get('id', ''))
            for question in (result.all_questions or [])
            if question.get('skill') == quest.quest_type
        ]
        # Use the server-graded score for the assigned skill. Unanswered
        # questions remain in the denominator; exactly 50% does not pass.
        correct_count = getattr(result, f'{quest.quest_type}_raw_score', 0)
        if ids and correct_count * 2 > len(ids):
            return True
    return False


# -- UserStreak -------------------------------------------------------------


def get_or_create_streak(user, defaults=None):
    defaults = defaults or {}
    if using_graph():
        repository = GraphRepository(UserStreak)
        streak = repository.first(user_id=_user_pk(user))
        if streak is not None:
            return streak, False
        return repository.create(user_id=_user_pk(user), **defaults), True
    return UserStreak.objects.get_or_create(user=user, defaults=defaults)


def lock_streak(streak):
    if using_graph():
        return streak
    return UserStreak.objects.select_for_update().get(pk=streak.pk)


def update_streak(streak, **changes):
    if using_graph():
        return GraphRepository(UserStreak).update(streak, **changes)
    for key, value in changes.items():
        setattr(streak, key, value)
    streak.save()
    return streak


def count_active_streaks():
    if using_graph():
        return GraphRepository(UserStreak).count(current_streak__gt=0)
    return UserStreak.objects.filter(current_streak__gt=0).count()


def practice_attempt_dates(user, start_date, end_date):
    if using_graph():
        attempts = GraphRepository(PracticeAttempt).filter(
            user_id=_user_pk(user),
            created_at__gte=_day_start(start_date),
            created_at__lt=_day_start(end_date + timedelta(days=1)),
        )
        return {
            attempt.created_at.date()
            for attempt in attempts
            if attempt.created_at is not None and start_date <= attempt.created_at.date() <= end_date
        }
    return set(
        PracticeAttempt.objects.filter(
            user=user,
            created_at__date__gte=start_date,
            created_at__date__lte=end_date,
        ).values_list('created_at__date', flat=True)
    )


def update_last_active_date(user, target_date):
    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user_id=_user_pk(user))
        if profile is None:
            return repository.create(
                user_id=_user_pk(user),
                last_active_date=target_date,
            )
        return repository.update(profile, last_active_date=target_date)
    profile, _ = StudentProfile.objects.get_or_create(user=user)
    profile.last_active_date = target_date
    profile.save(update_fields=['last_active_date'])
    return profile


# -- Daily quest content resolution -----------------------------------------


def get_published_practice_content(content_id):
    if using_graph():
        return GraphRepository(PracticeContent).first(
            id=content_id,
            is_published=True,
        )
    return PracticeContent.objects.filter(id=content_id, is_published=True).first()


def create_library_practice_content(content_id, **fields):
    """Create a PracticeContent row; return ``None`` when the write does not land.

    Mirrors the best-effort library sync in the admin schedule endpoint, where
    an existing row or persistence error is swallowed and ``target_id`` stays
    unset.
    """
    if using_graph():
        repository = GraphRepository(PracticeContent)
        if repository.exists(id=content_id):
            return None
        try:
            return repository.create(id=content_id, **fields)
        except Exception:
            return None
    try:
        return PracticeContent.objects.create(id=content_id, **fields)
    except Exception:
        return None


def catalog_papers():
    """Return every test paper the daily quest can fall back to.

    The ORM path delegates to the assessment catalog helpers. The graph path
    reproduces the same paper shapes from ``GraphRepository`` without touching
    the ORM so daily-quest resolution stays backend-neutral.
    """
    if using_graph():
        return (
            _graph_mock_exam_papers()
            + _graph_practice_papers()
            + _graph_reading_lesson_papers()
        )
    from django_app.features.assessment.serializers import MockExamPaperSerializer
    from django_app.features.assessment.views import MockExamViewSet

    papers = list(MockExamPaperSerializer(MockExamPaperModel.objects.all(), many=True).data)
    papers += MockExamViewSet._practice_papers()
    papers += MockExamViewSet._reading_lesson_papers()
    return papers


def _graph_mock_exam_papers():
    papers = GraphRepository(MockExamPaperModel).all(order_by='id')
    paper_ids = [paper.id for paper in papers]
    sections = (
        GraphRepository(MockExamSectionModel).filter(paper__in=paper_ids)
        if paper_ids
        else []
    )
    section_ids = [section.id for section in sections]
    questions = (
        GraphRepository(MockExamQuestionModel).filter(section__in=section_ids)
        if section_ids
        else []
    )
    questions_by_section: dict = {}
    for question in questions:
        questions_by_section.setdefault(question.section_id, []).append(question)
    sections_by_paper: dict = {}
    for section in sections:
        sections_by_paper.setdefault(section.paper_id, []).append(section)

    result = []
    for paper in papers:
        section_payloads = []
        for section in sorted(
            sections_by_paper.get(paper.id, []),
            key=lambda item: item.id,
        ):
            section_questions = sorted(
                questions_by_section.get(section.id, []),
                key=lambda item: (item.order_index, item.id),
            )
            section_payloads.append({
                'id': section.id,
                'paper': paper.id,
                'skill': section.skill,
                'title': section.title,
                'time_limit_minutes': section.time_limit_minutes,
                'passages': section.passages,
                'audio_url': section.audio_url,
                'transcript': section.transcript,
                'questions': [
                    {
                        'id': question.id,
                        'section': section.id,
                        'order_index': question.order_index,
                        'question_type': question.question_type,
                        'prompt': question.prompt,
                        'options': question.options,
                        'correct_answer': question.correct_answer,
                        'explanation': question.explanation,
                        'passage_id': question.passage_id,
                        'section_number': question.section_number,
                    }
                    for question in section_questions
                ],
            })
        result.append({
            'id': paper.id,
            'title': paper.title,
            'exam_type': paper.exam_type,
            'description': paper.description,
            'difficulty': paper.difficulty,
            'created_at': paper.created_at.isoformat() if paper.created_at else None,
            'sections': section_payloads,
        })
    return result


def _graph_reading_lesson_papers(exam_type='academic'):
    """Graph equivalent of ``MockExamViewSet._reading_lesson_papers``."""
    papers = []
    for lesson in GraphRepository(ReadingLessonModel).all(order_by='created_at'):
        questions = []
        raw_questions = lesson.questions_data if isinstance(lesson.questions_data, list) else []
        for index, question in enumerate(raw_questions, 1):
            if not isinstance(question, dict):
                continue
            questions.append({
                'id': str(question.get('id') or f'{lesson.pk}-q{index}'),
                'order_index': question.get('order_index') or question.get('question_number') or index,
                'question_type': question.get('question_type') or question.get('type') or 'multiple_choice',
                'prompt': question.get('prompt') or question.get('question_text') or question.get('question') or '',
                'options': question.get('options') or [],
                'correct_answer': question.get('correct_answer') or question.get('answer') or '',
                'explanation': question.get('explanation') or '',
            })
        papers.append({
            'id': f'reading-{lesson.pk}', 'title': lesson.title,
            'exam_type': exam_type, 'description': 'Reading practice',
            'difficulty': lesson.cefr_level or 'Medium',
            'duration_minutes': 20, 'total_questions': len(questions),
            'sections': [{
                'id': f'reading-{lesson.pk}-section', 'skill': 'reading',
                'title': lesson.title, 'time_limit_minutes': 20, 'questions': [],
                'passages': [{
                    'id': str(lesson.pk), 'title': lesson.title,
                    'content': lesson.passage_text or '', 'section_number': 1,
                    'questions': questions,
                }],
            }],
        })
    return papers


def _graph_practice_papers(exam_type='academic', module=None):
    """Graph equivalent of ``MockExamViewSet._practice_papers``.

    Kept in sync with the assessment catalog; both must produce identical paper
    shapes and ids until the assessment feature exposes a graph-neutral helper.
    """
    items = [
        item.as_payload()
        for item in GraphRepository(PracticeContent).filter(
            is_published=True,
            order_by=('module', 'title', 'id'),
        )
    ]
    grouped = {}
    supported_modules = {'reading', 'listening', 'writing', 'speaking'}
    for item in items:
        skill = str(item.get('module') or '').lower()
        item_exam_type = str(item.get('exam_type') or item.get('examType') or 'academic').lower().replace('-', '_')
        if item_exam_type == 'generaltraining':
            item_exam_type = 'general_training'
        if skill not in supported_modules or item_exam_type != exam_type:
            continue
        if module and skill != module:
            continue
        test_name = item.get('test_name') or item.get('testName')
        test_number = item.get('test_number') or item.get('testNumber')
        # Items without test metadata remain individually available instead of
        # being silently lost from the mobile exam catalog.
        group_key = test_name or (f"test-{test_number}" if test_number else f"item-{item.get('id')}")
        paper = grouped.setdefault(group_key, {
            'id': f"practice-{group_key.lower().replace(' ', '-')}",
            'title': test_name or item.get('title') or 'IELTS Practice',
            'exam_type': item_exam_type,
            'description': item.get('test_series') or item.get('testSeries') or 'Practice content',
            'difficulty': item.get('difficulty') or 'Medium',
            'sections': [],
            'duration_minutes': 0,
            'total_questions': 0,
        })
        questions = item.get('questions') or []
        if not isinstance(questions, list):
            questions = []
        normalized_questions = []
        for index, question in enumerate(questions, start=1):
            if not isinstance(question, dict):
                continue
            normalized_questions.append({
                'id': str(question.get('id') or f"{item.get('id')}-q{index}"),
                'order_index': question.get('order_index') or question.get('orderIndex') or question.get('question_number') or index,
                'section_number': question.get('section_number') or question.get('sectionNumber') or question.get('part') or index,
                'question_type': question.get('question_type') or question.get('questionType') or question.get('type') or item.get('question_type') or item.get('questionType') or 'multiple_choice',
                'prompt': question.get('prompt') or question.get('question_text') or question.get('questionText') or question.get('text') or '',
                'options': question.get('options') or question.get('answer_options') or question.get('choices') or [],
                'correct_answer': question.get('correct_answer') or question.get('correctAnswer') or question.get('answer') or '',
                'explanation': question.get('explanation') or '',
            })
        if not normalized_questions and (item.get('question_prompt') or item.get('questionPrompt')):
            prompt_text = item.get('question_prompt') or item.get('questionPrompt') or ''
            if skill in {'writing', 'speaking'} and item.get('title'):
                prompt_text = f"{item['title']}\n\n{prompt_text}"
            if skill == 'speaking':
                cue_points = item.get('cue_card_points') or item.get('cueCardPoints') or []
                if cue_points:
                    prompt_text += '\n\n' + '\n'.join(f"• {point}" for point in cue_points)
            normalized_questions = [{
                'id': str(item.get('id')),
                'order_index': 1,
                'section_number': 2 if skill == 'speaking' else 1,
                'question_type': item.get('question_type') or item.get('questionType') or 'multiple_choice',
                'prompt': prompt_text,
                'options': [],
                'correct_answer': '',
                'explanation': '',
            }]
        section = next((s for s in paper['sections'] if s['skill'] == skill), None)
        if section is None:
            section = {
                'id': f"{paper['id']}-{skill}",
                'skill': skill,
                'title': f"{skill.title()} Practice",
                'time_limit_minutes': 0,
                'passages': [],
                'questions': [],
                'audio_url': '',
                'transcript': '',
            }
            paper['sections'].append(section)
        item_questions = normalized_questions
        if skill == 'reading':
            passage_content = next((item.get(key) for key in (
                'passage_text', 'passageText', 'passage_content', 'passageContent',
                'content', 'text', 'body'
            ) if isinstance(item.get(key), str) and item.get(key).strip()), '')
            section['passages'].append({
                'id': str(item.get('id')),
                'title': item.get('title') or 'Reading passage',
                'content': passage_content,
                'section_number': len(section['passages']) + 1,
                'questions': item_questions,
            })
        else:
            section['questions'].extend(item_questions)
        section['time_limit_minutes'] += int(item.get('duration_mins') or item.get('durationMins') or 0)
        section['audio_url'] = section['audio_url'] or item.get('audio_url') or item.get('audioUrl') or ''
        section['transcript'] = section['transcript'] or item.get('transcript') or ''
        paper['duration_minutes'] += int(item.get('duration_mins') or item.get('durationMins') or 0)
        paper['total_questions'] += len(item_questions)
    return list(grouped.values())
