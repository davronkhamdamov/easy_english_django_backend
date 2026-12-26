import datetime as dt
import uuid
from unittest import mock

from django.test import SimpleTestCase

from django_app.shared import graph


class GraphEncodingTests(SimpleTestCase):
    def test_time_is_normalized_to_fixed_width_utc(self):
        offset_time = dt.datetime(
            2026, 12, 25, 16, 18, 0, 123456, tzinfo=dt.timezone(dt.timedelta(hours=5))
        )
        self.assertEqual(graph.graph_time(offset_time), "2026-12-25T11:18:00.123456Z")
        self.assertEqual(
            graph.graph_time(dt.datetime(2026, 12, 25, 11, 18, tzinfo=dt.timezone.utc)),
            "2026-12-25T11:18:00.000000Z",
        )
        self.assertEqual(graph.graph_time(dt.date(2026, 12, 25)), "2026-12-25")
        self.assertIsNone(graph.graph_time(None))

    def test_parse_time_accepts_canonical_and_rfc3339(self):
        self.assertEqual(
            graph.parse_graph_time("2026-12-25T11:18:00.123456Z"),
            dt.datetime(2026, 12, 25, 11, 18, 0, 123456, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(
            graph.parse_graph_time("2026-12-25T11:18:00Z"),
            dt.datetime(2026, 12, 25, 11, 18, tzinfo=dt.timezone.utc),
        )
        self.assertIsNone(graph.parse_graph_time(None))
        self.assertIsNone(graph.parse_graph_time("not-a-time"))

    def test_encode_value_matches_migration_contract(self):
        token = uuid.UUID("0288ac53-bef6-4b12-bc50-dcb4a0e1ccba")
        self.assertEqual(graph.encode_value(token), str(token))
        self.assertEqual(graph.encode_value(b"abc"), "YWJj")
        self.assertEqual(graph.encode_value({"b": 1, "a": [2, 3]}), '{"a":[2,3],"b":1}')
        self.assertEqual(graph.encode_value(dt.date(2026, 12, 25)), "2026-12-25")

    def test_row_properties_use_shared_key_and_omit_nulls_and_hash(self):
        token = uuid.UUID("0288ac53-bef6-4b12-bc50-dcb4a0e1ccba")
        props = graph.row_properties(
            "django_app_wordbankitem",
            ["id"],
            {
                "id": token,
                "word": "example",
                "meanings": [{"definition": "a sample"}],
                "owner_id": None,
            },
        )
        self.assertEqual(
            props["_key"],
            'django_app_wordbankitem:["0288ac53-bef6-4b12-bc50-dcb4a0e1ccba"]',
        )
        self.assertEqual(props["_table"], "django_app_wordbankitem")
        self.assertEqual(props["_pk"], '{"id":"0288ac53-bef6-4b12-bc50-dcb4a0e1ccba"}')
        self.assertEqual(props["meanings"], '[{"definition":"a sample"}]')
        self.assertNotIn("owner_id", props)
        self.assertNotIn("_hash", props)

    def test_row_properties_support_composite_keys_and_require_primary_key(self):
        props = graph.row_properties(
            "device_token_registrations",
            ["user_id", "device_token"],
            {"user_id": "u1", "device_token": "token-1", "platform": "ios"},
        )
        self.assertEqual(props["_key"], 'device_token_registrations:["u1","token-1"]')
        with self.assertRaises(ValueError):
            graph.row_properties("users", ["id"], {"email": "missing@example.com"})
        with self.assertRaises(ValueError):
            graph.row_properties("users", [], {"id": "u1"})


class GraphClientConfigurationTests(SimpleTestCase):
    def test_disabled_without_uri_and_does_not_open_driver(self):
        client = graph.GraphClient(settings=graph.Neo4jSettings())
        self.assertFalse(client.enabled)
        with self.assertRaises(ValueError):
            client.query("RETURN 1 AS one")

    def test_environment_settings(self):
        env = {
            "NEO4J_URI": "neo4j+s://example.databases.neo4j.io",
            "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": "secret",
            "NEO4J_DATABASE": "neo4j",
        }
        with mock.patch.dict("os.environ", env, clear=False):
            settings = graph.Neo4jSettings.from_env()
        self.assertTrue(settings.enabled)
        settings.validate()
        self.assertEqual(settings.uri, env["NEO4J_URI"])

    def test_missing_password_is_rejected(self):
        settings = graph.Neo4jSettings(uri="neo4j+s://example.databases.neo4j.io", password="")
        with self.assertRaises(ValueError):
            settings.validate()
