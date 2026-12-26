"""Backend-neutral persistence helpers for the grammar feature.

Local environments without ``NEO4J_URI`` keep using the Django ORM. When the
graph backend is enabled, every read/write in this module goes through
``GraphRepository`` or feature-local Cypher so the grammar paths never touch
relational managers.
"""

from __future__ import annotations

from collections import defaultdict

from django.utils import timezone

from django_app.shared.graph import encode_value, get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

from .models import (
    GrammarBreakdown,
    GrammarBreakdownRevision,
    GrammarLessonBreakdown,
    GrammarLessonCategoryModel,
    GrammarMistakeHistory,
    GrammarTopicModel,
    UserGrammarTopicProgress,
)

GRAMMAR_LEARNED_USES = 10


def using_graph() -> bool:
    return graph_backend_enabled()


# -- lesson categories ------------------------------------------------------


def category_exists(category_id) -> bool:
    if using_graph():
        return GraphRepository(GrammarLessonCategoryModel).exists(id=category_id)
    return GrammarLessonCategoryModel.objects.filter(id=category_id).exists()


def category_name_taken(name, *, exclude_id=None) -> bool:
    if using_graph():
        existing = GraphRepository(GrammarLessonCategoryModel).first(name=name)
        return existing is not None and existing.pk != exclude_id
    queryset = GrammarLessonCategoryModel.objects.filter(name=name)
    if exclude_id is not None:
        queryset = queryset.exclude(pk=exclude_id)
    return queryset.exists()


def category_has_topics(category_id) -> bool:
    if using_graph():
        return GraphRepository(GrammarTopicModel).exists(type=category_id)
    return GrammarTopicModel.objects.filter(type=category_id).exists()


def next_category_id(name: str) -> str:
    from django.utils.text import slugify

    base = slugify(name.strip())[:50] or 'lessons'
    candidate = base
    suffix = 2
    while category_exists(candidate):
        tail = f'-{suffix}'
        candidate = f'{base[:50-len(tail)]}{tail}'
        suffix += 1
    return candidate


# -- grammar topics ---------------------------------------------------------


def topic_exists(topic_id) -> bool:
    if using_graph():
        return GraphRepository(GrammarTopicModel).exists(id=topic_id)
    return GrammarTopicModel.objects.filter(id=topic_id).exists()


def next_topic_id(title: str) -> str:
    from django.utils.text import slugify

    slug = slugify(title or 'topic').replace('-', '_')
    base_id = f"g_{slug[:40]}" if slug else "g_grammar_topic"
    candidate_id = base_id
    counter = 1
    while topic_exists(candidate_id):
        candidate_id = f"{base_id}_{counter}"
        counter += 1
    return candidate_id


def list_topics_graph(
    *,
    cefr_level=None,
    category=None,
    lesson_type=None,
    search=None,
    user=None,
    annotate_progress=False,
):
    """Return grammar topics from the graph for the public list API."""
    lookups = {}
    if cefr_level and cefr_level not in ('All', 'all'):
        lookups['cefr_level__iexact'] = cefr_level
    if category and category not in ('All', 'all'):
        lookups['category__iexact'] = category
    if lesson_type and lesson_type.lower() not in ('all', '*'):
        lookups['type__iexact'] = lesson_type

    rows = GraphRepository(GrammarTopicModel).filter(
        order_by=('order_index', 'title'), **lookups
    )
    if search:
        needle = search.lower()

        def matches(row):
            return any(
                needle in (getattr(row, field) or '').lower()
                for field in ('title', 'description', 'category')
            )

        rows = [row for row in rows if matches(row)]

    if annotate_progress and user is not None and getattr(user, 'is_authenticated', False) and rows:
        progress_by_topic = {
            str(progress.topic_id): progress
            for progress in GraphRepository(UserGrammarTopicProgress).filter(
                user=user, topic_id__in=[row.pk for row in rows]
            )
        }
        for row in rows:
            progress = progress_by_topic.get(str(row.pk))
            # Match the ORM Subquery annotations: present on every list row,
            # with None for topics that have no progress row yet.
            row.mastery_percentage = progress.mastery_percentage if progress else None
            row.status = progress.status if progress else None
    return rows


def delete_topic_graph(topic):
    """Delete a topic in graph mode, preserving the vocabulary signal side effect."""
    # The relational pre_delete signal unpublishes vocabulary test categories
    # tied to the lesson. Apply that side effect before the cascade removes the
    # SET_NULL foreign key edge.
    key = row_key(GrammarTopicModel._meta.db_table, [encode_value(topic.pk)])
    get_graph_client().query(
        "MATCH (c:Row:T_django_app_vocabularytestcategory)"
        "-[r:FK {column: 'lesson_id'}]->(t:Row {_key: $key}) "
        "SET c.is_published = false, c.lesson_id = null "
        "DELETE r",
        {'key': key},
    )
    return GraphRepository(GrammarTopicModel).delete(topic)


# -- progress, mistakes and exercise activity -------------------------------


def get_topic_progress(user, topic):
    if using_graph():
        return GraphRepository(UserGrammarTopicProgress).first(user=user, topic=topic)
    return UserGrammarTopicProgress.objects.filter(user=user, topic=topic).first()


def get_or_create_topic_progress(user, topic, defaults=None):
    defaults = defaults or {}
    if using_graph():
        repository = GraphRepository(UserGrammarTopicProgress)
        progress = repository.first(user=user, topic=topic)
        if progress is not None:
            return progress, False
        return repository.create(user=user, topic=topic, **defaults), True
    return UserGrammarTopicProgress.objects.get_or_create(
        user=user, topic=topic, defaults=defaults
    )


def save_topic_progress(progress, *, mastery_percentage, status):
    if using_graph():
        return GraphRepository(UserGrammarTopicProgress).update(
            progress, mastery_percentage=mastery_percentage, status=status
        )
    progress.mastery_percentage = mastery_percentage
    progress.status = status
    progress.save()
    return progress


def weak_topic_progress(user):
    if using_graph():
        return GraphRepository(UserGrammarTopicProgress).filter(
            user=user, mastery_percentage__lt=70.0, select_related=('topic',)
        )
    return UserGrammarTopicProgress.objects.filter(
        user=user, mastery_percentage__lt=70.0
    ).select_related('topic')


def get_or_create_mistake(*, user, category, original_text, defaults):
    """Return ``(mistake, created)`` and increment occurrences on a match."""
    if using_graph():
        repository = GraphRepository(GrammarMistakeHistory)
        mistake = repository.first(
            user=user, category=category, original_text=original_text,
            select_related=('user',),
        )
        if mistake is not None:
            repository.update(mistake, occurrence_count=mistake.occurrence_count + 1)
            return mistake, False
        mistake = repository.create(
            user=user, category=category, original_text=original_text, **defaults
        )
        mistake._state.fields_cache['user'] = user
        return mistake, True

    mistake, created = GrammarMistakeHistory.objects.get_or_create(
        user=user,
        category=category,
        original_text=original_text,
        defaults=defaults,
    )
    if not created:
        mistake.occurrence_count += 1
        mistake.last_seen_at = timezone.now()
        mistake.save()
    return mistake, created


def unresolved_mistake_count(user) -> int:
    if using_graph():
        return GraphRepository(GrammarMistakeHistory).count(user=user, is_resolved=False)
    return GrammarMistakeHistory.objects.filter(user=user, is_resolved=False).count()


# -- grammar breakdowns -----------------------------------------------------


def breakdown_exists(pk) -> bool:
    if using_graph():
        return GraphRepository(GrammarBreakdown).exists(id=pk)
    return GrammarBreakdown.objects.filter(pk=pk).exists()


def create_breakdown(pk, **fields):
    if using_graph():
        return GraphRepository(GrammarBreakdown).create(id=pk, **fields)
    return GrammarBreakdown.objects.create(pk=pk, **fields)


def update_breakdown(item, **fields):
    if using_graph():
        return GraphRepository(GrammarBreakdown).update(item, **fields)
    for field, value in fields.items():
        setattr(item, field, value)
    item.save()
    return item


def delete_breakdown(item) -> None:
    if using_graph():
        GraphRepository(GrammarBreakdown).delete(item)
        return
    item.delete()


def get_or_create_breakdown_revision(breakdown, version, content):
    if using_graph():
        repository = GraphRepository(GrammarBreakdownRevision)
        revision = repository.first(breakdown=breakdown, version=version)
        if revision is not None:
            return revision, False
        return repository.create(
            breakdown=breakdown, version=version, content=content
        ), True
    return GrammarBreakdownRevision.objects.get_or_create(
        breakdown=breakdown, version=version, defaults={'content': content}
    )


def breakdown_has_lesson_references(breakdown) -> bool:
    if using_graph():
        return GraphRepository(GrammarLessonBreakdown).exists(breakdown=breakdown)
    return breakdown.lesson_references.exists()


# -- ChatGPT practice grammar progress --------------------------------------


def _grammar_progress_summary(correct_uses: int) -> dict:
    return {
        'progress_percent': min(100, 100 * correct_uses // GRAMMAR_LEARNED_USES),
        'status': 'learned' if correct_uses >= GRAMMAR_LEARNED_USES else 'learning',
        'distinct_correct_uses': correct_uses,
        'correct_uses_required': GRAMMAR_LEARNED_USES,
    }


def _correct_grammar_examples(items) -> set[str]:
    return {
        ' '.join(usage['original_text'].casefold().split()).rstrip('.!?')
        for item in items
        for usage in item['usages']
        if usage['is_correct']
    }


def grammar_progress_by_topic_graph(user):
    """Graph equivalent of chatgpt_practice.services.grammar_progress_by_topic."""
    from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession

    examples = defaultdict(set)
    sessions = GraphRepository(ChatGPTPracticeSession).filter(
        user=user,
        imported_at__isnull=False,
        report__isnull=False,
        order_by=('-imported_at', '-pk'),
    )
    for session in sessions:
        report = session.report or {}
        for item in report.get('items', []):
            if item.get('kind') == 'grammar':
                examples[item.get('content_id')].update(
                    _correct_grammar_examples([item])
                )
    return defaultdict(
        lambda: _grammar_progress_summary(0),
        {topic_id: _grammar_progress_summary(len(uses)) for topic_id, uses in examples.items()},
    )
