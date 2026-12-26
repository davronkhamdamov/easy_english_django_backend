import datetime as dt
import decimal
import importlib.util
import sys
import unittest
import uuid
from pathlib import Path


def _load_migration_module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "neo4j_migrate.py"
    spec = importlib.util.spec_from_file_location("neo4j_migrate_tested", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


migrate = _load_migration_module()


class EncodeValueTests(unittest.TestCase):
    def test_scalars_pass_through(self):
        self.assertEqual(migrate.encode_value("hello"), "hello")
        self.assertIs(migrate.encode_value(True), True)
        self.assertEqual(migrate.encode_value(42), 42)
        self.assertEqual(migrate.encode_value(1.5), 1.5)
        self.assertIsNone(migrate.encode_value(None))

    def test_dates_uuids_decimals_and_binary_use_stable_encodings(self):
        self.assertEqual(migrate.encode_value(dt.date(2026, 12, 25)), "2026-12-25")
        self.assertEqual(
            migrate.encode_value(dt.datetime(2026, 12, 25, 11, 18, tzinfo=dt.timezone.utc)),
            "2026-12-25T11:18:00.000000Z",
        )
        offset_time = dt.datetime(
            2026, 12, 25, 16, 18, 0, 123456, tzinfo=dt.timezone(dt.timedelta(hours=5))
        )
        self.assertEqual(
            migrate.encode_value(offset_time),
            "2026-12-25T11:18:00.123456Z",
        )
        value = uuid.UUID("0288ac53-bef6-4b12-bc50-dcb4a0e1ccba")
        self.assertEqual(migrate.encode_value(value), str(value))
        self.assertEqual(migrate.encode_value(decimal.Decimal("1.25")), 1.25)
        self.assertEqual(migrate.encode_value(b"abc"), "YWJj")

    def test_json_is_canonical_text(self):
        value = {"b": [1, 2], "a": {"nested": True}}
        self.assertEqual(
            migrate.encode_value(value),
            '{"a":{"nested":true},"b":[1,2]}',
        )


class RowDocumentTests(unittest.TestCase):
    def setUp(self):
        self.table = migrate.Table(
            name="django_app_example",
            columns=["id", "name", "payload", "owner_id", "note"],
            column_types={},
            primary_key=["id"],
        )
        self.row = {
            "id": uuid.UUID("0288ac53-bef6-4b12-bc50-dcb4a0e1ccba"),
            "name": "Example",
            "payload": {"items": [1, 2]},
            "owner_id": None,
            "note": None,
        }

    def test_row_becomes_keyed_node_with_encoded_json_and_omitted_nulls(self):
        document = migrate.row_document(self.table, self.row)

        self.assertEqual(
            document["key"],
            'django_app_example:["0288ac53-bef6-4b12-bc50-dcb4a0e1ccba"]',
        )
        props = document["properties"]
        self.assertEqual(props["_table"], "django_app_example")
        self.assertEqual(props["payload"], '{"items":[1,2]}')
        self.assertNotIn("note", props)
        self.assertNotIn("owner_id", props)
        self.assertEqual(
            props["_pk"],
            '{"id":"0288ac53-bef6-4b12-bc50-dcb4a0e1ccba"}',
        )
        self.assertEqual(props["_hash"], document["content_hash"])
        self.assertEqual(migrate.document_hash(props), document["content_hash"])

    def test_hash_ignores_property_order_but_not_values(self):
        first = {"id": "1", "name": "A", "count": 2}
        second = {"count": 2, "name": "A", "id": "1"}
        changed = {"id": "1", "name": "B", "count": 2}

        self.assertEqual(migrate.document_hash(first), migrate.document_hash(second))
        self.assertNotEqual(migrate.document_hash(first), migrate.document_hash(changed))

    def test_metadata_does_not_change_content_hash(self):
        props = {"id": "1", "name": "A"}
        content_hash = migrate.document_hash(props)
        props.update({"_key": "x", "_table": "t", "_hash": "ignored"})
        self.assertEqual(migrate.document_hash(props), content_hash)


class KeyAndLabelTests(unittest.TestCase):
    def test_composite_primary_key_preserves_value_order(self):
        self.assertEqual(
            migrate.row_key("device_token_registrations", ["user-1", "token-2"]),
            'device_token_registrations:["user-1","token-2"]',
        )
        self.assertNotEqual(
            migrate.row_key("device_token_registrations", ["user-1", "token-2"]),
            migrate.row_key("device_token_registrations", ["token-2", "user-1"]),
        )

    def test_table_labels_are_valid_and_stable(self):
        self.assertEqual(migrate.label_for_table("django_app_user"), "T_django_app_user")
        self.assertEqual(migrate.label_for_table("3-weird.table"), "T_3_weird_table")
        self.assertEqual(migrate.quote_ident("odd`name"), "`odd``name`")
        self.assertEqual(migrate.quote_sql_ident('odd"name'), '"odd""name"')


class ForeignKeyTests(unittest.TestCase):
    def test_child_fk_value_becomes_parent_key_and_nulls_are_skipped(self):
        fk = migrate.ForeignKey(
            name="example_owner_fk",
            child_table="child",
            child_columns=("owner_id",),
            parent_table="parent",
            parent_columns=("id",),
        )
        table = migrate.Table(
            name="child",
            columns=["id", "owner_id"],
            column_types={},
            primary_key=["id"],
            foreign_keys=[fk],
        )
        documents = [
            {
                "key": 'child:["c1"]',
                "properties": {"id": "c1", "owner_id": "p1"},
            },
            {
                "key": 'child:["c2"]',
                "properties": {"id": "c2"},
            },
        ]

        records = list(migrate.iter_foreign_key_records(table, documents))

        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["child"], 'child:["c1"]')
        self.assertEqual(records[0]["parent"], 'parent:["p1"]')
        self.assertEqual(records[0]["column"], "owner_id")
        self.assertEqual(records[0]["name"], "example_owner_fk")


if __name__ == "__main__":
    unittest.main()
