from contextlib import nullcontext
from uuid import uuid4

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_yasg.utils import swagger_auto_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from django_app.shared.permissions import GatewayAdminOrReadOnly, IsGatewayAdmin
from django_app.shared.graph_repository import GraphRepository
from django_app.shared.graph_views import GraphModelViewSet

from .breakdown_serializers import (
    BreakdownDetailSerializer, BreakdownInputSerializer, BreakdownSummarySerializer,
    PublishedBreakdownSerializer, RevisionExpectationSerializer, validate_publication,
)
from .breakdown_services import published_revisions
from .models import GrammarBreakdown, GrammarBreakdownRevision, GrammarLessonBreakdown
from .store import (
    breakdown_exists,
    breakdown_has_lesson_references,
    create_breakdown,
    delete_breakdown,
    get_or_create_breakdown_revision,
    update_breakdown,
    using_graph,
)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT


def draft_fields(content):
    return {
        'draft': content,
        **{field: content[field] for field in ('title', 'topic', 'tense', 'cefr_level')},
    }


class AdminGrammarBreakdownViewSet(GraphModelViewSet):
    queryset = GrammarBreakdown.objects.all()
    permission_classes = [IsGatewayAdmin]
    lookup_value_regex = r'[A-Za-z0-9_-]{1,64}'
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']
    serializer_class = BreakdownDetailSerializer

    def get_serializer_class(self):
        if self.action == 'list':
            return BreakdownSummarySerializer
        if self.action in ('create', 'partial_update'):
            return BreakdownInputSerializer
        return super().get_serializer_class()

    def get_queryset(self):
        if using_graph():
            if self.action != 'list':
                return GraphRepository(GrammarBreakdown).all(order_by=('-updated_at', 'id'))
            lookups = {}
            for field in ('topic', 'tense', 'cefr_level', 'status'):
                value = self.request.query_params.get(field, '').strip()
                if value:
                    lookups[f'{field}__iexact'] = value
            available = self.request.query_params.get('available')
            if available == 'true':
                status_filter = lookups.get('status__iexact', '')
                if status_filter and status_filter.lower() != GrammarBreakdown.Status.PUBLISHED:
                    return []
                lookups['status'] = GrammarBreakdown.Status.PUBLISHED
            items = GraphRepository(GrammarBreakdown).filter(
                order_by=('-updated_at', 'id'), **lookups
            )
            search = self.request.query_params.get('search', '').strip().lower()
            if search:
                items = [
                    item for item in items
                    if search in (item.title or '').lower()
                    or search in (item.topic or '').lower()
                    or search in str(item.id).lower()
                    or search in str((item.draft or {}).get('sentence', '')).lower()
                ]
            return items
        queryset = super().get_queryset()
        if self.action != 'list':
            return queryset
        for field in ('topic', 'tense', 'cefr_level', 'status'):
            value = self.request.query_params.get(field, '').strip()
            if value:
                queryset = queryset.filter(**{f'{field}__iexact': value})
        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(Q(title__icontains=search) | Q(topic__icontains=search) |
                                       Q(id__icontains=search) | Q(draft__sentence__icontains=search))
        available = self.request.query_params.get('available')
        if available == 'true':
            queryset = queryset.filter(status=GrammarBreakdown.Status.PUBLISHED)
        return queryset

    def serialize_detail(self, item, response_status=status.HTTP_200_OK):
        return Response(BreakdownDetailSerializer(item).data, status=response_status)

    def lock_item(self, **kwargs):
        if using_graph():
            return self.get_object()
        return get_object_or_404(self.get_queryset().select_for_update(), pk=kwargs['pk'])

    @swagger_auto_schema(responses={201: BreakdownDetailSerializer})
    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        content = dict(serializer.validated_data)
        key = content.pop('id', None) or f'grammar_{uuid4().hex}'
        content.pop('expected_version', None)
        fields = draft_fields(content)
        if using_graph():
            if breakdown_exists(key):
                raise Conflict('A breakdown with this ID already exists.')
            item = create_breakdown(key, **fields)
            return self.serialize_detail(item, status.HTTP_201_CREATED)
        item, created = GrammarBreakdown.objects.get_or_create(pk=key, defaults=fields)
        if not created:
            raise Conflict('A breakdown with this ID already exists.')
        return self.serialize_detail(item, status.HTTP_201_CREATED)

    @swagger_auto_schema(responses={200: BreakdownDetailSerializer})
    def partial_update(self, request, *args, **kwargs):
        with (nullcontext() if using_graph() else transaction.atomic()):
            item = self.lock_item(**kwargs)
            data = {**item.draft, **request.data} if isinstance(request.data, dict) else request.data
            serializer = self.get_serializer(instance=item, data=data)
            serializer.is_valid(raise_exception=True)
            content = dict(serializer.validated_data)
            expected_version = content.pop('expected_version', None)
            content.pop('id', None)
            if expected_version is not None and expected_version != item.version:
                raise Conflict('This draft changed. Reload it before saving.')
            if content != item.draft:
                fields = draft_fields(content)
                if using_graph():
                    update_breakdown(item, version=item.version + 1, **fields)
                else:
                    for field, value in fields.items():
                        setattr(item, field, value)
                    item.version += 1
                    item.save()
            return self.serialize_detail(item)

    @swagger_auto_schema(request_body=RevisionExpectationSerializer)
    @action(detail=True, methods=['post'])
    def publish(self, request, **kwargs):
        with (nullcontext() if using_graph() else transaction.atomic()):
            item = self.lock_item(**kwargs)
            expectation = RevisionExpectationSerializer(data=request.data)
            expectation.is_valid(raise_exception=True)
            if expectation.validated_data.get('expected_version', item.version) != item.version:
                raise Conflict('This draft changed. Reload it before publishing.')
            content = BreakdownInputSerializer(instance=item, data=item.draft)
            content.is_valid(raise_exception=True)
            validate_publication(content.validated_data)
            if using_graph():
                get_or_create_breakdown_revision(
                    item, item.version, dict(content.validated_data)
                )
                update_breakdown(
                    item,
                    status=GrammarBreakdown.Status.PUBLISHED,
                    published_version=item.version,
                )
            else:
                GrammarBreakdownRevision.objects.get_or_create(
                    breakdown=item, version=item.version, defaults={'content': dict(content.validated_data)},
                )
                item.status = GrammarBreakdown.Status.PUBLISHED
                item.published_version = item.version
                item.save(update_fields=['status', 'published_version', 'updated_at'])
            return self.serialize_detail(item)

    @action(detail=True, methods=['post'])
    def archive(self, request, **kwargs):
        with (nullcontext() if using_graph() else transaction.atomic()):
            item = self.lock_item(**kwargs)
            if breakdown_has_lesson_references(item):
                raise Conflict('Remove this breakdown from its lessons before archiving.')
            if using_graph():
                update_breakdown(item, status=GrammarBreakdown.Status.ARCHIVED)
            else:
                item.status = GrammarBreakdown.Status.ARCHIVED
                item.save(update_fields=['status', 'updated_at'])
            return self.serialize_detail(item)

    @action(detail=True, methods=['post'])
    def duplicate(self, request, **kwargs):
        source = self.get_object()
        content = {**source.draft, 'title': f'{source.title[:193]} (copy)'}
        key = f'grammar_{uuid4().hex}'
        if using_graph():
            item = create_breakdown(key, **draft_fields(content))
        else:
            item = GrammarBreakdown.objects.create(pk=key, **draft_fields(content))
        return self.serialize_detail(item, status.HTTP_201_CREATED)

    @action(detail=True, methods=['get'])
    def lessons(self, request, **kwargs):
        item = self.get_object()
        if using_graph():
            links = GraphRepository(GrammarLessonBreakdown).filter(
                breakdown=item,
                select_related=('lesson', 'revision'),
                order_by=('lesson__title', 'lesson_id'),
            )
            rows = [
                {
                    'lesson_id': link.lesson_id,
                    'lesson__title': link.lesson.title,
                    'lesson__type': link.lesson.type,
                    'revision__version': link.revision.version,
                }
                for link in links
            ]
        else:
            links = item.lesson_references.order_by('lesson__title', 'lesson_id')
            rows = links.values('lesson_id', 'lesson__title', 'lesson__type', 'revision__version')
        page = self.paginate_queryset(rows)
        return self.get_paginated_response([
            {'id': row['lesson_id'], 'title': row['lesson__title'], 'type': row['lesson__type'],
             'version': row['revision__version']}
            for row in page
        ])

    def destroy(self, request, *args, **kwargs):
        if using_graph():
            item = self.get_object()
            if item.published_version is not None or breakdown_has_lesson_references(item):
                raise Conflict('Published breakdowns must be archived.')
            delete_breakdown(item)
            return Response(status=status.HTTP_204_NO_CONTENT)
        with transaction.atomic():
            item = self.lock_item(**kwargs)
            if item.published_version is not None or item.lesson_references.exists():
                raise Conflict('Published breakdowns must be archived.')
            item.delete()
            return Response(status=status.HTTP_204_NO_CONTENT)


class PublishedGrammarBreakdownViewSet(mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [GatewayAdminOrReadOnly]
    serializer_class = PublishedBreakdownSerializer
    lookup_field = 'breakdown_id'
    lookup_value_regex = r'[A-Za-z0-9_-]{1,64}'

    def get_queryset(self):
        return published_revisions()

    def get_object(self):
        if not using_graph():
            return super().get_object()
        breakdown_id = self.kwargs[self.lookup_field]
        try:
            breakdown = GraphRepository(GrammarBreakdown).get_by_pk(breakdown_id)
        except GrammarBreakdown.DoesNotExist:
            raise Http404
        if (
            breakdown.status != GrammarBreakdown.Status.PUBLISHED
            or breakdown.published_version is None
        ):
            raise Http404
        revision = GraphRepository(GrammarBreakdownRevision).first(
            breakdown_id=breakdown.pk, version=breakdown.published_version
        )
        if revision is None:
            raise Http404
        self.check_object_permissions(self.request, revision)
        return revision
