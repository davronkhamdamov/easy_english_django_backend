"""DRF ModelViewSet support for features with a Neo4j graph path.

The ORM remains the default local backend. When NEO4J_URI is configured, the
mixin serves list/retrieve/create/update/delete from GraphRepository while
keeping the existing serializers, permissions, and response shapes.
"""

from __future__ import annotations

import re

from django.http import Http404
from rest_framework import serializers, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.validators import UniqueValidator

from .graph import graph_backend_enabled
from .graph_repository import GraphQueryError, GraphRepository

_SIMPLE_ORDERING = re.compile(r"^-?[A-Za-z_][A-Za-z0-9_]*(__[A-Za-z_][A-Za-z0-9_]*)*$")


class GraphRelatedManager:
    """Minimal manager API for DRF relation-field validation on graph rows."""

    def __init__(self, model, client=None):
        self.model = model
        self.client = client

    def _repository(self) -> GraphRepository:
        return GraphRepository(self.model, client=self.client)

    def get(self, **kwargs):
        return self._repository().get(**kwargs)

    def filter(self, **kwargs):
        return self._repository().filter(**kwargs)

    def all(self):
        return self._repository().all()

    def exists(self, **kwargs) -> bool:
        return self._repository().exists(**kwargs)

    def __iter__(self):
        return iter(self.all())

    def __len__(self):
        return len(self.all())

    def __getitem__(self, item):
        return self.all()[item]


class GraphModelViewSet(viewsets.ModelViewSet):
    """ModelViewSet that switches to GraphRepository when NEO4J_URI is set."""

    graph_enabled = staticmethod(graph_backend_enabled)
    graph_select_related: tuple[str, ...] = ()

    def get_graph_model(self):
        return self.queryset.model

    def get_graph_repository(self) -> GraphRepository:
        return GraphRepository(self.get_graph_model())

    def get_graph_ordering(self):
        model = self.get_graph_model()
        ordering = tuple(getattr(model._meta, "ordering", ()) or ())
        if not ordering or any(not _SIMPLE_ORDERING.match(term) for term in ordering):
            return None
        return ordering

    def get_queryset(self):
        if not self.graph_enabled():
            return super().get_queryset()
        if getattr(self, "swagger_fake_view", False):
            return []
        repository = self.get_graph_repository()
        return repository.all(
            order_by=self.get_graph_ordering(),
            select_related=self.graph_select_related,
        )

    def filter_queryset(self, queryset):
        if not self.graph_enabled():
            return super().filter_queryset(queryset)
        if getattr(self, "filter_backends", None):
            raise GraphQueryError(
                "filter_backends are not supported by the graph ModelViewSet; "
                "apply filters inside get_queryset instead"
            )
        return list(queryset)

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup_url_kwarg = self.lookup_url_kwarg or self.lookup_field
        lookup_value = self.kwargs[lookup_url_kwarg]
        repository = self.get_graph_repository()
        try:
            if self.lookup_field == "pk":
                instance = repository.get_by_pk(
                    lookup_value, select_related=self.graph_select_related
                )
            else:
                instance = repository.get(
                    select_related=self.graph_select_related,
                    **{self.lookup_field: lookup_value},
                )
        except self.get_graph_model().DoesNotExist:
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance

    def get_serializer(self, *args, **kwargs):
        serializer = super().get_serializer(*args, **kwargs)
        if self.graph_enabled() and not kwargs.get("many", False):
            # UniqueValidator queries the relational manager. The graph path
            # validates the primary key against Neo4j in perform_create instead.
            for field in serializer.fields.values():
                if hasattr(field, "validators"):
                    field.validators = [
                        validator
                        for validator in field.validators
                        if not isinstance(validator, UniqueValidator)
                    ]
                # PrimaryKeyRelatedField/SlugRelatedField resolve writable
                # targets with queryset.get(...). Point those lookups at Aura.
                for target in (field, getattr(field, "child_relation", None)):
                    queryset = getattr(target, "queryset", None)
                    model = getattr(queryset, "model", None)
                    if target is not None and model is not None:
                        target.queryset = GraphRelatedManager(
                            model, client=self.get_graph_repository().client
                        )
        return serializer

    def _graph_primary_key_value(self, repository, data):
        model = self.get_graph_model()
        pk_field = model._meta.pk
        if pk_field.attname not in data:
            return None
        return data[pk_field.attname]

    def perform_create(self, serializer):
        if not self.graph_enabled():
            return super().perform_create(serializer)
        model = self.get_graph_model()
        pk_field = model._meta.pk
        data = dict(serializer.validated_data)
        repository = self.get_graph_repository()
        pk_value = self._graph_primary_key_value(repository, data)
        if pk_value is not None and repository.exists(**{pk_field.attname: pk_value}):
            raise ValidationError({pk_field.name: ["This field must be unique."]})
        try:
            instance = repository.create(**data)
        except Exception as exc:  # Neo4j uniqueness / schema errors become 400s.
            if "already exists" in str(exc).lower():
                raise ValidationError({"detail": "A record with this key already exists."})
            raise
        serializer.instance = instance

    def perform_update(self, serializer):
        if not self.graph_enabled():
            return super().perform_update(serializer)
        model = self.get_graph_model()
        pk_field = model._meta.pk
        data = dict(serializer.validated_data)
        if pk_field.attname in data and data[pk_field.attname] != getattr(
            serializer.instance, pk_field.attname
        ):
            raise ValidationError(
                {pk_field.name: ["The primary key cannot be changed after creation."]}
            )
        repository = self.get_graph_repository()
        try:
            repository.update(serializer.instance, **data)
        except Exception as exc:
            if "already exists" in str(exc).lower():
                raise ValidationError({"detail": "A record with this key already exists."})
            raise
        serializer.instance = serializer.instance

    def perform_destroy(self, instance):
        if not self.graph_enabled():
            return super().perform_destroy(instance)
        self.get_graph_repository().delete(instance)
