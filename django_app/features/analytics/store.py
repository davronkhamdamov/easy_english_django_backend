"""Backend-neutral data access for analytics aggregation.

The relational ORM remains the default backend. When ``graph_backend_enabled()``
is true, every helper reads and writes the Neo4j row graph through
``GraphRepository`` and performs feature-local Python aggregation where the
Django ORM would otherwise use annotations or date transforms.
"""

from __future__ import annotations

import datetime as dt
import logging
from datetime import timedelta, timezone as datetime_timezone

from django.db import connection
from django.db.models import Avg, Count, DateTimeField, ExpressionWrapper, F, Max, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from django_app.shared.events.bus import EventBus
from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from django_app.features.assessment.models import MockExamResultModel
from django_app.features.identity.models import StudentProfile
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyMastery

from .models import AnalyticsDailySummary, LearningActivity, LearningEvent

logger = logging.getLogger(__name__)

RECORDED_BAND_SOURCE = 'learner_recorded_band'


def using_graph() -> bool:
    return graph_backend_enabled()


def _local_date(value: dt.datetime | None, user_tz: dt.tzinfo) -> dt.date | None:
    if value is None:
        return None
    if timezone.is_naive(value):
        value = timezone.make_aware(value, dt.timezone.utc)
    return timezone.localtime(value, user_tz).date()


# -- profiles and summaries ---------------------------------------------------


def get_or_create_profile(user):
    if using_graph():
        repository = GraphRepository(StudentProfile)
        profile = repository.first(user=user)
        if profile is not None:
            return profile, False
        return repository.create(user=user), True
    return StudentProfile.objects.get_or_create(user=user)


def get_or_create_daily_summary(user, date_val):
    if using_graph():
        repository = GraphRepository(AnalyticsDailySummary)
        summary = repository.first(user=user, date=date_val, select_related='user')
        if summary is not None:
            return summary, False
        return repository.create(user=user, date=date_val), True
    return AnalyticsDailySummary.objects.get_or_create(user=user, date=date_val)


def save_daily_summary(summary, update_fields=None):
    if using_graph():
        repository = GraphRepository(AnalyticsDailySummary)
        if update_fields:
            changes = {name: getattr(summary, name) for name in update_fields}
            return repository.update(summary, **changes)
        return repository.update(summary)
    if update_fields:
        summary.save(update_fields=update_fields)
    else:
        summary.save()
    return summary


def list_weekly_summaries(user, week_start, week_end):
    if using_graph():
        return GraphRepository(AnalyticsDailySummary).filter(
            user=user,
            date__gte=week_start,
            date__lte=week_end,
            select_related='user',
        )
    return list(AnalyticsDailySummary.objects.filter(user=user, date__range=[week_start, week_end]))


# -- events and activities ----------------------------------------------------


def list_event_feed(user, event_types=None, limit=50, offset=0):
    if using_graph():
        lookups = {'user': user}
        if event_types:
            lookups['event_type__in'] = list(event_types)
        return GraphRepository(LearningEvent).filter(
            order_by=('-created_at',),
            limit=limit,
            offset=offset,
            select_related='user',
            **lookups,
        )
    queryset = LearningEvent.objects.filter(user=user)
    if event_types:
        queryset = queryset.filter(event_type__in=event_types)
    return list(queryset[offset:offset + limit])


def get_or_create_activity(
    user,
    *,
    activity_type,
    module_type,
    duration_seconds,
    client_event_id=None,
):
    defaults = {
        'activity_type': activity_type,
        'module_type': module_type,
        'duration_seconds': duration_seconds,
    }
    if using_graph():
        repository = GraphRepository(LearningActivity)
        if client_event_id:
            existing = repository.first(user=user, client_event_id=client_event_id)
            if existing is not None:
                return existing, False
        activity = repository.create(
            user=user,
            client_event_id=client_event_id,
            **defaults,
        )
        return activity, True
    if client_event_id:
        return LearningActivity.objects.get_or_create(
            user=user, client_event_id=client_event_id, defaults=defaults
        )
    activity = LearningActivity.objects.create(user=user, **defaults)
    return activity, True


def log_recorded_band_attempt(user, skill, band, event_id):
    """Record a learner-reported writing/speaking band exactly once."""
    if not using_graph():
        from django_app.features.practice.services import PracticeAttemptService

        return PracticeAttemptService.log_attempt(
            user=user,
            module_type=skill,
            score=band,
            max_score=9,
            band_score=float(band),
            metadata={'source': RECORDED_BAND_SOURCE},
            client_event_id=event_id,
        )

    repository = GraphRepository(PracticeAttempt)
    existing = repository.first(user=user, client_event_id=event_id)
    if existing is not None:
        return existing

    band_value = float(band)
    accuracy_rate = round((band_value / 9.0) * 100.0, 2)
    metadata = {'source': RECORDED_BAND_SOURCE}
    attempt = repository.create(
        user=user,
        module_type=skill,
        practice_type=skill,
        skill=skill,
        score=band_value,
        max_score=9.0,
        accuracy_rate=accuracy_rate,
        band_score=band_value,
        correct_answers=0,
        total_questions=0,
        time_spent_seconds=0,
        weakness_tags=[],
        metadata=metadata,
        client_event_id=event_id,
    )

    from .services import AnalyticsService

    AnalyticsService.schedule_daily_summary(user.pk, timezone.localdate())

    try:
        profile, _ = get_or_create_profile(user)
        GraphRepository(StudentProfile).update(
            profile, last_active_date=timezone.now().date()
        )
    except Exception:
        logger.exception('Failed to update student last-active date')

    try:
        EventBus.publish(
            event_type='practice_completed',
            user=user,
            module_type=skill,
            content_id=str(metadata.get('content_id', '')),
            payload={
                'attempt_id': str(attempt.id),
                'score': band_value,
                'max_score': 9.0,
                'accuracy_rate': accuracy_rate,
                'band_score': band_value,
                'skill': skill,
                'time_spent_seconds': 0,
                'weakness_tags': [],
            },
        )
    except Exception:
        logger.exception('Failed to publish practice completion event')

    return attempt


# -- daily summary inputs -----------------------------------------------------


def build_daily_summary_metrics(user, start, end):
    if using_graph():
        attempts = GraphRepository(PracticeAttempt).filter(
            user=user, created_at__gte=start, created_at__lt=end
        )
        activities = GraphRepository(LearningActivity).filter(
            user=user, occurred_at__gte=start, occurred_at__lt=end
        )
        mocks = GraphRepository(MockExamResultModel).filter(
            user=user, created_at__gte=start, created_at__lt=end
        )
        accuracies = [
            float(attempt.accuracy_rate)
            for attempt in attempts
            if attempt.accuracy_rate is not None
        ]
        bands = [
            float(attempt.band_score)
            for attempt in attempts
            if attempt.band_score is not None
        ]
        return {
            'total_practice_attempts': len(attempts),
            'attempt_duration': sum(int(attempt.time_spent_seconds or 0) for attempt in attempts),
            'accuracy': (sum(accuracies) / len(accuracies)) if accuracies else None,
            'best_band': max(bands) if bands else None,
            'modules_practiced': list(
                dict.fromkeys(attempt.module_type for attempt in attempts if attempt.module_type)
            ),
            'skills_practiced': list(
                dict.fromkeys(attempt.skill for attempt in attempts if attempt.skill)
            ),
            'activity_duration': sum(int(activity.duration_seconds or 0) for activity in activities),
            'activity_count': len(activities),
            'mock_duration': sum(int(mock.time_taken_seconds or 0) for mock in mocks),
            'mock_exam_count': len(mocks),
            'vocabulary_reviewed_count': sum(
                1
                for activity in activities
                if activity.activity_type == 'review_completed'
                and activity.module_type == 'vocabulary'
            ),
        }

    attempts = PracticeAttempt.objects.filter(
        user=user, created_at__gte=start, created_at__lt=end
    )
    aggregates = attempts.aggregate(
        count=Count('id'),
        duration=Sum('time_spent_seconds'),
        accuracy=Avg('accuracy_rate'),
        best_band=Max('band_score'),
    )
    activities = LearningActivity.objects.filter(
        user=user, occurred_at__gte=start, occurred_at__lt=end
    )
    mocks = MockExamResultModel.objects.filter(
        user=user, created_at__gte=start, created_at__lt=end
    )
    return {
        'total_practice_attempts': aggregates['count'] or 0,
        'attempt_duration': aggregates['duration'] or 0,
        'accuracy': aggregates['accuracy'],
        'best_band': aggregates['best_band'],
        'modules_practiced': list(
            attempts.exclude(module_type='').values_list('module_type', flat=True).distinct()
        ),
        'skills_practiced': list(
            attempts.exclude(skill='').values_list('skill', flat=True).distinct()
        ),
        'activity_duration': activities.aggregate(duration=Sum('duration_seconds'))['duration'] or 0,
        'activity_count': activities.count(),
        'mock_duration': mocks.aggregate(duration=Sum('time_taken_seconds'))['duration'] or 0,
        'mock_exam_count': mocks.count(),
        'vocabulary_reviewed_count': activities.filter(
            activity_type='review_completed', module_type='vocabulary'
        ).count(),
    }


# -- dashboard overview inputs ------------------------------------------------


def get_recent_mock_exam(user):
    if using_graph():
        rows = GraphRepository(MockExamResultModel).filter(
            user=user, order_by='-created_at', limit=1
        )
        return rows[0] if rows else None
    return MockExamResultModel.objects.filter(user=user).order_by('-created_at').first()


def count_mastered_words(user):
    if using_graph():
        rows = GraphRepository(VocabularyMastery).filter(user=user, mastery_level__gte=3)
        return len({row.word_item_id for row in rows})
    return (
        VocabularyMastery.objects.filter(user=user, mastery_level__gte=3)
        .values('word_item_id')
        .distinct()
        .count()
    )


def count_completed_grammar(user):
    from django_app.features.grammar.models import UserGrammarTopicProgress

    if using_graph():
        return GraphRepository(UserGrammarTopicProgress).count(
            user=user, status__in=['mastered', 'completed']
        )
    return UserGrammarTopicProgress.objects.filter(
        user=user, status__in=['mastered', 'completed']
    ).count()


def learning_time_between(user, start, end):
    if using_graph():
        attempts = GraphRepository(PracticeAttempt).filter(
            user=user, created_at__gte=start, created_at__lt=end
        )
        activities = GraphRepository(LearningActivity).filter(
            user=user, occurred_at__gte=start, occurred_at__lt=end
        )
        mocks = GraphRepository(MockExamResultModel).filter(
            user=user, created_at__gte=start, created_at__lt=end
        )
        return (
            sum(int(attempt.time_spent_seconds or 0) for attempt in attempts)
            + sum(int(activity.duration_seconds or 0) for activity in activities)
            + sum(int(mock.time_taken_seconds or 0) for mock in mocks)
        )
    attempts = PracticeAttempt.objects.filter(
        user=user, created_at__gte=start, created_at__lt=end
    )
    activities = LearningActivity.objects.filter(
        user=user, occurred_at__gte=start, occurred_at__lt=end
    )
    mocks = MockExamResultModel.objects.filter(
        user=user, created_at__gte=start, created_at__lt=end
    )
    return (
        (attempts.aggregate(total=Sum('time_spent_seconds'))['total'] or 0)
        + (activities.aggregate(total=Sum('duration_seconds'))['total'] or 0)
        + (mocks.aggregate(total=Sum('time_taken_seconds'))['total'] or 0)
    )


def daily_activity_for_year(user, year_from, next_year_from, user_tz, offset_minutes):
    activity_by_day: dict[str, dict[str, int]] = {}

    if using_graph():
        records = [
            (attempt.created_at, attempt.time_spent_seconds)
            for attempt in GraphRepository(PracticeAttempt).filter(
                user=user, created_at__gte=year_from, created_at__lt=next_year_from
            )
        ]
        records.extend(
            (activity.occurred_at, activity.duration_seconds)
            for activity in GraphRepository(LearningActivity).filter(
                user=user, occurred_at__gte=year_from, occurred_at__lt=next_year_from
            )
        )
        records.extend(
            (mock.created_at, mock.time_taken_seconds)
            for mock in GraphRepository(MockExamResultModel).filter(
                user=user, created_at__gte=year_from, created_at__lt=next_year_from
            )
        )
        for happened_at, duration in records:
            local_day = _local_date(happened_at, user_tz)
            if local_day is None:
                continue
            current = activity_by_day.setdefault(
                local_day.isoformat(), {'duration_seconds': 0, 'activity_count': 0}
            )
            current['duration_seconds'] += int(duration or 0)
            current['activity_count'] += 1
        return activity_by_day

    attempt_days = PracticeAttempt.objects.filter(
        user=user, created_at__gte=year_from, created_at__lt=next_year_from
    )
    other_days = LearningActivity.objects.filter(
        user=user, occurred_at__gte=year_from, occurred_at__lt=next_year_from
    )
    exam_days = MockExamResultModel.objects.filter(
        user=user, created_at__gte=year_from, created_at__lt=next_year_from
    )

    def accumulate_days(queryset, date_field, duration_field):
        if connection.vendor == 'sqlite':
            # SQLite's timezone UDF cannot resolve Django's fixed-offset names.
            for occurred_at, duration in queryset.values_list(date_field, duration_field):
                local_day = timezone.localtime(occurred_at, user_tz).date().isoformat()
                current = activity_by_day.setdefault(
                    local_day, {'duration_seconds': 0, 'activity_count': 0}
                )
                current['duration_seconds'] += duration or 0
                current['activity_count'] += 1
            return
        # PostgreSQL rejects Django's fixed-offset timezone names (e.g. +0500)
        # in AT TIME ZONE. Shift the timestamp by the requested offset first,
        # then truncate in UTC, which PostgreSQL accepts consistently.
        local_timestamp = ExpressionWrapper(
            F(date_field) + timedelta(minutes=offset_minutes),
            output_field=DateTimeField(),
        )
        rows = queryset.annotate(
            local_timestamp=local_timestamp,
        ).annotate(
            day=TruncDate('local_timestamp', tzinfo=datetime_timezone.utc)
        ).values('day').annotate(
            duration=Sum(duration_field), count=Count('id')
        )
        for row in rows:
            key = row['day'].isoformat()
            current = activity_by_day.setdefault(
                key, {'duration_seconds': 0, 'activity_count': 0}
            )
            current['duration_seconds'] += row['duration'] or 0
            current['activity_count'] += row['count']

    accumulate_days(attempt_days, 'created_at', 'time_spent_seconds')
    accumulate_days(other_days, 'occurred_at', 'duration_seconds')
    accumulate_days(exam_days, 'created_at', 'time_taken_seconds')
    return activity_by_day


def active_user_ids_between(start, end):
    if using_graph():
        user_ids = set()
        for model, field in (
            (PracticeAttempt, 'created_at'),
            (LearningActivity, 'occurred_at'),
            (MockExamResultModel, 'created_at'),
        ):
            rows = GraphRepository(model).filter(
                **{f'{field}__gte': start, f'{field}__lt': end}
            )
            user_ids.update(row.user_id for row in rows)
        return user_ids

    active_user_ids = set(
        PracticeAttempt.objects.filter(
            created_at__gte=start, created_at__lt=end
        ).values_list('user_id', flat=True).distinct()
    )
    active_user_ids.update(
        LearningActivity.objects.filter(
            occurred_at__gte=start, occurred_at__lt=end
        ).values_list('user_id', flat=True).distinct()
    )
    active_user_ids.update(
        MockExamResultModel.objects.filter(
            created_at__gte=start, created_at__lt=end
        ).values_list('user_id', flat=True).distinct()
    )
    return active_user_ids
