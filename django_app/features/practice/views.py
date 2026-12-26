from rest_framework import serializers
from django.db import transaction
from django.http import Http404
import uuid
from rest_framework import viewsets, permissions, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from django_app.shared.permissions import HasGatewayRole
from django_app.shared.graph_views import GraphModelViewSet
from . import content_store, store
from .progress import build_progress_overview, build_progress_trends, trend_window
from .models import PracticeAttempt, PracticeContent
from .services import PracticeAttemptService
from .serializers import (
    PracticeAttemptSerializer, PracticeAttemptLogInputSerializer,
    ProgressOverviewResponseSerializer, ProgressTrendsResponseSerializer
)


class PracticeAttemptViewSet(GraphModelViewSet):
    """
    Standardized Practice Engine endpoints for tracking, logging, and retrieving user practice attempts.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PracticeAttemptSerializer
    graph_select_related = ('user',)

    def get_graph_model(self):
        return PracticeAttempt

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return PracticeAttempt.objects.none()
        if self.graph_enabled():
            return store.list_attempts(self.request.user, order_by=('-created_at',))
        return PracticeAttempt.objects.filter(user=self.request.user).order_by('-created_at')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        lookup_value = self.kwargs[lookup_url_kwarg]
        repository = self.get_graph_repository()
        try:
            if self.lookup_field == 'pk':
                instance = repository.get(
                    pk=lookup_value,
                    user=self.request.user,
                    select_related=self.graph_select_related,
                )
            else:
                instance = repository.get(
                    user=self.request.user,
                    select_related=self.graph_select_related,
                    **{self.lookup_field: lookup_value},
                )
        except PracticeAttempt.DoesNotExist:
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance

    def perform_create(self, serializer):
        if not self.graph_enabled():
            return super().perform_create(serializer)
        data = dict(serializer.validated_data)
        serializer.instance = store.create_attempt(user=self.request.user, **data)

    def perform_update(self, serializer):
        if not self.graph_enabled():
            return super().perform_update(serializer)
        data = dict(serializer.validated_data)
        serializer.instance = store.update_attempt(serializer.instance, **data)


    @action(detail=False, methods=['post'], url_path='log')
    def log_attempt(self, request):
        """
        POST /api/v1/practice/log (and /api/v1/practice-attempts/log)
        Standardized logging endpoint for practice attempts across all practice types.
        """
        input_serializer = PracticeAttemptLogInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        attempt = PracticeAttemptService.log_attempt(
            user=request.user,
            module_type=data['module_type'],
            score=data['score'],
            max_score=data.get('max_score', 10.0),
            time_spent_seconds=data.get('time_spent_seconds', 0),
            client_event_id=request.headers.get('Idempotency-Key'),
            skill=data.get('skill'),
            band_score=data.get('band_score'),
            correct_answers=data.get('correct_answers', 0),
            total_questions=data.get('total_questions', 0),
            weakness_tags=data.get('weakness_tags', []),
            metadata=data.get('metadata', {})
        )

        return Response(PracticeAttemptSerializer(attempt).data, status=status.HTTP_201_CREATED)


class UnifiedProgressViewSet(viewsets.ViewSet):
    """
    Unified Progress Engine ViewSet providing real-time progress overview, skill growth curves,
    IELTS band estimation, accuracy rates, weakness matrix, and time-series trends.
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'], url_path='overview')
    def overview(self, request):
        profile, attempts, recent_mock, diagnostic, mistakes = store.get_overview_inputs(request.user)
        payload = build_progress_overview(
            profile=profile,
            attempts=attempts,
            recent_mock=recent_mock,
            diagnostic=diagnostic,
            mistakes=mistakes,
        )
        return Response(payload, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='trends')
    def trends(self, request):
        timeframe, days_count, today, start_date = trend_window(request.query_params.get('timeframe'))
        profile, attempts = store.get_trend_inputs(request.user, start_date, today)
        payload = build_progress_trends(
            profile=profile,
            attempts=attempts,
            timeframe=timeframe,
            days_count=days_count,
            start_date=start_date,
        )
        return Response(payload, status=status.HTTP_200_OK)


class PracticeContentAccess:
    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS and not self.include_drafts:
            return [permissions.AllowAny()]
        return [HasGatewayRole(required_role='admin')]

    @property
    def include_drafts(self):
        return self.request.query_params.get('include_drafts') == 'true'

    def visible_items(self):
        return content_store.list_content(include_drafts=self.include_drafts)

    @staticmethod
    def apply_fields(item, data):
        fields = data.copy()
        fields.pop('id', None)
        for field in ('module', 'title', 'difficulty'):
            field_value = str(fields.pop(field, getattr(item, field)) or '').strip()
            setattr(item, field, field_value.lower() if field == 'module' else field_value)
        if not item.module or not item.title:
            raise ValidationError({'detail': 'module and title are required.'})
        published = fields.pop('is_published', fields.pop('isPublished', item.is_published))
        item.is_published = serializers.BooleanField().run_validation(published)
        payload = dict(item.payload or {})
        for key, value in fields.items():
            if value is None:
                payload.pop(key, None)
            else:
                payload[key] = value
        item.payload = payload


class PracticeContentView(PracticeContentAccess, APIView):
    def get(self, request):
        module = request.query_params.get('module')
        difficulty = request.query_params.get('difficulty')
        search = request.query_params.get('search')
        items = content_store.list_content(
            include_drafts=self.include_drafts,
            module=module,
            difficulty=difficulty,
            search=search,
        )
        payload = [item.as_payload() for item in items]
        return Response({"items": payload, "count": len(payload)})

    def post(self, request):
        item = PracticeContent()
        self.apply_fields(item, request.data)
        item.id = str(request.data.get('id') or '').strip() or f'prc_{item.module}_{uuid.uuid4().hex[:12]}'
        item = content_store.save_content(item)
        return Response(item.as_payload(), status=status.HTTP_201_CREATED)


class PracticeContentDetailView(PracticeContentAccess, APIView):
    def content_or_404(self, item_id, *, published_only=False, for_update=False):
        try:
            return content_store.get_content(
                item_id,
                published_only=published_only,
                for_update=for_update,
            )
        except PracticeContent.DoesNotExist:
            raise Http404

    def get(self, request, item_id):
        item = self.content_or_404(item_id, published_only=not self.include_drafts)
        return Response(item.as_payload())

    @transaction.atomic
    def patch(self, request, item_id):
        item = self.content_or_404(item_id, for_update=True)
        self.apply_fields(item, request.data)
        item = content_store.update_content(item)
        return Response(item.as_payload())

    def delete(self, request, item_id):
        deleted = content_store.delete_content(item_id)
        if not deleted:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": "deleted", "id": item_id})
