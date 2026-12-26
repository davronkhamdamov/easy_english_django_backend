"""Transport-independent plugin actions, sharing REST validation and persistence."""
import json
from uuid import UUID

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import close_old_connections
from django.db.models import Q
from rest_framework.exceptions import ValidationError

from django_app.features.identity.models import User
from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.sentence_builder.serializers import FreeSentenceSerializer
from django_app.features.sentence_builder.services import check_free_sentence, select_sentence_word
from django_app.shared.ai.exceptions import AIEngineError
from django_app.features.vocabulary.models import WordBankItem
from .. import store
from ..models import ChatGPTPracticeSession
from ..serializers import ReportSerializer, SessionCreateSerializer
from ..services import create_sentence_session, create_session, grammar_progress, import_report


def resolve_user(user_id):
    try:
        parsed_id = UUID(str(user_id))
    except (ValueError, TypeError):
        raise ValueError('The connected Easy English account is unavailable.') from None
    if store.using_graph():
        user = store.get_active_user(parsed_id)
        if user is None:
            raise ValueError('The connected Easy English account is unavailable.')
        return user
    try:
        return User.objects.get(pk=parsed_id, is_active=True)
    except (ValueError, DjangoValidationError, User.DoesNotExist):
        raise ValueError('The connected Easy English account is unavailable.') from None


def snapshot(session):
    # JSON-safe, and no account identifiers or token data.
    return {
        'session_id': str(session.pk), 'schema_version': 1,
        'content': session.content, 'prompt': session.prompt, 'report': session.report,
        'imported_at': session.imported_at.isoformat() if session.imported_at else None,
    }


def run_action(user_id, name, arguments):
    close_old_connections()
    try:
        user = resolve_user(user_id)
        if name == 'find_practice_content':
            query = arguments.get('query', '').strip()
            kind = arguments.get('kind', 'all')
            if len(query) > 200 or kind not in ('all', 'grammar', 'vocabulary'):
                raise ValueError('Use a query up to 200 characters and kind all, grammar, or vocabulary.')
            results = []
            if store.using_graph():
                if kind in ('all', 'grammar'):
                    for item in store.find_grammar_topics(query):
                        results.append({'kind': 'grammar', 'content_id': str(item.pk),
                                        'label': item.title, 'cefr_level': item.cefr_level})
                if kind in ('all', 'vocabulary'):
                    for item in store.find_visible_words(user, query):
                        results.append({'kind': 'vocabulary', 'content_id': str(item.pk),
                                        'label': item.word, 'cefr_level': item.cefr_level})
            else:
                for model, item_kind, field in [
                    (GrammarTopicModel, 'grammar', 'title'), (WordBankItem, 'vocabulary', 'word'),
                ]:
                    if kind not in ('all', item_kind):
                        continue
                    items = WordBankItem.visible_to(user) if model is WordBankItem else model.objects.all()
                    if query:
                        items = items.filter(Q(**{field + '__icontains': query}))
                    for item in items.order_by(field, 'pk')[:20]:
                        results.append({'kind': item_kind, 'content_id': str(item.pk),
                                        'label': getattr(item, field), 'cefr_level': item.cefr_level})
            return {'items': results, 'limit_per_kind': 20}
        if name == 'start_practice':
            serializer = SessionCreateSerializer(data=arguments, context={'user': user})
            serializer.is_valid(raise_exception=True)
            return snapshot(create_session(user, serializer.validated_data, delivery='plugin'))
        if name == 'start_sentence_builder':
            word = select_sentence_word(word_id=arguments.get('word_id'))
            if word is None:
                raise ValueError('No matching Sentence Builder target word found.')
            return snapshot(create_sentence_session(user, word))
        if name == 'check_free_sentence':
            serializer = FreeSentenceSerializer(data=arguments)
            serializer.is_valid(raise_exception=True)
            try:
                return check_free_sentence(serializer.validated_data['sentence'])
            except AIEngineError:
                raise ValueError('Sentence checking is temporarily unavailable.') from None
        if name == 'get_grammar_progress':
            if store.using_graph():
                topic = store.get_grammar_topic(arguments['grammar_id'])
            else:
                topic = GrammarTopicModel.objects.filter(pk=arguments['grammar_id']).first()
            if topic is None:
                raise ValueError('Grammar topic not found. Use find_practice_content to find its ID.')
            return grammar_progress(user, topic, arguments['offset'], arguments['limit'])
        if name in ('get_practice_session', 'submit_practice_report'):
            try:
                session_id = UUID(str(arguments['session_id']))
                if store.using_graph():
                    session = store.get_session_for_user(user, session_id)
                    if session is None:
                        raise ChatGPTPracticeSession.DoesNotExist
                else:
                    session = ChatGPTPracticeSession.objects.get(pk=session_id, user=user)
            except (ValueError, KeyError, ChatGPTPracticeSession.DoesNotExist):
                raise ValueError('Practice session not found for the connected account.') from None
            if name == 'get_practice_session':
                return snapshot(session)
            serializer = ReportSerializer(data=arguments['report'])
            serializer.is_valid(raise_exception=True)
            if serializer.validated_data['session_id'] != session_id:
                raise ValueError('Report session_id must match the requested session.')
            report = json.loads(json.dumps(serializer.data))
            session, result = import_report(user, session_id, report)
            if result == 'conflict':
                raise ValueError('This session already has a different report. Start a new practice session.')
            return {
                'result': result,
                'saved': True,
                'message': (
                    'Practice report was already saved in Easy English.'
                    if result == 'duplicate'
                    else 'Practice report saved in Easy English.'
                ),
                **snapshot(session),
            }
        raise ValueError('Unknown practice tool.')
    except ValidationError as exc:
        raise ValueError(json.dumps(exc.detail)) from None
    finally:
        close_old_connections()
