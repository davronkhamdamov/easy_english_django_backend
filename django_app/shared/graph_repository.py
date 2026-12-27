"""Model-aware repository for the Neo4j row graph used by the VPS deployment.

The existing Django models describe the schema (field types, defaults, primary
keys, and foreign keys), but this repository performs all persistence through
Cypher. It is intended for feature-by-feature migration away from the Django
ORM; local development keeps using the ORM unless NEO4J_URI is configured.

Supported lookups are deliberately explicit: forward relations, exact,
iexact, isnull, in, range comparisons, string contains/startswith/endswith,
and regex. Reverse/M2M filters and JSON key transforms raise GraphQueryError
rather than silently returning incomplete results.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Mapping, Sequence

from django.db.models.deletion import ProtectedError, RestrictedError
from django.db.models.fields.reverse_related import ManyToOneRel, OneToOneRel
from django.db import IntegrityError, models

from . import graph
from .graph import GraphClient, GraphTransaction, get_graph_client


class GraphQueryError(NotImplementedError):
    """The requested Django lookup is not implemented by the graph repository."""


_LOOKUP_OPERATORS = {
    "exact",
    "iexact",
    "isnull",
    "in",
    "gt",
    "gte",
    "lt",
    "lte",
    "contains",
    "icontains",
    "startswith",
    "istartswith",
    "endswith",
    "iendswith",
    "regex",
}


def _cypher_ident(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def _label(table: str) -> str:
    import re

    return "T_" + re.sub(r"[^A-Za-z0-9_]", "_", table)


@dataclass
class _ModelMeta:
    model: type[models.Model]
    table: str
    label: str
    pk: models.Field
    concrete_fields: tuple[models.Field, ...]
    fields_by_name: dict[str, models.Field]


@lru_cache(maxsize=None)
def _model_meta(model: type[models.Model]) -> _ModelMeta:
    fields_by_name: dict[str, models.Field] = {}
    concrete_fields = tuple(model._meta.concrete_fields)
    for field in concrete_fields:
        fields_by_name[field.name] = field
        fields_by_name[field.attname] = field
    return _ModelMeta(
        model=model,
        table=model._meta.db_table,
        label=_label(model._meta.db_table),
        pk=model._meta.pk,
        concrete_fields=concrete_fields,
        fields_by_name=fields_by_name,
    )


def _get_field(meta: _ModelMeta, name: str) -> models.Field:
    if name == "pk":
        return meta.pk
    field = meta.fields_by_name.get(name)
    if field is None:
        raise GraphQueryError(
            f"{meta.model.__name__} has no concrete field {name!r}; "
            "reverse/M2M lookups are not supported"
        )
    return field


def _is_forward_relation(field: models.Field) -> bool:
    return bool(
        field.is_relation
        and getattr(field, "concrete", False)
        and (getattr(field, "many_to_one", False) or getattr(field, "one_to_one", False))
    )


def _value_for_storage(field: models.Field, value: Any) -> Any:
    if value is None:
        return None
    if _is_forward_relation(field):
        value = getattr(value, "pk", value)
        return graph.encode_value(field.target_field.to_python(value))
    if field.get_internal_type() == "JSONField":
        return graph.encode_value(value)
    try:
        value = field.to_python(value)
    except (TypeError, ValueError):
        # Let validation/Cypher report the malformed value rather than hiding it.
        pass
    return graph.encode_value(value)


def _decode_field(field: models.Field, value: Any) -> Any:
    if value is None:
        return None
    if _is_forward_relation(field):
        return field.target_field.to_python(value)
    if field.get_internal_type() == "BinaryField":
        return base64.b64decode(value)
    if field.get_internal_type() == "JSONField":
        return json.loads(value) if isinstance(value, str) else value
    return field.to_python(value)


class _QueryCompiler:
    """Build one MATCH query for filters and ordering on a single model."""

    def __init__(self, meta: _ModelMeta) -> None:
        self.meta = meta
        self.conditions: list[str] = []
        self.params: dict[str, Any] = {}
        # path -> (field used from parent, target model, alias)
        self.joins: dict[tuple[str, ...], tuple[models.Field, type[models.Model], str]] = {}
        self.aliases: dict[tuple[str, ...], str] = {(): "n"}
        self.order: list[str] = []

    def _new_param(self, value: Any) -> str:
        name = f"p{len(self.params)}"
        self.params[name] = value
        return "$" + name

    def _join(self, parent_path: tuple[str, ...], field: models.Field) -> tuple[str, type[models.Model]]:
        path = parent_path + (field.name,)
        current = self.joins.get(path)
        if current is None:
            target = field.related_model
            alias = f"j{len(self.joins)}"
            self.joins[path] = (field, target, alias)
            self.aliases[path] = alias
            return alias, target
        return current[2], current[1]

    def add_filter(self, lookup: str, value: Any) -> None:
        parts = lookup.split("__")
        operator = "exact"
        if len(parts) > 1 and parts[-1] in _LOOKUP_OPERATORS:
            operator = parts[-1]
            parts = parts[:-1]
        if not parts:
            raise GraphQueryError(f"Invalid lookup {lookup!r}")

        model = self.meta.model
        path: tuple[str, ...] = ()
        alias = "n"
        field: models.Field | None = None
        for index, segment in enumerate(parts):
            field = _get_field(_model_meta(model), segment)
            is_last = index == len(parts) - 1
            if is_last:
                break
            if not _is_forward_relation(field):
                raise GraphQueryError(
                    f"Lookup {lookup!r} traverses a reverse, M2M, JSON, or non-relation field"
                )
            alias, model = self._join(path, field)
            path = path + (field.name,)
        assert field is not None
        prop = f"{alias}.{_cypher_ident(field.column)}"

        if operator == "isnull":
            self.conditions.append(f"{prop} IS {'NULL' if value else 'NOT NULL'}")
            return

        relation = _is_forward_relation(field)
        if relation and operator not in {"exact", "iexact", "in"}:
            raise GraphQueryError(
                f"Lookup {lookup!r}: relation lookups support only exact, isnull, and in"
            )

        if operator == "in":
            if value is None:
                self.conditions.append("false")
                return
            values = list(value)
            if not values:
                self.conditions.append("false")
                return
            if relation:
                converted = [
                    getattr(item, "pk", item) if item is not None else None for item in values
                ]
                converted = [
                    graph.encode_value(field.target_field.to_python(item))
                    if item is not None
                    else None
                    for item in converted
                ]
            else:
                converted = [_value_for_storage(field, item) for item in values]
            self.conditions.append(f"{prop} IN {self._new_param(converted)}")
            return

        if value is None and operator in {"exact", "iexact"}:
            self.conditions.append(f"{prop} IS NULL")
            return

        if operator in {"exact", "iexact"}:
            stored = _value_for_storage(field, value)
            if operator == "exact":
                self.conditions.append(f"{prop} = {self._new_param(stored)}")
            else:
                self.conditions.append(
                    f"toLower(toString({prop})) = {self._new_param(str(stored).lower())}"
                )
            return

        if operator in {"gt", "gte", "lt", "lte"}:
            stored = _value_for_storage(field, value)
            symbol = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[operator]
            self.conditions.append(f"{prop} {symbol} {self._new_param(stored)}")
            return

        text = str(value)
        if operator in {"contains", "icontains", "startswith", "istartswith", "endswith", "iendswith"}:
            case_insensitive = operator.startswith("i")
            base_operator = operator[1:] if case_insensitive else operator
            left = f"toLower(toString({prop}))" if case_insensitive else f"toString({prop})"
            needle = text.lower() if case_insensitive else text
            if base_operator == "contains":
                expression = "CONTAINS"
            elif base_operator == "startswith":
                expression = "STARTS WITH"
            else:
                expression = "ENDS WITH"
            self.conditions.append(f"{left} {expression} {self._new_param(needle)}")
            return

        if operator == "regex":
            self.conditions.append(f"toString({prop}) =~ {self._new_param(text)}")
            return

        raise GraphQueryError(f"Unsupported lookup operator {operator!r} in {lookup!r}")

    def add_order(self, term: str) -> None:
        if term == "?":
            self.order.append("rand()")
            return
        descending = term.startswith("-")
        segments = (term[1:] if descending else term).split("__")
        model = self.meta.model
        path: tuple[str, ...] = ()
        alias = "n"
        field: models.Field | None = None
        for index, segment in enumerate(segments):
            field = _get_field(_model_meta(model), segment)
            if index < len(segments) - 1:
                if not _is_forward_relation(field):
                    raise GraphQueryError(
                        f"order_by {term!r} traverses an unsupported relation"
                    )
                alias, model = self._join(path, field)
                path = path + (field.name,)
        assert field is not None
        self.order.append(
            f"{alias}.{_cypher_ident(field.column)} {'DESC' if descending else 'ASC'}"
        )

    def query_parts(self) -> tuple[str, str, dict[str, Any]]:
        match = f"MATCH (n:Row:{_cypher_ident(self.meta.label)})"
        join_matches = []
        for path in sorted(self.joins, key=len):
            field, target, alias = self.joins[path]
            parent_alias = self.aliases[path[:-1]]
            column_param = self._new_param(field.column)
            child_label = _cypher_ident(_label(target._meta.db_table))
            join_matches.append(
                f"MATCH ({parent_alias})-[:FK {{column: {column_param}}}]->({alias}:Row:{child_label})"
            )
        where = ""
        if self.conditions:
            where = " WHERE " + " AND ".join(f"({condition})" for condition in self.conditions)
        return "\n".join([match, *join_matches]) + where, ", ".join(self.order), self.params


class GraphRepository:
    """Persistence helper for one Django model on the Neo4j row graph."""

    def __init__(self, model: type[models.Model], client: GraphClient | GraphTransaction | None = None) -> None:
        self.model = model
        self.meta = _model_meta(model)
        self.client = client or get_graph_client()

    # -- reading ---------------------------------------------------------

    def _hydrate(
        self,
        record: Mapping[str, Any],
        *,
        select_related: Sequence[str] = (),
        related_cache: dict[tuple[type, Any], models.Model | None] | None = None,
    ) -> models.Model:
        kwargs: dict[str, Any] = {}
        for field in self.meta.concrete_fields:
            if field.attname in record:
                kwargs[field.attname] = _decode_field(field, record[field.attname])
            elif field.null:
                kwargs[field.attname] = None
        instance = self.model(**kwargs)
        instance._state.adding = False
        if select_related:
            cache = related_cache if related_cache is not None else {}
            for name in select_related:
                if "__" in name:
                    raise GraphQueryError("Nested select_related paths are not supported")
                field = _get_field(self.meta, name)
                if not _is_forward_relation(field):
                    raise GraphQueryError(f"select_related field {name!r} is not a forward relation")
                value = getattr(instance, field.attname)
                if value is None:
                    instance._state.fields_cache[field.name] = None
                    continue
                target_repo = GraphRepository(field.related_model, client=self.client)
                target_value = target_repo._decode_primary_key(value)
                cache_key = (field.related_model, graph.encode_value(target_value))
                if cache_key not in cache:
                    try:
                        cache[cache_key] = target_repo.get_by_pk(target_value)
                    except field.related_model.DoesNotExist:
                        cache[cache_key] = None
                instance._state.fields_cache[field.name] = cache[cache_key]
        return instance

    def _decode_primary_key(self, value: Any) -> Any:
        converter = getattr(self.meta.pk, "to_python", None)
        return converter(value) if converter and value is not None else value

    def filter(
        self,
        *,
        order_by: str | Sequence[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        select_related: str | Sequence[str] | None = None,
        **lookups: Any,
    ) -> list[models.Model]:
        compiler = _QueryCompiler(self.meta)
        for lookup, value in lookups.items():
            compiler.add_filter(lookup, value)
        order_terms = [order_by] if isinstance(order_by, str) else list(order_by or [])
        for term in order_terms:
            compiler.add_order(term)
        match, order, params = compiler.query_parts()
        cypher = f"{match} RETURN properties(n) AS row"
        if order:
            cypher += f" ORDER BY {order}"
        if offset:
            cypher += " SKIP $offset"
            params["offset"] = int(offset)
        if limit is not None:
            cypher += " LIMIT $limit"
            params["limit"] = int(limit)
        rows = self.client.query(cypher, params)
        related = (select_related,) if isinstance(select_related, str) else tuple(select_related or ())
        related_cache: dict[tuple[type, Any], models.Model | None] = {}
        return [
            self._hydrate(row["row"], select_related=related, related_cache=related_cache)
            for row in rows
            if row.get("row") is not None
        ]

    def all(
        self,
        *,
        order_by: str | Sequence[str] | None = None,
        limit: int | None = None,
        offset: int | None = None,
        select_related: str | Sequence[str] | None = None,
    ) -> list[models.Model]:
        return self.filter(
            order_by=order_by,
            limit=limit,
            offset=offset,
            select_related=select_related,
        )

    def first(
        self,
        *,
        order_by: str | Sequence[str] | None = None,
        select_related: str | Sequence[str] | None = None,
        **lookups: Any,
    ) -> models.Model | None:
        rows = self.filter(order_by=order_by, limit=1, select_related=select_related, **lookups)
        return rows[0] if rows else None

    def get(
        self,
        *,
        select_related: str | Sequence[str] | None = None,
        **lookups: Any,
    ) -> models.Model:
        rows = self.filter(limit=2, select_related=select_related, **lookups)
        if not rows:
            raise self.model.DoesNotExist(
                f"{self.model.__name__} matching query does not exist"
            )
        if len(rows) > 1:
            raise self.model.MultipleObjectsReturned(
                f"get() returned more than one {self.model.__name__}"
            )
        return rows[0]

    def get_by_pk(
        self,
        pk: Any,
        *,
        select_related: str | Sequence[str] | None = None,
    ) -> models.Model:
        return self.get(select_related=select_related, **{self.meta.pk.attname: pk})

    def count(self, **lookups: Any) -> int:
        compiler = _QueryCompiler(self.meta)
        for lookup, value in lookups.items():
            compiler.add_filter(lookup, value)
        match, _, params = compiler.query_parts()
        rows = self.client.query(
            f"{match} RETURN count(n) AS count", params
        )
        return int(rows[0]["count"]) if rows else 0

    def exists(self, **lookups: Any) -> bool:
        return bool(self.filter(limit=1, **lookups))

    # -- writing ---------------------------------------------------------

    def _next_auto_id(self) -> int:
        pk = self.meta.pk
        prop = _cypher_ident(pk.column)
        max_rows = self.client.query(
            f"MATCH (n:Row:{_cypher_ident(self.meta.label)}) "
            f"WHERE n.{prop} IS NOT NULL RETURN max(toInteger(n.{prop})) AS max_id"
        )
        maximum = int(max_rows[0]["max_id"] or 0) if max_rows else 0
        rows = self.client.query(
            "MERGE (s:Sequence {table: $table}) "
            "SET s.value = (CASE WHEN coalesce(s.value, -1) < $max_id THEN $max_id "
            "ELSE coalesce(s.value, -1) END) + 1 "
            "RETURN s.value AS value",
            {"table": self.meta.table, "max_id": maximum},
        )
        return int(rows[0]["value"])

    def _prepare_for_write(self, instance: models.Model, add: bool) -> None:
        pk = self.meta.pk
        if isinstance(pk, (models.AutoField, models.BigAutoField)) and getattr(instance, pk.attname) is None:
            setattr(instance, pk.attname, self._next_auto_id())
        for field in self.meta.concrete_fields:
            if getattr(field, "auto_now", False) or getattr(field, "auto_now_add", False):
                setattr(instance, field.attname, field.pre_save(instance, add))

    def _row_properties(self, instance: models.Model) -> dict[str, Any]:
        data = {
            field.attname: getattr(instance, field.attname)
            for field in self.meta.concrete_fields
        }
        return graph.row_properties(
            self.meta.table,
            [self.meta.pk.column],
            data,
        )

    def _foreign_key_edges(self, instance: models.Model) -> list[dict[str, str]]:
        edges: list[dict[str, str]] = []
        for field in self.meta.concrete_fields:
            if not _is_forward_relation(field):
                continue
            value = getattr(instance, field.attname)
            if value is None:
                continue
            target = _model_meta(field.related_model)
            encoded = graph.encode_value(field.target_field.to_python(value))
            edges.append(
                {
                    "parent": graph.row_key(target.table, [encoded]),
                    "column": field.column,
                    "name": f"{self.meta.table}_{field.column}_fk",
                }
            )
        return edges

    def _refresh_foreign_keys(
        self, client: GraphTransaction, instance: models.Model, key: str, *, remove_existing: bool,
    ) -> None:
        edges = self._foreign_key_edges(instance)
        if remove_existing:
            client.query(
                "MATCH (n:Row {_key: $key})-[r:FK]->() DELETE r",
                {"key": key},
            )
        if edges:
            rows = client.query(
                "MATCH (n:Row {_key: $key}) "
                "UNWIND $edges AS edge "
                "MATCH (p:Row {_key: edge.parent}) "
                "MERGE (n)-[r:FK {column: edge.column}]->(p) "
                "SET r.name = edge.name RETURN count(r) AS linked",
                {"key": key, "edges": edges},
            )
            if rows[0]["linked"] != len(edges):
                raise IntegrityError(f"A foreign key target for {self.model.__name__} does not exist")

    def create(self, **kwargs: Any) -> models.Model:
        instance = self.model(**kwargs)
        self._prepare_for_write(instance, add=True)
        props = self._row_properties(instance)
        with self.client.atomic() as client:
            client.query(
                f"CREATE (n:Row:{_cypher_ident(self.meta.label)}) SET n = $props",
                {"props": props},
            )
            self._refresh_foreign_keys(client, instance, props["_key"], remove_existing=False)
        instance._state.adding = False
        return instance

    def update(self, instance: models.Model, **changes: Any) -> models.Model:
        for key, value in changes.items():
            setattr(instance, key, value)
        self._prepare_for_write(instance, add=False)
        props = self._row_properties(instance)
        key = props["_key"]
        with self.client.atomic() as client:
            rows = client.query(
                f"MATCH (n:Row:{_cypher_ident(self.meta.label)} {{_key: $key}}) "
                "SET n = $props RETURN count(n) AS matched",
                {"key": key, "props": props},
            )
            if not rows or int(rows[0]["matched"]) == 0:
                raise self.model.DoesNotExist(
                    f"{self.model.__name__} matching query does not exist"
                )
            self._refresh_foreign_keys(client, instance, key, remove_existing=True)
        return instance

    def delete(self, instance_or_pk: models.Model | Any) -> int:
        """Delete a row and apply Django's declared on_delete behavior.

        Reverse foreign keys honor CASCADE, SET_NULL, PROTECT, RESTRICT, and
        DO_NOTHING. Auto-created/explicit M2M through rows that point at this
        row are deleted as well. The return value is the total number of row
        nodes removed, including dependents.
        """
        pk = (
            getattr(instance_or_pk, self.meta.pk.attname)
            if isinstance(instance_or_pk, models.Model)
            else instance_or_pk
        )
        with self.client.atomic() as client:
            return GraphRepository(self.model, client=client)._delete(pk, set())

    def _delete(self, pk: Any, visited: set[tuple[str, str]]) -> int:
        visit_key = (self.meta.table, graph.encode_value(pk))
        if visit_key in visited:
            return 0
        visited.add(visit_key)
        total = 0

        for relation in self.model._meta.related_objects:
            if not isinstance(relation, (ManyToOneRel, OneToOneRel)):
                continue
            on_delete = relation.on_delete
            if on_delete is models.DO_NOTHING:
                continue
            related_repo = GraphRepository(relation.related_model, client=self.client)
            filter_name = relation.field.name
            children = related_repo.filter(**{filter_name: pk})
            if not children:
                continue
            if on_delete is models.CASCADE:
                for child in children:
                    total += related_repo._delete(child.pk, visited)
            elif on_delete is models.SET_NULL:
                for child in children:
                    related_repo.update(child, **{filter_name: None})
            elif on_delete is models.PROTECT:
                raise ProtectedError(
                    f"Cannot delete {self.model.__name__} because protected "
                    f"{relation.related_model.__name__} rows depend on it",
                    set(children),
                )
            elif on_delete is models.RESTRICT:
                raise RestrictedError(
                    f"Cannot delete {self.model.__name__} because restricted "
                    f"{relation.related_model.__name__} rows depend on it",
                    set(children),
                )
            else:
                raise GraphQueryError(
                    f"Unsupported on_delete behavior for {relation.related_model.__name__}.{filter_name}"
                )

        for field in self.model._meta.local_many_to_many:
            through_model = field.remote_field.through
            if through_model is None:
                continue
            through_repo = GraphRepository(through_model, client=self.client)
            source_field = field.m2m_field_name()
            for through_row in through_repo.filter(**{source_field: pk}):
                total += through_repo._delete(through_row.pk, visited)

        key = graph.row_key(self.meta.table, [graph.encode_value(pk)])
        rows = self.client.query(
            "OPTIONAL MATCH (n:Row {_key: $key}) "
            "WITH collect(n) AS nodes "
            "FOREACH (x IN nodes | DETACH DELETE x) "
            "RETURN size(nodes) AS deleted",
            {"key": key},
        )
        total += int(rows[0]["deleted"]) if rows else 0
        return total
