"""Graph persistence helpers for vocabulary context quizzes."""

from __future__ import annotations

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import (
    VocabularyContextAnswer,
    VocabularyTestCategory,
    VocabularyTestWord,
)


def using_graph() -> bool:
    return graph_backend_enabled()


def category_words(category, *, order_by=('word', 'id')):
    return GraphRepository(VocabularyTestWord).filter(
        category=category, order_by=order_by,
    )


def category_words_by_id(category_id, *, order_by=('word', 'id')):
    return GraphRepository(VocabularyTestWord).filter(
        category_id=category_id, order_by=order_by,
    )


def attach_word_counts(categories):
    repository = GraphRepository(VocabularyTestWord)
    for category in categories:
        category.word_count = repository.count(category=category)
    return categories


def public_categories(lesson_id=None):
    lookups = {'is_published': True, 'lesson__type': 'vocabulary'}
    if lesson_id is not None:
        lookups['lesson_id'] = lesson_id
    categories = GraphRepository(VocabularyTestCategory).filter(
        order_by=('title', 'id'),
        select_related=('lesson',),
        **lookups,
    )
    attach_word_counts(categories)
    return [category for category in categories if category.word_count > 0]


def get_public_category(pk):
    try:
        rows = GraphRepository(VocabularyTestCategory).filter(
            id=pk,
            is_published=True,
            lesson__type='vocabulary',
            select_related=('lesson',),
            order_by=('title', 'id'),
            limit=1,
        )
    except Exception:
        return None
    if not rows:
        return None
    category = rows[0]
    words = category_words(category)
    category.word_count = len(words)
    if category.word_count == 0:
        return None
    category._graph_words = words
    return category


def admin_categories():
    categories = GraphRepository(VocabularyTestCategory).filter(
        order_by=('title', 'id'),
        select_related=('lesson',),
    )
    return attach_word_counts(categories)


def admin_category(pk):
    from .models import VocabularyTestCategory as Category

    try:
        category = GraphRepository(Category).get_by_pk(pk, select_related=('lesson',))
    except Category.DoesNotExist:
        return None
    words = category_words(category)
    category.word_count = len(words)
    category._graph_words = words
    return category


def find_word_in_category(category_id, pk):
    try:
        return GraphRepository(VocabularyTestWord).get(
            id=pk, category_id=category_id,
        )
    except VocabularyTestWord.DoesNotExist:
        return None


def get_category_for_word_create(category_id):
    try:
        return GraphRepository(VocabularyTestCategory).get_by_pk(category_id)
    except VocabularyTestCategory.DoesNotExist:
        return None


def ensure_context_answer(user, question_id):
    repository = GraphRepository(VocabularyContextAnswer)
    existing = repository.filter(user=user, question_id=question_id, order_by='id', limit=1)
    if existing:
        return existing[0], False
    return repository.create(user=user, question_id=question_id), True
