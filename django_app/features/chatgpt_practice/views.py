import json

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.response import Response
from rest_framework.views import APIView
from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.sentence_builder.services import select_sentence_word
from django_app.features.vocabulary.models import WordBankItem

from .models import ChatGPTPracticeSession
from .serializers import ReportSerializer, RestSessionCreateSerializer, SentenceSessionCreateSerializer
from .services import create_sentence_session, create_session, grammar_progress, import_report, parse_report, vocabulary_history
from . import store


def session_or_404(user, session_id):
    if store.using_graph():
        session = store.get_session_for_user(user, session_id)
        if session is None:
            raise Http404
        return session
    return get_object_or_404(ChatGPTPracticeSession, pk=session_id, user=user)


def session_data(session):
    return {
        'session_id': str(session.pk), 'schema_version': 1, 'prompt': session.prompt,
        'content': session.content, 'report': session.report,
        'created_at': session.created_at, 'imported_at': session.imported_at,
    }


class SessionCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = RestSessionCreateSerializer(data=request.data, context={'user': request.user})
        serializer.is_valid(raise_exception=True)
        delivery = serializer.validated_data['delivery']
        session = create_session(request.user, serializer.validated_data, delivery=delivery)
        data = session_data(session)
        if delivery == 'plugin':
            data['launch_prompt'] = (
                'Use the Easy English plugin to practice my selected lesson. '
                f'First call get_practice_session with session_id {session.pk}. '
                'Use that session’s tutoring instructions and start with one exercise. '
                'When I say finish, use submit_practice_report to save the results '
                'to the same session. Confirm saving only after the tool succeeds.'
            )
        return Response(data, status=status.HTTP_201_CREATED)


class SessionDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_id):
        session = session_or_404(request.user, session_id)
        return Response(session_data(session))


class PracticeHistoryPagination(LimitOffsetPagination):
    default_limit = 10
    max_limit = 25


class SentenceSessionCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        if store.using_graph():
            sessions = store.saved_sentence_sessions(request.user)
        else:
            sessions = ChatGPTPracticeSession.objects.filter(
                user=request.user, imported_at__isnull=False, report__isnull=False,
                content__0__sentence_builder__isnull=False,
            ).order_by('-imported_at', '-pk').only('id', 'imported_at', 'content', 'report')
        pagination = PracticeHistoryPagination()
        page = pagination.paginate_queryset(sessions, request, view=self)
        return pagination.get_paginated_response([
            {
                'session_id': str(session.pk),
                'imported_at': session.imported_at,
                'words': [item['label'] for item in session.content],
                'items': session.report['items'],
            }
            for session in page
        ])

    def post(self, request):
        serializer = SentenceSessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if 'word_id' in serializer.validated_data:
            word = select_sentence_word(word_id=serializer.validated_data['word_id'])
            if word is None:
                return Response({'detail': 'Target word not found.'}, status=status.HTTP_404_NOT_FOUND)
            session = create_sentence_session(request.user, word)
        else:
            session = create_sentence_session(
                request.user, selected_words=serializer.validated_data['selected_words'],
            )
        return Response({
            **session_data(session),
            'launch_prompt': (
                'Use the Easy English plugin to open my Sentence Builder exercise. '
                f'First call get_practice_session with session_id {session.pk}. '
                'Follow the exercise instructions and save my attempts to that session when I say finish.'
            ),
        }, status=status.HTTP_201_CREATED)


class GrammarHistoryView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, grammar_id):
        if store.using_graph():
            topic = store.get_grammar_topic(grammar_id)
            if topic is None:
                raise Http404
        else:
            topic = get_object_or_404(GrammarTopicModel, pk=grammar_id)
        pagination = PracticeHistoryPagination()
        progress = grammar_progress(
            request.user, topic,
            offset=pagination.get_offset(request), limit=pagination.get_limit(request),
        )
        return Response({
            'count': progress['report_count'],
            'progress_percent': progress['progress_percent'],
            'status': progress['status'],
            'results': [
                {**report, 'words': [topic.title]}
                for report in progress['reports']
            ],
        })


class VocabularyHistoryView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, word_id):
        if store.using_graph():
            word = store.get_visible_word(request.user, word_id)
            if word is None:
                raise Http404
        else:
            word = get_object_or_404(WordBankItem.visible_to(request.user).only('word'), pk=word_id)
        pagination = PracticeHistoryPagination()
        return Response(vocabulary_history(
            request.user, word,
            offset=pagination.get_offset(request), limit=pagination.get_limit(request),
        ))


class ReportImportView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id):
        session_or_404(request.user, session_id)
        payload = request.data
        if isinstance(payload, dict) and set(payload) == {'report'}:
            payload = payload['report']
        serializer = ReportSerializer(data=parse_report(payload))
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data['session_id'] != session_id:
            return Response({'session_id': ['Report does not belong to this session.']}, status=400)
        # JSON-rendered serializer data canonicalizes UUIDs and default fields for retry comparison.
        report = json.loads(json.dumps(serializer.data))
        session, result = import_report(request.user, session_id, report)
        if result == 'conflict':
            return Response({'detail': 'This session already has a different report.'}, status=409)
        return Response({'result': result, **session_data(session)})
