import json

from django.shortcuts import get_object_or_404
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import ChatGPTPracticeSession
from .serializers import ReportSerializer, SessionCreateSerializer
from .services import create_session, import_report, parse_report


def session_data(session):
    return {
        'session_id': str(session.pk), 'schema_version': 1, 'prompt': session.prompt,
        'content': session.content, 'report': session.report,
        'created_at': session.created_at, 'imported_at': session.imported_at,
    }


class SessionCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = SessionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        session = create_session(request.user, serializer.validated_data)
        return Response(session_data(session), status=status.HTTP_201_CREATED)


class SessionDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, session_id):
        session = get_object_or_404(ChatGPTPracticeSession, pk=session_id, user=request.user)
        return Response(session_data(session))


class ReportImportView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, session_id):
        get_object_or_404(ChatGPTPracticeSession, pk=session_id, user=request.user)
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
