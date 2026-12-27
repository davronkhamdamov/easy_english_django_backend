"""Low-level Neo4j Aura access for the VPS deployment.

The row graph is shared with ``scripts/neo4j_migrate.py`` and the Go gateway:
one ``:Row:T_<table>`` node per relational row, with ``_key``, ``_table``,
``_pk`` metadata and ``:FK`` edges for foreign keys. Local development does
not set NEO4J_URI and therefore never creates a client or opens a connection.
"""

from __future__ import annotations

import base64
import datetime as dt
import decimal
import json
import os
import sys
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

GRAPH_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


def canonical_json(value: Any) -> str:
    """Stable JSON matching the migration script's canonical encoding."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def graph_time(value: dt.datetime | dt.date | None) -> str | None:
    """Return the canonical fixed-width UTC representation stored in Neo4j."""
    if value is None or isinstance(value, str):
        return value
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt.timezone.utc)
        else:
            value = value.astimezone(dt.timezone.utc)
        return value.strftime(GRAPH_TIME_FORMAT)
    if isinstance(value, dt.date):
        return value.isoformat()
    raise TypeError(f"Unsupported graph time value: {type(value).__name__}")


def parse_graph_time(value: Any) -> dt.datetime | None:
    """Parse the canonical UTC string (and RFC3339 strings from other tools)."""
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.strptime(value, GRAPH_TIME_FORMAT).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        try:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None


def encode_value(value: Any) -> Any:
    """Convert a Python value into a Neo4j-safe scalar/JSON-string property."""
    if value is None:
        return None
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, dt.datetime):
        return graph_time(value)
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, dt.time):
        return value.isoformat()
    if isinstance(value, dt.timedelta):
        return value.total_seconds()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, (dict, list, tuple)):
        return canonical_json(value)
    return str(value)


def row_key(table: str, primary_key_values: Sequence[Any]) -> str:
    """Stable node key shared with the migration script and Go gateway."""
    return f"{table}:{canonical_json(list(primary_key_values))}"


def row_properties(
    table: str,
    primary_key_columns: Sequence[str],
    data: Mapping[str, Any],
) -> dict[str, Any]:
    """Build metadata and data properties for a row node.

    Null values are omitted because Neo4j does not store null properties. The
    migration-only ``_hash`` field is not added to runtime writes.
    """
    if not primary_key_columns:
        raise ValueError(f"Table {table!r} has no primary key columns")
    encoded_data = {key: encode_value(value) for key, value in data.items()}
    primary_key = {}
    for column in primary_key_columns:
        value = encoded_data.get(column)
        if value is None:
            raise ValueError(f"Table {table!r} is missing primary key column {column!r}")
        primary_key[column] = value
    properties = {key: value for key, value in encoded_data.items() if value is not None}
    properties.update(
        {
            "_key": row_key(table, list(primary_key.values())),
            "_table": table,
            "_pk": canonical_json(primary_key),
        }
    )
    return properties


@dataclass(frozen=True)
class Neo4jSettings:
    uri: str = ""
    username: str = "neo4j"
    password: str = ""
    database: str = "neo4j"

    @property
    def enabled(self) -> bool:
        return bool(self.uri)

    def validate(self) -> None:
        if not self.uri:
            raise ValueError("NEO4J_URI is required")
        if not self.username or not self.password:
            raise ValueError("NEO4J_USERNAME and NEO4J_PASSWORD are required")

    @classmethod
    def from_env(cls) -> "Neo4jSettings":
        return cls(
            uri=os.environ.get("NEO4J_URI", ""),
            username=os.environ.get("NEO4J_USERNAME", "neo4j"),
            password=os.environ.get("NEO4J_PASSWORD", ""),
            database=os.environ.get("NEO4J_DATABASE", "neo4j"),
        )


class GraphTransaction:
    """Run repository queries inside an existing graph transaction."""

    def __init__(self, transaction: Any) -> None:
        self._transaction = transaction

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        result = self._transaction.run(cypher, dict(params or {}))
        return [record.data() for record in result]

    def atomic(self) -> nullcontext[GraphTransaction]:
        return nullcontext(self)


class GraphClient:
    """Lazy Aura client. It opens no driver until a query is actually made."""

    def __init__(self, settings: Neo4jSettings | None = None, driver: Any = None) -> None:
        self.settings = settings or Neo4jSettings.from_env()
        self._driver = driver
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return self.settings.enabled

    def _get_driver(self) -> Any:
        if self._driver is not None:
            return self._driver
        with self._lock:
            if self._driver is None:
                self.settings.validate()
                from neo4j import GraphDatabase

                self._driver = GraphDatabase.driver(
                    self.settings.uri,
                    auth=(self.settings.username, self.settings.password),
                    # Empty optional tables are normal during the phased
                    # migration; unknown-label/property warnings are noise.
                    notifications_disabled_categories=["UNRECOGNIZED"],
                )
        return self._driver

    def query(self, cypher: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        """Run one Cypher statement and return rows as dictionaries.

        Neo4j's driver handles one statement per call. Use ``properties(n)`` in
        RETURN clauses when a row map is expected rather than a Node object.
        """
        driver = self._get_driver()
        with driver.session(database=self.settings.database) as session:
            result = session.run(cypher, dict(params or {}))
            return [record.data() for record in result]

    @contextmanager
    def atomic(self) -> Iterator[GraphTransaction]:
        """Commit or roll back a group of writes together."""
        driver = self._get_driver()
        with driver.session(database=self.settings.database) as session:
            with session.begin_transaction() as transaction:
                yield GraphTransaction(transaction)

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None


_graph_client: GraphClient | None = None
_graph_client_lock = threading.Lock()


def get_graph_client() -> GraphClient:
    """Return the process-wide lazy graph client."""
    global _graph_client
    if _graph_client is None:
        with _graph_client_lock:
            if _graph_client is None:
                _graph_client = GraphClient()
    return _graph_client


def graph_backend_enabled() -> bool:
    """Return whether feature code should use Neo4j in this process.

    Normal Django test runs use their relational test database even when
    NEO4J_URI is present in the shell. Graph integration tests must opt in with
    TEST_NEO4J=1, which keeps accidental writes to Aura from ORM tests.
    """
    if "test" in sys.argv and os.environ.get("TEST_NEO4J") != "1":
        return False
    return get_graph_client().enabled
