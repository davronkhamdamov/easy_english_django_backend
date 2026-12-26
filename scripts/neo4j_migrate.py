#!/usr/bin/env python3
"""Move the Easy English PostgreSQL data set into Neo4j.

The migration is intentionally table-preserving: every PostgreSQL row becomes a
Neo4j node with a ``Row`` label and a table-specific label, and every foreign
key becomes an ``FK`` relationship. This keeps the migration lossless and
verifiable while the application is moved from SQL to Cypher.

Environment:
    Source PostgreSQL (the Django/Go DB_* names):
        DB_NAME, DB_USER, DB_PASSWORD, DB_HOST, DB_PORT
    Target Neo4j (usually Aura):
        NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD, NEO4J_DATABASE (default neo4j)

Examples:
    # No Neo4j connection is opened in dry-run mode.
    python scripts/neo4j_migrate.py --dry-run --output /tmp/easy-neo4j-export

    # Import into Aura. Use --allow-replace only against a fresh/unused target.
    python scripts/neo4j_migrate.py --apply --allow-replace

    # Compare PostgreSQL and Neo4j row sets and FK edges.
    python scripts/neo4j_migrate.py --verify

Only the standard library, psycopg2, and (for --apply/--verify) the official
``neo4j`` Python driver are required. Credentials are never printed.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import decimal
import hashlib
import json
import os
import re
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

import psycopg2
from psycopg2.extras import RealDictCursor


# ---------------------------------------------------------------------------
# Graph naming helpers
# ---------------------------------------------------------------------------


def quote_ident(name: str) -> str:
    """Quote a Cypher identifier."""
    return "`" + name.replace("`", "``") + "`"


def quote_sql_ident(name: str) -> str:
    """Quote a PostgreSQL identifier."""
    return '"' + name.replace('"', '""') + '"'


def label_for_table(table: str) -> str:
    """Return a valid, deterministic Neo4j label for a SQL table."""
    safe = re.sub(r"[^A-Za-z0-9_]", "_", table)
    return "T_" + safe


def canonical_json(value: Any) -> str:
    """Stable JSON used for hashing and for nested JSON property storage."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def encode_value(value: Any) -> Any:
    """Convert a PostgreSQL Python value into a Neo4j-safe scalar/list value.

    Objects, arrays of objects, and JSON values are stored as canonical JSON
    strings because Neo4j properties cannot be nested maps. Dates and datetimes
    are stored as ISO-8601 strings. Binary values are base64 strings. Nullable
    values are omitted from Neo4j properties by the caller.
    """
    if value is None:
        return None
    if isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, dt.datetime):
        # Cypher compares/sorts property values lexicographically. Normalize all
        # timestamps to fixed-width UTC so mixed offsets and missing fractional
        # seconds cannot reorder records in application queries.
        if value.tzinfo is None:
            value = value.replace(tzinfo=dt.timezone.utc)
        else:
            value = value.astimezone(dt.timezone.utc)
        return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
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
    # psycopg2's JSON wrappers decode to Python objects; unknown extension
    # values are kept as text rather than silently dropped.
    return str(value)


def row_key(table: str, primary_key_values: Sequence[Any]) -> str:
    """Stable node key across all tables, including composite primary keys."""
    return f"{table}:{canonical_json(list(primary_key_values))}"


def document_hash(properties: Mapping[str, Any]) -> str:
    """Hash of user data properties, excluding migration metadata."""
    content = {k: v for k, v in properties.items() if not k.startswith("_")}
    return hashlib.sha256(canonical_json(content).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Schema introspection
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ForeignKey:
    name: str
    child_table: str
    child_columns: tuple[str, ...]
    parent_table: str
    parent_columns: tuple[str, ...]

    @property
    def column_label(self) -> str:
        return ",".join(self.child_columns)


@dataclass
class Table:
    name: str
    columns: list[str]
    column_types: dict[str, str]
    primary_key: list[str]
    foreign_keys: list[ForeignKey] = field(default_factory=list)

    @property
    def label(self) -> str:
        return label_for_table(self.name)

    @property
    def key_columns(self) -> list[str]:
        return self.primary_key

SCHEMA_COLUMNS_SQL = """
SELECT c.relname AS table_name, a.attname AS column_name,
       t.typname AS type_name, a.attnum
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_attribute a ON a.attrelid = c.oid
    AND a.attnum > 0 AND NOT a.attisdropped
JOIN pg_type t ON t.oid = a.atttypid
WHERE c.relkind IN ('r', 'p') AND n.nspname = 'public'
ORDER BY c.relname, a.attnum
"""

SCHEMA_PK_SQL = """
SELECT c.relname AS table_name, a.attname AS column_name, k.ord
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
JOIN pg_constraint con ON con.conrelid = c.oid AND con.contype = 'p'
JOIN LATERAL unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord) ON true
JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum = k.attnum
WHERE n.nspname = 'public'
ORDER BY c.relname, k.ord
"""

SCHEMA_FK_SQL = """
SELECT con.conname AS constraint_name, cl.relname AS child_table,
       pa.relname AS parent_table,
       ARRAY(
           SELECT a.attname
           FROM unnest(con.conkey) WITH ORDINALITY AS k(attnum, ord)
           JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
           ORDER BY k.ord
       ) AS child_columns,
       ARRAY(
           SELECT a.attname
           FROM unnest(con.confkey) WITH ORDINALITY AS k(attnum, ord)
           JOIN pg_attribute a ON a.attrelid = con.confrelid AND a.attnum = k.attnum
           ORDER BY k.ord
       ) AS parent_columns
FROM pg_constraint con
JOIN pg_class cl ON cl.oid = con.conrelid
JOIN pg_class pa ON pa.oid = con.confrelid
JOIN pg_namespace n ON n.oid = cl.relnamespace
WHERE con.contype = 'f' AND n.nspname = 'public'
ORDER BY cl.relname, con.conname
"""


def load_schema(conn: Any) -> dict[str, Table]:
    """Read tables, columns, primary keys, and foreign keys from PostgreSQL."""
    tables: dict[str, Table] = {}
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(SCHEMA_COLUMNS_SQL)
        for row in cur.fetchall():
            table = tables.setdefault(
                row["table_name"],
                Table(name=row["table_name"], columns=[], column_types={}, primary_key=[]),
            )
            table.columns.append(row["column_name"])
            table.column_types[row["column_name"]] = row["type_name"]

        cur.execute(SCHEMA_PK_SQL)
        for row in cur.fetchall():
            table = tables.get(row["table_name"])
            if table is not None:
                table.primary_key.append(row["column_name"])

        cur.execute(SCHEMA_FK_SQL)
        for row in cur.fetchall():
            child = tables.get(row["child_table"])
            if child is None:
                continue
            child_columns = tuple(row["child_columns"])
            parent_columns = tuple(row["parent_columns"])
            foreign_key = ForeignKey(
                name=row["constraint_name"],
                child_table=row["child_table"],
                child_columns=child_columns,
                parent_table=row["parent_table"],
                parent_columns=parent_columns,
            )
            child.foreign_keys.append(foreign_key)
    missing_primary_keys = sorted(name for name, table in tables.items() if not table.primary_key)
    if missing_primary_keys:
        raise ValueError(
            "Cannot migrate tables without a primary key: "
            + ", ".join(missing_primary_keys)
        )
    return tables


# ---------------------------------------------------------------------------
# Row export
# ---------------------------------------------------------------------------


def row_document(table: Table, row: Mapping[str, Any]) -> dict[str, Any]:
    """Build the Neo4j node document for one PostgreSQL row."""
    values = {column: row[column] for column in table.columns}
    properties: dict[str, Any] = {}
    for column in table.columns:
        encoded = encode_value(values[column])
        if encoded is not None:
            properties[column] = encoded

    pk_values = [encode_value(values[column]) for column in table.primary_key]
    if any(value is None for value in pk_values):
        raise ValueError(f"NULL primary key in {table.name}")
    key = row_key(table.name, pk_values)
    content_hash = document_hash(properties)
    properties.update(
        {
            "_key": key,
            "_table": table.name,
            "_pk": canonical_json(dict(zip(table.primary_key, pk_values))),
            "_hash": content_hash,
        }
    )
    return {
        "table": table.name,
        "key": key,
        "pk": pk_values,
        "properties": properties,
        "content_hash": content_hash,
    }


def iter_table_documents(
    conn: Any, table: Table, batch_size: int = 2000
) -> Iterator[dict[str, Any]]:
    """Stream all rows of one table in primary-key order."""
    columns = ", ".join(quote_sql_ident(column) for column in table.columns)
    order = ", ".join(quote_sql_ident(column) for column in table.primary_key)
    sql = (
        f"SELECT {columns} FROM {quote_sql_ident(table.name)} "
        f"ORDER BY {order}"
    )
    with conn.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql)
        while True:
            rows = cur.fetchmany(batch_size)
            if not rows:
                break
            for row in rows:
                yield row_document(table, row)


def iter_foreign_key_records(
    table: Table, documents: Iterable[Mapping[str, Any]]
) -> Iterator[dict[str, str]]:
    """Yield FK edge records for one child table.

    A nullable FK with any NULL column is skipped, matching SQL semantics. FK
    values are used as the parent key; ``build_export`` verifies that every FK
    targets the parent table's primary key, as all current Easy English FKs do.
    """
    foreign_keys = [fk for fk in table.foreign_keys if fk.parent_table != table.name]
    for document in documents:
        props = document["properties"]
        for foreign_key in foreign_keys:
            child_values = [props.get(column) for column in foreign_key.child_columns]
            if any(value is None for value in child_values):
                continue
            yield {
                "child": document["key"],
                "parent": row_key(foreign_key.parent_table, child_values),
                "column": foreign_key.column_label,
                "name": foreign_key.name,
                "parent_table": foreign_key.parent_table,
            }


def build_export(
    conn: Any,
    tables: dict[str, Table],
    selected: Sequence[str],
    batch_size: int = 2000,
    output_dir: Path | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, set[str]]]:
    """Export selected tables, validate FK targets, and return a manifest.

    Returns ``(manifest, fk_records, keys_by_table)``. FK targets are checked
    against the rows that were actually exported.
    """
    selected_tables = [tables[name] for name in selected]
    for table in selected_tables:
        for foreign_key in table.foreign_keys:
            parent = tables.get(foreign_key.parent_table)
            if parent is None:
                raise ValueError(
                    f"{table.name}.{foreign_key.name} references a table outside the source schema"
                )
            if (
                foreign_key.parent_table in selected
                and tuple(foreign_key.parent_columns) != tuple(parent.primary_key)
            ):
                raise ValueError(
                    f"{table.name}.{foreign_key.name} references non-primary-key columns "
                    f"{foreign_key.parent_columns} of {parent.name}; this migration requires "
                    "foreign keys to target the parent primary key"
                )
    keys_by_table: dict[str, set[str]] = {}
    manifest_tables: list[dict[str, Any]] = []
    all_fk_records: list[dict[str, str]] = []
    output_dir = output_dir.resolve() if output_dir else None
    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)

    for table in selected_tables:
        keys: set[str] = set()
        table_fk_records: list[dict[str, str]] = []
        content_digests: list[str] = []
        count = 0
        if output_dir is not None:
            out_path = output_dir / f"{table.name}.jsonl"
            out_file = out_path.open("w", encoding="utf-8")
        else:
            out_file = None
        try:
            # Keep one table's node documents in memory only when FK records
            # need to be derived after the full export. Tables are small here;
            # the streaming write keeps the dump usable for larger data sets.
            table_documents: list[dict[str, Any]] = []
            for document in iter_table_documents(conn, table, batch_size=batch_size):
                count += 1
                if document["key"] in keys:
                    raise ValueError(f"Duplicate primary key in {table.name}: {document['key']}")
                keys.add(document["key"])
                content_digests.append(document["content_hash"])
                table_documents.append(document)
                if out_file is not None:
                    out_file.write(canonical_json(document) + "\n")
            table_fk_records = list(iter_foreign_key_records(table, table_documents))
        finally:
            if out_file is not None:
                out_file.close()

        keys_by_table[table.name] = keys
        all_fk_records.extend(table_fk_records)
        manifest_tables.append(
            {
                "table": table.name,
                "label": table.label,
                "primary_key": table.primary_key,
                "columns": table.columns,
                "column_types": table.column_types,
                "rows": count,
                "foreign_keys": [fk.name for fk in table.foreign_keys],
                "content_hash": hashlib.sha256(
                    "\n".join(sorted(content_digests)).encode("utf-8")
                ).hexdigest(),
            }
        )

    # Resolve FK targets after all selected tables have been read.
    resolved: list[dict[str, str]] = []
    unresolved: list[dict[str, str]] = []
    for record in all_fk_records:
        parent_keys = keys_by_table.get(record["parent_table"])
        if parent_keys is not None and record["parent"] in parent_keys:
            resolved.append(
                {
                    "child": record["child"],
                    "parent": record["parent"],
                    "column": record["column"],
                    "name": record["name"],
                }
            )
        else:
            unresolved.append(record)

    manifest = {
        "format": 1,
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "source": {
            "database": os.environ.get("DB_NAME", ""),
            "tables": len(selected_tables),
        },
        "tables": manifest_tables,
        "totals": {
            "rows": sum(table["rows"] for table in manifest_tables),
            "relationships": len(resolved),
            "unresolved_foreign_keys": len(unresolved),
        },
        "unresolved": unresolved,
    }
    if output_dir is not None:
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return manifest, resolved, keys_by_table


# ---------------------------------------------------------------------------
# Neo4j import and verification
# ---------------------------------------------------------------------------


def _neo4j_driver(uri: str, username: str, password: str) -> Any:
    try:
        from neo4j import GraphDatabase
    except ImportError as exc:  # pragma: no cover - depends on operator env
        raise SystemExit(
            "The neo4j Python driver is required for --apply/--verify. "
            "Install it with: pip install 'neo4j>=5.20,<6'"
        ) from exc
    return GraphDatabase.driver(uri, auth=(username, password))


def _batched(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def neo4j_import(
    *,
    uri: str,
    username: str,
    password: str,
    database: str,
    conn: Any,
    tables: dict[str, Table],
    selected: Sequence[str],
    allow_replace: bool,
    batch_size: int = 500,
) -> dict[str, Any]:
    """Import all selected rows and FKs into Neo4j.

    The FK pass runs after every node batch so self-references and arbitrary
    table import order are safe. The operation is idempotent when MERGEing
    into an otherwise clean database.
    """
    driver = _neo4j_driver(uri, username, password)
    manifest, fk_records, _ = build_export(conn, tables, selected, batch_size=batch_size)
    imported_nodes = 0
    imported_relationships = 0

    with driver.session(database=database) as session:
        session.run(
            "CREATE CONSTRAINT row_key IF NOT EXISTS "
            "FOR (n:Row) REQUIRE n._key IS UNIQUE"
        ).consume()
        session.run(
            "CREATE INDEX row_table IF NOT EXISTS FOR (n:Row) ON (n._table)"
        ).consume()

        if allow_replace:
            session.run("MATCH ()-[r:FK]->() DELETE r").consume()
            session.run("MATCH (n:Row) DETACH DELETE n").consume()

        for table_name in selected:
            table = tables[table_name]
            label = quote_ident(table.label)
            query = (
                f"UNWIND $rows AS row "
                f"MERGE (n:Row:{label} {{_key: row._key}}) "
                f"SET n += row.properties"
            )
            batch: list[dict[str, Any]] = []
            for document in iter_table_documents(conn, table, batch_size=batch_size):
                batch.append(
                    {"_key": document["key"], "properties": document["properties"]}
                )
                if len(batch) >= batch_size:
                    session.run(query, rows=batch).consume()
                    imported_nodes += len(batch)
                    batch = []
            if batch:
                session.run(query, rows=batch).consume()
                imported_nodes += len(batch)
            print(f"  nodes {table_name}: {manifest['tables'][selected.index(table_name)]['rows']}")

        relationship_query = (
            "UNWIND $rels AS rel "
            "MATCH (child:Row {_key: rel.child}) "
            "MATCH (parent:Row {_key: rel.parent}) "
            "MERGE (child)-[r:FK {column: rel.column}]->(parent) "
            "SET r.name = rel.name"
        )
        for batch in _batched(fk_records, batch_size):
            session.run(relationship_query, rels=list(batch)).consume()
            imported_relationships += len(batch)

    driver.close()
    return {
        "nodes": imported_nodes,
        "relationships": imported_relationships,
        "manifest": manifest,
    }


def neo4j_verify(
    *,
    uri: str,
    username: str,
    password: str,
    database: str,
    conn: Any,
    tables: dict[str, Table],
    selected: Sequence[str],
) -> bool:
    """Verify node properties, keys, and FK edges against PostgreSQL."""
    driver = _neo4j_driver(uri, username, password)
    expected_manifest, expected_rels, _ = build_export(conn, tables, selected)
    expected_rel_set = {
        (rel["child"], rel["parent"], rel["column"], rel["name"])
        for rel in expected_rels
    }
    expected_rows: dict[str, dict[str, str]] = {}
    for table in selected:
        expected_rows[table] = {}
        for document in iter_table_documents(conn, tables[table]):
            expected_rows[table][document["key"]] = document["content_hash"]

    actual_rows: dict[str, dict[str, str]] = {}
    actual_rels: set[tuple[str, str, str, str]] = set()
    with driver.session(database=database) as session:
        for record in session.run(
            "MATCH (n:Row) RETURN n._table AS table, n._key AS key, "
            "n._hash AS hash, properties(n) AS props"
        ):
            if record["table"] not in expected_rows:
                continue
            props = dict(record["props"] or {})
            actual_hash = record["hash"]
            calculated_hash = document_hash(props)
            if actual_hash != calculated_hash:
                actual_hash = f"hash-metadata-mismatch:{actual_hash}:{calculated_hash}"
            actual_rows.setdefault(record["table"], {})[record["key"]] = actual_hash
        for record in session.run(
            "MATCH (child)-[r:FK]->(parent) "
            "RETURN child._key AS child, parent._key AS parent, "
            "r.column AS column, r.name AS name"
        ):
            actual_rels.add(
                (record["child"], record["parent"], record["column"], record["name"])
            )

    ok = True
    for table in selected:
        expected = expected_rows[table]
        actual = actual_rows.get(table, {})
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        mismatch = sorted(key for key in set(expected) & set(actual) if expected[key] != actual[key])
        if missing or extra or mismatch:
            ok = False
            print(
                f"MISMATCH {table}: missing={len(missing)} extra={len(extra)} "
                f"changed={len(mismatch)}"
            )
            for key in (missing[:3] + extra[:3] + mismatch[:3]):
                print(f"  {key}")
        else:
            print(f"OK {table}: {len(expected)} rows")
    missing_rels = expected_rel_set - actual_rels
    extra_rels = actual_rels - expected_rel_set
    if missing_rels or extra_rels:
        ok = False
        print(f"MISMATCH FK edges: missing={len(missing_rels)} extra={len(extra_rels)}")
        for rel in list(missing_rels)[:5]:
            print(f"  missing {rel}")
        for rel in list(extra_rels)[:5]:
            print(f"  extra {rel}")
    else:
        print(f"OK FK edges: {len(expected_rel_set)}")
    driver.close()
    print(
        f"RESULT {'PASS' if ok else 'FAIL'} "
        f"tables={len(selected)} rows={sum(len(v) for v in expected_rows.values())} "
        f"fk_edges={len(expected_rel_set)}"
    )
    return ok


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def connect_postgres() -> Any:
    return psycopg2.connect(
        dbname=os.environ.get("DB_NAME", "easy_db"),
        user=os.environ.get("DB_USER", "postgres"),
        password=os.environ.get("DB_PASSWORD") or None,
        host=os.environ.get("DB_HOST", "localhost"),
        port=os.environ.get("DB_PORT", "5432"),
        connect_timeout=10,
    )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="Export and validate without connecting to Neo4j")
    mode.add_argument("--apply", action="store_true", help="Import rows and foreign-key edges into Neo4j")
    mode.add_argument("--verify", action="store_true", help="Compare PostgreSQL and Neo4j")
    parser.add_argument("--output", type=Path, help="Dry-run output directory for JSONL + manifest")
    parser.add_argument("--allow-replace", action="store_true", help="Delete existing Row/FK data before --apply")
    parser.add_argument("--database", default=os.environ.get("NEO4J_DATABASE", "neo4j"))
    parser.add_argument("--tables", help="Comma-separated table subset (default: all public tables)")
    parser.add_argument("--batch-size", type=int, default=500)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.batch_size < 1:
        print("--batch-size must be positive", file=sys.stderr)
        return 2
    if args.dry_run and args.allow_replace:
        print("--allow-replace only applies to --apply", file=sys.stderr)
        return 2

    conn = connect_postgres()
    try:
        tables = load_schema(conn)
        if args.tables:
            selected = [name.strip() for name in args.tables.split(",") if name.strip()]
            missing = [name for name in selected if name not in tables]
            if missing:
                print(f"Unknown tables: {', '.join(missing)}", file=sys.stderr)
                return 2
        else:
            selected = sorted(tables)

        if args.dry_run:
            manifest, rels, _ = build_export(
                conn, tables, selected, batch_size=args.batch_size, output_dir=args.output
            )
            print(
                f"DRY RUN rows={manifest['totals']['rows']} tables={len(selected)} "
                f"fk_edges={len(rels)} unresolved_fks={manifest['totals']['unresolved_foreign_keys']}"
            )
            for unresolved in manifest["unresolved"][:20]:
                print(
                    "  unresolved {child} -> {parent} ({column})".format(**unresolved),
                    file=sys.stderr,
                )
            if args.output:
                print(f"Wrote {args.output}")
            return 0 if manifest["totals"]["unresolved_foreign_keys"] == 0 else 1

        uri = os.environ.get("NEO4J_URI", "")
        username = os.environ.get("NEO4J_USERNAME", "neo4j")
        password = os.environ.get("NEO4J_PASSWORD", "")
        if not uri or not password:
            print("Set NEO4J_URI and NEO4J_PASSWORD", file=sys.stderr)
            return 2

        if args.apply:
            result = neo4j_import(
                uri=uri,
                username=username,
                password=password,
                database=args.database,
                conn=conn,
                tables=tables,
                selected=selected,
                allow_replace=args.allow_replace,
                batch_size=args.batch_size,
            )
            print(
                f"IMPORTED nodes={result['nodes']} "
                f"relationships={result['relationships']} "
                f"unresolved_fks={result['manifest']['totals']['unresolved_foreign_keys']}"
            )
            return 0 if result["manifest"]["totals"]["unresolved_foreign_keys"] == 0 else 1

        ok = neo4j_verify(
            uri=uri,
            username=username,
            password=password,
            database=args.database,
            conn=conn,
            tables=tables,
            selected=selected,
        )
        return 0 if ok else 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
