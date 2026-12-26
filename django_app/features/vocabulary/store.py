"""Backend-neutral reads/writes for the vocabulary feature.

Local development and the existing relational test suite keep using the Django
ORM. When ``graph_backend_enabled()`` is true (the VPS Aura deployment), every
vocabulary read and write here goes through ``GraphRepository``/Cypher instead
of Django managers, including the related activity and practice-session rows
the vocabulary endpoints touch.
"""

from __future__ import annotations

import uuid

from django.utils import timezone
from rest_framework.exceptions import ValidationError

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import (
    VocabularyEdge,
    VocabularyKnowledgeNode,
    VocabularyMastery,
    WordBankItem,
)

PERSONAL_MASTERY_FIELDS = (
    'mastery_level',
    'interval_days',
    'easiness_factor',
    'repetition_count',
    'last_reviewed_at',
    'next_review_at',
)

_WORD_LIST_FIELDS = (
    'collocations',
    'synonyms',
    'antonyms',
    'grammatical_forms',
    'idioms',
    'phrasal_verbs',
)


def using_graph() -> bool:
    return graph_backend_enabled()


# -- Word Bank / Mastery helpers -------------------------------------------------


def is_visible_word(item: WordBankItem, user) -> bool:
    return item.owner_id is None or str(item.owner_id) == str(getattr(user, 'pk', user))


def attach_personal_fields(item: WordBankItem, mastery) -> WordBankItem:
    for field in PERSONAL_MASTERY_FIELDS:
        value = getattr(mastery, field, None) if mastery is not None else None
        setattr(item, f'personal_{field}', value)
    return item


def _visible_word_rows(user, word__iexact=None):
    repository = GraphRepository(WordBankItem)
    lookups = {}
    if word__iexact is not None:
        lookups['word__iexact'] = word__iexact
    catalog = repository.filter(owner__isnull=True, order_by=('word', 'id'), **lookups)
    personal = repository.filter(owner=user, order_by=('word', 'id'), **lookups)
    rows = catalog + personal
    rows.sort(key=lambda item: (item.word, str(item.pk)))
    return rows


def search_words_graph(user, query='', cefr='', limit=50):
    repository = GraphRepository(WordBankItem)
    rows = []
    for owner_lookup in ({'owner__isnull': True}, {'owner': user}):
        lookups = dict(owner_lookup)
        if query:
            lookups['word__icontains'] = query
        if cefr:
            lookups['cefr_level'] = cefr
        rows.extend(repository.filter(order_by=('word', 'id'), **lookups))
    rows.sort(key=lambda item: (item.word, str(item.pk)))
    return rows[:limit] if limit else rows


def list_saved_items(user, due_before=None):
    lookups = {'user': user, 'meaning_index': 0}
    if due_before is not None:
        lookups['next_review_at__lte'] = due_before
    masteries = GraphRepository(VocabularyMastery).filter(
        order_by='id',
        select_related=('word_item',),
        **lookups,
    )
    pairs = []
    for mastery in masteries:
        item = getattr(mastery, 'word_item', None)
        if item is None or not is_visible_word(item, user):
            continue
        attach_personal_fields(item, mastery)
        pairs.append((item, mastery))
    pairs.sort(key=lambda pair: (pair[0].word, str(pair[0].pk)))
    return pairs


def list_saved_words(user, due_before=None):
    return [item for item, _ in list_saved_items(user, due_before=due_before)]


def saved_word_for_user(user, pk):
    try:
        masteries = GraphRepository(VocabularyMastery).filter(
            user=user,
            meaning_index=0,
            word_item_id=pk,
            select_related=('word_item',),
            order_by='id',
            limit=1,
        )
    except Exception:
        return None, None
    if not masteries:
        return None, None
    mastery = masteries[0]
    item = getattr(mastery, 'word_item', None)
    if item is None or not is_visible_word(item, user):
        return None, None
    attach_personal_fields(item, mastery)
    return item, mastery


def find_visible_word_by_pk(user, pk):
    repository = GraphRepository(WordBankItem)
    try:
        rows = repository.filter(id=pk, owner__isnull=True, order_by=('word', 'id'), limit=1)
        if rows:
            return rows[0]
        rows = repository.filter(id=pk, owner=user, order_by=('word', 'id'), limit=1)
        return rows[0] if rows else None
    except Exception:
        return None


def save_word(user, *, raw_word, item_id, meanings, examples, data):
    """Mirror ``WordBankViewSet.create`` against the graph row store."""
    repository = GraphRepository(WordBankItem)
    visible = _visible_word_rows(user, word__iexact=raw_word)
    curated = [item for item in visible if item.owner_id is None]

    item = None
    if item_id is not None:
        item = next((row for row in curated if str(row.pk) == str(item_id)), None)
    if item is not None:
        definitions = [meaning.get('definition') for meaning in item.meanings if isinstance(meaning, dict)]
        if any(not isinstance(meaning, dict) or meaning.get('definition') not in definitions for meaning in meanings):
            item = None
        elif any(example not in item.examples for example in examples):
            item = None

    if item is None and not (meanings or examples):
        personal = [
            row for row in visible
            if row.owner_id is not None and str(row.owner_id) == str(user.pk)
        ]
        item = personal[0] if personal else (curated[0] if curated else None)

    if item is None:
        fields = {
            key: data[key]
            for key in _WORD_LIST_FIELDS
            if isinstance(data.get(key), list)
        }
        existing = repository.filter(
            owner=user, word__iexact=raw_word, order_by=('word', 'id'), limit=1,
        )
        if existing:
            item = existing[0]
            new_meanings = [meaning for meaning in meanings if meaning not in item.meanings]
            new_examples = [example for example in examples if example not in item.examples]
            if new_meanings or new_examples:
                item.meanings = list(item.meanings) + new_meanings
                item.examples = list(item.examples) + new_examples
                item = repository.update(
                    item, meanings=item.meanings, examples=item.examples,
                )
        else:
            item = repository.create(
                owner=user,
                word=raw_word,
                phonetic=data.get('phonetic') or data.get('ipa_pronunciation') or '',
                cefr_level=data.get('cefr_level') or 'B2',
                meanings=meanings,
                examples=examples,
                audio_url=data.get('audio_url') or None,
                **fields,
            )

    mastery = get_mastery_for_item(user, item)
    if mastery is None:
        mastery = GraphRepository(VocabularyMastery).create(
            user=user, word_item=item, meaning_index=0,
        )
    attach_personal_fields(item, mastery)
    return item, mastery


def delete_saved_word(user, item):
    repository = GraphRepository(VocabularyMastery)
    for mastery in repository.filter(user=user, word_item=item, order_by='id'):
        repository.delete(mastery)


def get_mastery_for_item(user, item, meaning_index=0):
    rows = GraphRepository(VocabularyMastery).filter(
        user=user,
        word_item=item,
        meaning_index=meaning_index,
        order_by='id',
        limit=1,
    )
    return rows[0] if rows else None


def find_mastery_for_word(user, item):
    rows = GraphRepository(VocabularyMastery).filter(
        user=user, word_item=item, order_by='id', limit=1,
    )
    return rows[0] if rows else None


def create_mastery(user, word_item, **fields):
    return GraphRepository(VocabularyMastery).create(
        user=user, word_item=word_item, **fields,
    )


def find_mastery_for_user(user, pk):
    try:
        rows = GraphRepository(VocabularyMastery).filter(
            user=user, id=pk, select_related=('word_item',), order_by='id', limit=1,
        )
    except Exception:
        return None
    if not rows:
        return None
    mastery = rows[0]
    item = getattr(mastery, 'word_item', None)
    if item is None or not is_visible_word(item, user):
        return None
    return mastery


def list_masteries_for_user(user):
    masteries = GraphRepository(VocabularyMastery).filter(
        user=user,
        order_by=('-last_reviewed_at', '-id'),
        select_related=('word_item',),
    )
    return [
        mastery for mastery in masteries
        if getattr(mastery, 'word_item', None) is not None
        and is_visible_word(mastery.word_item, user)
    ]


def update_mastery(mastery, **changes):
    return GraphRepository(VocabularyMastery).update(mastery, **changes)


def record_review_activity_graph(user, duration_seconds=0, client_event_id=None):
    """Graph version of ``AnalyticsService.record_completed_activity``.

    Keeps the same validation and idempotency contract for vocabulary reviews.
    The analytics summary Celery task is still ORM-based, so no summary is
    queued from the graph path.
    """
    from django_app.features.analytics.models import LearningActivity

    if client_event_id:
        try:
            client_event_id = uuid.UUID(str(client_event_id))
        except (ValueError, TypeError, AttributeError):
            raise ValidationError({'Idempotency-Key': 'Must be a UUID.'})
    try:
        duration_seconds = int(duration_seconds or 0)
    except (TypeError, ValueError):
        raise ValidationError({'time_spent_seconds': 'Must be a whole number of seconds.'})
    if not 0 <= duration_seconds <= 86400:
        raise ValidationError({'time_spent_seconds': 'Must be between 0 and 86400 seconds.'})

    repository = GraphRepository(LearningActivity)
    if client_event_id:
        existing = repository.filter(
            user=user, client_event_id=client_event_id, order_by='id', limit=1,
        )
        if existing:
            return existing[0], False
    fields = {
        'user': user,
        'activity_type': 'review_completed',
        'module_type': 'vocabulary',
        'duration_seconds': duration_seconds,
    }
    if client_event_id:
        fields['client_event_id'] = client_event_id
    return repository.create(**fields), True


def vocabulary_histories_graph(user, words):
    """Graph version of ``chatgpt_practice.services.vocabulary_histories``."""
    from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
    from django_app.features.chatgpt_practice.serializers import item_key

    histories = {}
    word_ids_by_key = {}
    for word in words:
        word_id = str(word.pk)
        histories[word_id] = {'count': 0, 'results': []}
        for key in (
            item_key({'content_id': word_id}),
            item_key({'content_id': None, 'label': word.word}),
        ):
            word_ids_by_key.setdefault(key, []).append((word_id, word.word))
    if not histories:
        return histories

    sessions = GraphRepository(ChatGPTPracticeSession).filter(
        user=user,
        imported_at__isnull=False,
        report__isnull=False,
        order_by=('-imported_at', '-pk'),
    )
    for session in sessions:
        report = session.report or {}
        matches = {}
        for item in report.get('items', []):
            if item.get('kind') == 'vocabulary':
                for word in word_ids_by_key.get(item_key(item), ()):
                    matches.setdefault(word, []).append(item)
        for (word_id, label), items in matches.items():
            history = histories[word_id]
            history['results'].append({
                'session_id': str(session.pk),
                'imported_at': session.imported_at,
                'words': [label],
                'items': items,
            })
            history['count'] += 1
    return histories


# -- Vocabulary knowledge graph helpers ------------------------------------------


def _first_node(lookups):
    try:
        rows = GraphRepository(VocabularyKnowledgeNode).filter(
            word_item__owner__isnull=True,
            order_by='id',
            limit=1,
            select_related=('word_item',),
            **lookups,
        )
        return rows[0] if rows else None
    except Exception:
        return None


def resolve_knowledge_node(word_id):
    node = _first_node({'id': word_id})
    if node is None:
        node = _first_node({'word_item__id': word_id})
    if node is None:
        node = _first_node({'word_item__word__iexact': str(word_id)})
    if node is not None:
        return node

    word_repository = GraphRepository(WordBankItem)
    word_item = None
    try:
        rows = word_repository.filter(
            owner__isnull=True, word__iexact=str(word_id), order_by=('word', 'id'), limit=1,
        )
        word_item = rows[0] if rows else None
    except Exception:
        word_item = None
    if word_item is None:
        rows = word_repository.filter(owner__isnull=True, order_by=('word', 'id'), limit=1)
        word_item = rows[0] if rows else None
    if word_item is None:
        return None

    node_repository = GraphRepository(VocabularyKnowledgeNode)
    existing = node_repository.filter(word_item=word_item, order_by='id', limit=1)
    if existing:
        node = existing[0]
    else:
        node = node_repository.create(
            word_item=word_item,
            cefr_level=word_item.cefr_level,
            frequency_score=0.85,
            semantic_category='Academic & Environment',
            collocation_weight=1.2,
            mastery_threshold=80.0,
        )
    node._state.fields_cache['word_item'] = word_item
    return node


def load_knowledge_edges(node):
    edge_repository = GraphRepository(VocabularyEdge)
    outgoing = edge_repository.filter(
        source_node=node, target_node__word_item__owner__isnull=True,
    )
    incoming = edge_repository.filter(
        target_node=node, source_node__word_item__owner__isnull=True,
    )

    node_ids = {str(node.pk)}
    for edge in (*outgoing, *incoming):
        node_ids.add(str(edge.source_node_id))
        node_ids.add(str(edge.target_node_id))
    nodes = GraphRepository(VocabularyKnowledgeNode).filter(
        id__in=list(node_ids), select_related=('word_item',),
    )
    by_id = {str(item.pk): item for item in nodes}
    by_id[str(node.pk)] = node

    edges = []
    neighbors = []
    seen = {str(node.pk)}
    for source_side, edge_list in (('target_node', outgoing), ('source_node', incoming)):
        other_side = 'source_node' if source_side == 'target_node' else 'target_node'
        for edge in edge_list:
            source = by_id.get(str(edge.source_node_id))
            target = by_id.get(str(edge.target_node_id))
            if source is None or target is None:
                continue
            edge._state.fields_cache['source_node'] = source
            edge._state.fields_cache['target_node'] = target
            edges.append(edge)
            neighbor = target if source_side == 'target_node' else source
            key = str(neighbor.pk)
            if key not in seen:
                seen.add(key)
                neighbors.append(neighbor)
    return edges, neighbors


def _m2m_targets(node, field_name, target_model):
    through = VocabularyKnowledgeNode._meta.get_field(field_name).remote_field.through
    node_field = next(
        field for field in through._meta.concrete_fields
        if field.is_relation and field.related_model is VocabularyKnowledgeNode
    )
    target_field = next(
        field for field in through._meta.concrete_fields
        if field.is_relation and field.related_model is target_model
    )
    rows = GraphRepository(through).filter(order_by='id', **{node_field.name: node})
    ids = [getattr(row, target_field.attname) for row in rows]
    if not ids:
        return []
    pk_attname = target_model._meta.pk.attname
    targets = GraphRepository(target_model).filter(**{f'{pk_attname}__in': ids})
    by_id = {str(getattr(target, pk_attname)): target for target in targets}
    return [by_id[str(target_id)] for target_id in ids if str(target_id) in by_id]


def node_connections(node):
    from django_app.features.listening.models import PodcastLessonModel
    from django_app.features.reading.models import ReadingLessonModel
    from django_app.features.sentence_builder.models import SentenceBuilderPromptModel

    return {
        'reading_lessons': _m2m_targets(node, 'reading_lessons', ReadingLessonModel),
        'listening_lessons': _m2m_targets(node, 'listening_lessons', PodcastLessonModel),
        'sentence_builder_prompts': _m2m_targets(
            node, 'sentence_builder_prompts', SentenceBuilderPromptModel,
        ),
    }


def resolve_connected_prompts(node, connections):
    from django_app.features.listening.models import PodcastLessonModel
    from django_app.features.reading.models import ReadingLessonModel
    from django_app.features.sentence_builder.models import SentenceBuilderPromptModel

    reading = connections.get('reading_lessons') or GraphRepository(ReadingLessonModel).all(limit=3)
    listening = connections.get('listening_lessons') or GraphRepository(PodcastLessonModel).all(limit=3)
    sentence_builder = connections.get('sentence_builder_prompts') or []
    if not sentence_builder:
        sentence_builder = GraphRepository(SentenceBuilderPromptModel).filter(
            word_item=node.word_item, order_by='id',
        )
    if not sentence_builder:
        prompt_id = f'sb_{node.word_item.id}_graph'
        existing = GraphRepository(SentenceBuilderPromptModel).filter(id=prompt_id, limit=1)
        if existing:
            sentence_builder = existing
        else:
            sentence_builder = [GraphRepository(SentenceBuilderPromptModel).create(
                id=prompt_id,
                word_item=node.word_item,
                target_meaning_index=0,
                prompt_instructions=(
                    f"Construct an academic complex sentence incorporating "
                    f"'{node.word_item.word}'."
                ),
                grammar_focus='Subordinate Clauses & Passive Voice',
            )]
    return {
        'reading_lessons': reading,
        'listening_lessons': listening,
        'sentence_builder_prompts': sentence_builder,
    }


def graph_mastery_for_node(user, node):
    from .serializers import VocabularyMasterySerializer

    rows = GraphRepository(VocabularyMastery).filter(
        user=user,
        word_item=node.word_item,
        order_by='id',
        limit=1,
        select_related=('word_item',),
    )
    if not rows:
        return {
            'mastery_level': 0,
            'easiness_factor': 2.5,
            'repetition_count': 0,
            'interval_days': 0,
            'status': 'Not Started',
        }
    mastery = rows[0]
    mastery._state.fields_cache['word_item'] = node.word_item
    return VocabularyMasterySerializer(mastery).data
