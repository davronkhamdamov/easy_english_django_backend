"""Backend-neutral persistence for ChatGPT practice data.

Local environments without NEO4J_URI keep using the Django ORM. When the graph
backend is enabled, reads and writes go through the Neo4j row graph and this
feature never issues SQL for practice sessions, learning states, OAuth grants,
or the related vocabulary/grammar content it validates.
"""

from contextlib import contextmanager

from django.db import transaction
from django.db.models.functions import Lower

from django_app.features.grammar.models import GrammarMistakeHistory, GrammarTopicModel
from django_app.features.identity.models import User
from django_app.features.vocabulary.models import WordBankItem
from django_app.shared.graph import (
    encode_value,
    get_graph_client,
    graph_backend_enabled,
    graph_time,
    row_key,
)
from django_app.shared.graph_repository import GraphRepository

from .models import ChatGPTLearningState, ChatGPTOAuthGrant, ChatGPTPracticeSession

GRANT_TABLE = 'django_app_chatgptoauthgrant'
USER_TABLE = 'django_app_user'


def using_graph() -> bool:
    return graph_backend_enabled()


# -- graph transaction support -------------------------------------------------

class _TransactionExecutor:
    """Adapter exposing the GraphClient.query interface over one transaction."""

    def __init__(self, transaction_handle):
        self._transaction = transaction_handle

    def query(self, cypher, params=None):
        result = self._transaction.run(cypher, dict(params or {}))
        return [record.data() for record in result]


@contextmanager
def graph_transaction():
    """Run several feature-local graph queries in one Neo4j transaction.

    ``GraphClient`` only exposes single autocommit queries; report importing
    needs the same all-or-nothing behavior as the ORM's ``transaction.atomic``
    so a failed write never leaves learning state or mistakes behind.
    """
    client = get_graph_client()
    driver = client._get_driver()
    with driver.session(database=client.settings.database) as session:
        transaction_handle = session.begin_transaction()
        try:
            yield _TransactionExecutor(transaction_handle)
            transaction_handle.commit()
        except BaseException:
            transaction_handle.rollback()
            raise


# -- users ---------------------------------------------------------------------

def get_active_user(user_id):
    if using_graph():
        return GraphRepository(User).first(id=user_id, is_active=True)
    try:
        return User.objects.get(pk=user_id, is_active=True)
    except User.DoesNotExist:
        return None


def user_is_active(user_id):
    if using_graph():
        user = GraphRepository(User).first(id=user_id)
        return bool(user and user.is_active)
    try:
        return bool(User.objects.get(pk=user_id).is_active)
    except User.DoesNotExist:
        return False


# -- related vocabulary and grammar content -----------------------------------

def visible_words_by_ids(user, ids):
    ids = list(ids)
    if not ids:
        return []
    if using_graph():
        repository = GraphRepository(WordBankItem)
        public = repository.filter(pk__in=ids, owner__isnull=True, order_by='id')
        owned = repository.filter(pk__in=ids, owner=user, order_by='id')
        return sorted([*public, *owned], key=lambda word: str(word.pk))
    return list(WordBankItem.visible_to(user).filter(pk__in=ids).order_by('id'))


def grammar_topics_by_ids(ids):
    ids = list(ids)
    if not ids:
        return []
    if using_graph():
        return GraphRepository(GrammarTopicModel).filter(pk__in=ids, order_by='id')
    return list(GrammarTopicModel.objects.filter(pk__in=ids).order_by('id'))


def visible_vocabulary_count(user, ids, client=None):
    ids = list(ids)
    if not ids:
        return 0
    if using_graph():
        repository = GraphRepository(WordBankItem, client=client)
        public_ids = {
            word.pk for word in repository.filter(pk__in=ids, owner__isnull=True)
        }
        owned_ids = {
            word.pk for word in repository.filter(pk__in=ids, owner=user)
        }
        return len(public_ids | owned_ids)
    return WordBankItem.visible_to(user).filter(pk__in=ids).count()


def grammar_topics_exist(ids):
    ids = list(ids)
    if not ids:
        return True
    if using_graph():
        return GraphRepository(GrammarTopicModel).count(pk__in=ids) == len(ids)
    return GrammarTopicModel.objects.filter(pk__in=ids).count() == len(ids)


def vocabulary_exists(content_id):
    if using_graph():
        return GraphRepository(WordBankItem).exists(pk=content_id)
    return WordBankItem.objects.filter(pk=content_id).exists()


def grammar_topic_exists(content_id):
    if using_graph():
        return GraphRepository(GrammarTopicModel).exists(pk=content_id)
    return GrammarTopicModel.objects.filter(pk=content_id).exists()


def get_grammar_topic(pk):
    if using_graph():
        return GraphRepository(GrammarTopicModel).first(pk=pk)
    return GrammarTopicModel.objects.filter(pk=pk).first()


def get_visible_word(user, pk):
    if using_graph():
        repository = GraphRepository(WordBankItem)
        word = repository.first(pk=pk, owner__isnull=True)
        if word is not None:
            return word
        return repository.first(pk=pk, owner=user)
    return WordBankItem.visible_to(user).filter(pk=pk).first()


def words_by_normalized_label(selected_words):
    wanted = {label.lower() for label in selected_words}
    words_by_label = {}
    if using_graph():
        words = GraphRepository(WordBankItem).filter(owner__isnull=True, order_by='pk')
        for word in words:
            normalized = word.word.lower()
            if normalized in wanted:
                words_by_label.setdefault(normalized, word)
        return words_by_label
    matches = (
        WordBankItem.objects.filter(owner__isnull=True)
        .annotate(normalized_word=Lower('word'))
        .filter(normalized_word__in=[label.lower() for label in selected_words])
        .order_by('pk')
    )
    for match in matches:
        words_by_label.setdefault(match.normalized_word, match)
    return words_by_label


def find_grammar_topics(query, limit=20):
    if using_graph():
        lookups = {'title__icontains': query} if query else {}
        return GraphRepository(GrammarTopicModel).filter(
            order_by=['title', 'pk'], limit=limit, **lookups
        )
    items = GrammarTopicModel.objects.all()
    if query:
        items = items.filter(title__icontains=query)
    return list(items.order_by('title', 'pk')[:limit])


def find_visible_words(user, query, limit=20):
    if using_graph():
        repository = GraphRepository(WordBankItem)
        lookups = {'word__icontains': query} if query else {}
        public = repository.filter(
            owner__isnull=True, order_by=['word', 'pk'], limit=limit, **lookups
        )
        owned = repository.filter(
            owner=user, order_by=['word', 'pk'], limit=limit, **lookups
        )
        combined = sorted([*public, *owned], key=lambda word: (word.word, str(word.pk)))
        return combined[:limit]
    items = WordBankItem.visible_to(user)
    if query:
        items = items.filter(word__icontains=query)
    return list(items.order_by('word', 'pk')[:limit])


# -- practice sessions ---------------------------------------------------------

def persist_new_session(session):
    if using_graph():
        repository = GraphRepository(ChatGPTPracticeSession)
        return repository.create(
            pk=session.pk,
            user=session.user,
            content=session.content,
            prompt=session.prompt,
        )
    session.save()
    return session


def get_session_for_user(user, session_id):
    if using_graph():
        return GraphRepository(ChatGPTPracticeSession).first(pk=session_id, user=user)
    return ChatGPTPracticeSession.objects.filter(pk=session_id, user=user).first()


def saved_report_sessions(user):
    if using_graph():
        return GraphRepository(ChatGPTPracticeSession).filter(
            user=user,
            imported_at__isnull=False,
            report__isnull=False,
            order_by=('-imported_at', '-pk'),
        )
    return ChatGPTPracticeSession.objects.filter(
        user=user, imported_at__isnull=False, report__isnull=False,
    ).order_by('-imported_at', '-pk')


def saved_sentence_sessions(user):
    if using_graph():
        sessions = GraphRepository(ChatGPTPracticeSession).filter(
            user=user,
            imported_at__isnull=False,
            report__isnull=False,
            order_by=('-imported_at', '-pk'),
        )
        return [
            session for session in sessions
            if session.content
            and isinstance(session.content[0], dict)
            and session.content[0].get('sentence_builder') is not None
        ]
    return ChatGPTPracticeSession.objects.filter(
        user=user, imported_at__isnull=False, report__isnull=False,
        content__0__sentence_builder__isnull=False,
    ).order_by('-imported_at', '-pk').only('id', 'imported_at', 'content', 'report')


# -- report import -------------------------------------------------------------

def _import_report_graph(user, session_id, report):
    from rest_framework import serializers
    from django.utils import timezone
    from .serializers import item_key

    with graph_transaction() as client:
        sessions = GraphRepository(ChatGPTPracticeSession, client=client)
        session = sessions.get(pk=session_id, user=user)
        if session.report is not None:
            if session.report != report:
                return session, 'conflict'
            return session, 'duplicate'

        if session.content and 'sentence_builder' in session.content[0]:
            targets = {item_key(item) for item in session.content}
            if any(item['kind'] != 'vocabulary' or item_key(item) not in targets
                   for item in report['items']):
                raise serializers.ValidationError({
                    'items': 'Report only the target word for this Sentence Builder session.'
                })

        word_ids = {
            item['content_id'] for item in report['items']
            if item['kind'] == 'vocabulary' and item['content_id'] is not None
        }
        if visible_vocabulary_count(user, word_ids, client=client) != len(word_ids):
            raise serializers.ValidationError({'items': 'One or more vocabulary items are unavailable.'})

        states = GraphRepository(ChatGPTLearningState, client=client)
        mistakes = GraphRepository(GrammarMistakeHistory, client=client)
        for item in report['items']:
            key = item_key(item)
            defaults = {
                'label': item['label'],
                'status': item['status'],
                'latest_session': session,
                'word_id': item['content_id'] if item['kind'] == 'vocabulary' else None,
                'topic_id': item['content_id'] if item['kind'] == 'grammar' else None,
            }
            existing = states.first(user=user, kind=item['kind'], item_key=key)
            if existing is None:
                states.create(
                    user=user, kind=item['kind'], item_key=key, **defaults,
                )
            else:
                states.update(existing, **defaults)

            if item['kind'] == 'grammar':
                for usage in item['usages']:
                    if usage['is_correct']:
                        continue
                    category = item['label'][:100]
                    mistake = mistakes.first(
                        user=user,
                        category=category,
                        source_module='chatgpt_practice',
                        original_text=usage['original_text'],
                        order_by='pk',
                    )
                    if mistake is None:
                        mistakes.create(
                            user=user,
                            category=category,
                            source_module='chatgpt_practice',
                            original_text=usage['original_text'],
                            corrected_text=usage['corrected_text'],
                            explanation=usage['explanation'],
                            occurrence_count=1,
                            is_resolved=False,
                        )
                    else:
                        mistakes.update(
                            mistake,
                            occurrence_count=mistake.occurrence_count + 1,
                            corrected_text=usage['corrected_text'],
                            explanation=usage['explanation'],
                            is_resolved=False,
                        )

        session = sessions.update(
            session, report=report, imported_at=timezone.now(),
        )
        return session, 'imported'


def import_report_data(user, session_id, report):
    """Persist one report, returning ``(session, result)``.

    ``result`` is ``imported``, ``duplicate``, or ``conflict``. The ORM path
    owns the transaction and row locks; the graph path uses one Neo4j
    transaction so validation or write failures roll back every change.
    """
    from rest_framework import serializers
    from django.utils import timezone
    from .serializers import item_key

    if using_graph():
        return _import_report_graph(user, session_id, report)

    with transaction.atomic():
        # Serialize imports per user, including reports for different sessions updating the same items.
        User.objects.select_for_update().get(pk=user.pk)
        session = ChatGPTPracticeSession.objects.select_for_update().get(pk=session_id, user=user)
        if session.report is not None:
            if session.report != report:
                return session, 'conflict'
            return session, 'duplicate'

        if session.content and 'sentence_builder' in session.content[0]:
            targets = {item_key(item) for item in session.content}
            if any(item['kind'] != 'vocabulary' or item_key(item) not in targets
                   for item in report['items']):
                raise serializers.ValidationError({'items': 'Report only the target word for this Sentence Builder session.'})

        word_ids = {item['content_id'] for item in report['items']
                    if item['kind'] == 'vocabulary' and item['content_id'] is not None}
        if WordBankItem.visible_to(user).filter(pk__in=word_ids).count() != len(word_ids):
            raise serializers.ValidationError({'items': 'One or more vocabulary items are unavailable.'})

        for item in report['items']:
            ChatGPTLearningState.objects.update_or_create(
                user=user, kind=item['kind'], item_key=item_key(item),
                defaults={
                    'label': item['label'], 'status': item['status'], 'latest_session': session,
                    'word_id': item['content_id'] if item['kind'] == 'vocabulary' else None,
                    'topic_id': item['content_id'] if item['kind'] == 'grammar' else None,
                },
            )
            if item['kind'] == 'grammar':
                for usage in item['usages']:
                    if usage['is_correct']:
                        continue
                    mistake = GrammarMistakeHistory.objects.filter(
                        user=user, category=item['label'][:100], source_module='chatgpt_practice',
                        original_text=usage['original_text'],
                    ).order_by('pk').first()
                    if mistake is None:
                        mistake = GrammarMistakeHistory(
                            user=user, category=item['label'][:100], source_module='chatgpt_practice',
                            original_text=usage['original_text'], occurrence_count=0,
                        )
                    mistake.occurrence_count += 1
                    mistake.corrected_text = usage['corrected_text']
                    mistake.explanation = usage['explanation']
                    mistake.is_resolved = False
                    mistake.save()
        session.report = report
        session.imported_at = timezone.now()
        session.save(update_fields=['report', 'imported_at'])
        return session, 'imported'


# -- OAuth grants --------------------------------------------------------------

def purge_expired_grants(now):
    if using_graph():
        rows = get_graph_client().query(
            f"MATCH (g:Row:T_{GRANT_TABLE}) WHERE g.expires_at <= $now "
            "DETACH DELETE g RETURN count(g) AS deleted",
            {'now': graph_time(now)},
        )
        return int(rows[0]['deleted']) if rows else 0
    deleted, _ = ChatGPTOAuthGrant.objects.filter(expires_at__lte=now).delete()
    return deleted


def create_grant(**fields):
    if using_graph():
        return GraphRepository(ChatGPTOAuthGrant).create(**fields)
    return ChatGPTOAuthGrant.objects.create(**fields)


def find_browser_grant(browser_hash, now, resource):
    if using_graph():
        return GraphRepository(ChatGPTOAuthGrant).first(
            browser_hash=browser_hash, expires_at__gt=now, resource=resource,
        )
    return ChatGPTOAuthGrant.objects.select_for_update().filter(
        browser_hash=browser_hash, expires_at__gt=now, resource=resource,
    ).first()


def delete_grant(grant):
    if using_graph():
        GraphRepository(ChatGPTOAuthGrant).delete(grant)
        return
    grant.delete()


def issue_authorization_code(grant, code_hash, expires_at, now):
    if using_graph():
        rows = get_graph_client().query(
            f"MATCH (g:Row:T_{GRANT_TABLE} {{_key: $key}}) "
            "WHERE g.browser_hash = $browser_hash AND g.user_id IS NOT NULL "
            "AND g.code_hash IS NULL AND g.expires_at > $now "
            "SET g.browser_hash = null, g.code_hash = $code_hash, "
            "g.expires_at = $expires_at, g._hash = null "
            "RETURN count(g) AS changed",
            {
                'key': row_key(GRANT_TABLE, [encode_value(grant.pk)]),
                'browser_hash': grant.browser_hash,
                'code_hash': code_hash,
                'expires_at': graph_time(expires_at),
                'now': graph_time(now),
            },
        )
        return bool(rows and int(rows[0]['changed']) > 0)
    grant.browser_hash = None
    grant.code_hash = code_hash
    grant.expires_at = expires_at
    grant.save(update_fields=['browser_hash', 'code_hash', 'expires_at'])
    return True


def connection_linked(user, client_id, now):
    if using_graph():
        return GraphRepository(ChatGPTOAuthGrant).exists(
            user=user, client_id=client_id,
            refresh_hash__isnull=False, expires_at__gt=now,
        )
    return ChatGPTOAuthGrant.objects.filter(
        user=user, client_id=client_id,
        refresh_hash__isnull=False, expires_at__gt=now,
    ).exists()


def approve_grant(approval_hash, user, now):
    if using_graph():
        user_key = row_key(USER_TABLE, [encode_value(user.pk)])
        rows = get_graph_client().query(
            f"MATCH (g:Row:T_{GRANT_TABLE}) "
            "WHERE g.approval_hash = $approval_hash AND g.expires_at > $now "
            "AND g.user_id IS NULL "
            "SET g.user_id = $user_id, g.approval_hash = null, g._hash = null "
            "WITH g "
            "OPTIONAL MATCH (u:Row:T_django_app_user {_key: $user_key}) "
            "FOREACH (_ IN CASE WHEN u IS NULL THEN [] ELSE [1] END | "
            f"MERGE (g)-[r:FK {{column: 'user_id'}}]->(u) "
            "SET r.name = 'django_app_chatgptoauthgrant_user_id_fk') "
            "RETURN count(g) AS changed",
            {
                'approval_hash': approval_hash,
                'now': graph_time(now),
                'user_id': encode_value(user.pk),
                'user_key': user_key,
            },
        )
        return int(rows[0]['changed']) if rows else 0
    return ChatGPTOAuthGrant.objects.filter(
        approval_hash=approval_hash, expires_at__gt=now, user__isnull=True,
    ).update(user=user, approval_hash=None)


def find_token_grant(lookup, client_id, resource, now):
    if using_graph():
        return GraphRepository(ChatGPTOAuthGrant).first(
            client_id=client_id, resource=resource, expires_at__gt=now, **lookup,
        )
    return ChatGPTOAuthGrant.objects.select_for_update().filter(
        client_id=client_id, resource=resource, expires_at__gt=now, **lookup,
    ).first()


def grant_user_active(grant):
    if grant.user_id is None:
        return False
    return user_is_active(grant.user_id)


def rotate_code_grant(grant, old_hash, refresh_hash, expires_at, now):
    if using_graph():
        rows = get_graph_client().query(
            f"MATCH (g:Row:T_{GRANT_TABLE} {{_key: $key}}) "
            "WHERE g.code_hash = $old_hash AND g.user_id IS NOT NULL "
            "AND g.expires_at > $now "
            "SET g.code_hash = null, g.refresh_hash = $refresh_hash, "
            "g.expires_at = $expires_at, g._hash = null "
            "RETURN count(g) AS changed",
            {
                'key': row_key(GRANT_TABLE, [encode_value(grant.pk)]),
                'old_hash': old_hash,
                'refresh_hash': refresh_hash,
                'expires_at': graph_time(expires_at),
                'now': graph_time(now),
            },
        )
        return bool(rows and int(rows[0]['changed']) > 0)
    grant.code_hash = None
    grant.refresh_hash = refresh_hash
    grant.expires_at = expires_at
    grant.save(update_fields=['code_hash', 'refresh_hash', 'expires_at'])
    return True


def rotate_refresh_grant(grant, old_hash, refresh_hash, now):
    if using_graph():
        rows = get_graph_client().query(
            f"MATCH (g:Row:T_{GRANT_TABLE} {{_key: $key}}) "
            "WHERE g.refresh_hash = $old_hash AND g.user_id IS NOT NULL "
            "AND g.expires_at > $now "
            "SET g.code_hash = null, g.refresh_hash = $refresh_hash, g._hash = null "
            "RETURN count(g) AS changed",
            {
                'key': row_key(GRANT_TABLE, [encode_value(grant.pk)]),
                'old_hash': old_hash,
                'refresh_hash': refresh_hash,
                'now': graph_time(now),
            },
        )
        return bool(rows and int(rows[0]['changed']) > 0)
    grant.code_hash = None
    grant.refresh_hash = refresh_hash
    grant.save(update_fields=['code_hash', 'refresh_hash', 'expires_at'])
    return True
