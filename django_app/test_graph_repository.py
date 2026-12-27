import datetime as dt
import os
import uuid
from contextlib import nullcontext
from unittest import skipUnless
from unittest.mock import patch

from django.db import IntegrityError
from django.test import SimpleTestCase

from django_app.models import FeedbackSubmission, GrammarLessonCategoryModel, StudentProfile, User
from django_app.shared.graph import GraphClient, GraphTransaction, row_key
from django_app.shared.graph_repository import GraphQueryError, GraphRepository


class FakeGraphClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    def query(self, cypher, params=None):
        self.calls.append((cypher, dict(params or {})))
        return self.responses.pop(0) if self.responses else []

    def atomic(self):
        return nullcontext(self)


class GraphRepositoryCompileTests(SimpleTestCase):
    def test_filter_compiles_lookups_ordering_and_pagination(self):
        client = FakeGraphClient([
            [{"row": {
                "id": "category-1", "name": "Grammar", "description": "",
                "icon_name": "book", "order_index": 3,
            }}],
        ])
        repo = GraphRepository(GrammarLessonCategoryModel, client=client)

        rows = repo.filter(
            name__icontains="gram",
            order_index__gte=2,
            order_by=["-order_index", "name"],
            limit=5,
            offset=1,
        )

        self.assertEqual(len(rows), 1)
        category = rows[0]
        self.assertEqual(category.id, "category-1")
        self.assertEqual(category.name, "Grammar")
        self.assertEqual(category.order_index, 3)
        cypher, params = client.calls[0]
        self.assertIn("MATCH (n:Row:`T_django_app_grammarlessoncategorymodel`)", cypher)
        self.assertIn("toLower(toString(n.`name`)) CONTAINS $p0", cypher)
        self.assertIn("n.`order_index` >= $p1", cypher)
        self.assertIn("ORDER BY n.`order_index` DESC, n.`name` ASC", cypher)
        self.assertIn("LIMIT $limit", cypher)
        self.assertIn("SKIP $offset", cypher)
        self.assertEqual(params["p0"], "gram")
        self.assertEqual(params["p1"], 2)
        self.assertEqual(params["limit"], 5)
        self.assertEqual(params["offset"], 1)

    def test_forward_relation_paths_join_through_foreign_key_edges(self):
        client = FakeGraphClient()
        repo = GraphRepository(FeedbackSubmission, client=client)

        repo.filter(
            user__email__icontains="ada",
            user__is_active=True,
            category__in=["bug", "content"],
        )

        cypher, params = client.calls[0]
        self.assertEqual(cypher.count("MATCH (j0)-[:FK"), 0)
        self.assertEqual(cypher.count("MATCH (n)-[:FK {column: $p3}]->(j0:Row:`T_django_app_user`)"), 1)
        self.assertIn("toLower(toString(j0.`email`)) CONTAINS $p0", cypher)
        self.assertIn("j0.`is_active` = $p1", cypher)
        self.assertIn("n.`category` IN $p2", cypher)
        self.assertEqual(params["p0"], "ada")
        self.assertIs(params["p1"], True)
        self.assertEqual(params["p2"], ["bug", "content"])
        self.assertEqual(params["p3"], "user_id")

    def test_isnull_on_forward_relation_uses_foreign_key_column(self):
        client = FakeGraphClient()
        repo = GraphRepository(FeedbackSubmission, client=client)

        repo.filter(user__isnull=True)

        cypher, params = client.calls[0]
        self.assertIn("n.`user_id` IS NULL", cypher)
        self.assertEqual(params, {})

    def test_reverse_relation_and_unknown_lookup_fail_loudly(self):
        repo = GraphRepository(User, client=FakeGraphClient())
        with self.assertRaises(GraphQueryError):
            repo.filter(profile__isnull=True)

        category_repo = GraphRepository(GrammarLessonCategoryModel, client=FakeGraphClient())
        with self.assertRaises(GraphQueryError):
            category_repo.filter(name__unknown="x")

    def test_get_raises_does_not_exist_when_empty(self):
        repo = GraphRepository(GrammarLessonCategoryModel, client=FakeGraphClient())
        with self.assertRaises(GrammarLessonCategoryModel.DoesNotExist):
            repo.get(id="missing")

    def test_filter_hydrates_dates_json_uuids_and_nulls(self):
        user_id = uuid.uuid4()
        client = FakeGraphClient()
        repo = GraphRepository(StudentProfile, client=client)
        instance = repo._hydrate({
            "id": 12,
            "user_id": str(user_id),
            "target_overall_band": 7.5,
            "current_level": "Advanced",
            "exam_date": "2027-03-01",
            "weekly_active_days": "[1,2,3]",
        })
        self.assertEqual(instance.id, 12)
        self.assertEqual(instance.user_id, user_id)
        self.assertEqual(instance.exam_date, dt.date(2027, 3, 1))
        self.assertEqual(instance.weekly_active_days, [1, 2, 3])
        self.assertIsNone(instance.last_active_date)
        self.assertEqual(instance.daily_goal_minutes, 30)
        self.assertFalse(instance._state.adding)

    def test_select_related_hydrates_forward_relation_without_sql(self):
        user_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        client = FakeGraphClient([
            [{"row": {
                "id": str(submission_id), "user_id": str(user_id),
                "gateway_user_id": "gateway-1", "request_id": str(uuid.uuid4()),
                "category": "report", "title": "Title", "message": "Message", "status": "new",
            }}],
            [{"row": {
                "id": str(user_id), "email": "related@example.com", "username": "related",
                "password": "hash", "first_name": "", "last_name": "",
            }}],
        ])
        repo = GraphRepository(FeedbackSubmission, client=client)

        rows = repo.filter(user_id=user_id, select_related=("user",))

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].user.email, "related@example.com")
        self.assertEqual(rows[0].user.id, user_id)
        self.assertEqual(len(client.calls), 2)
        self.assertIn("T_django_app_user", client.calls[1][0])


class GraphRepositoryWriteTests(SimpleTestCase):
    def test_create_applies_auto_timestamps_and_creates_foreign_key_edge(self):
        client = FakeGraphClient([[], [{"linked": 1}]])
        repo = GraphRepository(FeedbackSubmission, client=client)
        user_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        request_id = uuid.uuid4()

        submission = repo.create(
            id=submission_id,
            user_id=user_id,
            gateway_user_id="gateway-1",
            request_id=request_id,
            category="content",
            title="Title",
            message="Message",
            status="open",
        )

        self.assertEqual(submission.id, submission_id)
        self.assertIsNotNone(submission.created_at)
        self.assertIsNotNone(submission.updated_at)
        self.assertEqual(len(client.calls), 2)
        create_cypher, create_params = client.calls[0]
        self.assertIn("CREATE (n:Row:`T_django_app_feedbacksubmission`)", create_cypher)
        props = create_params["props"]
        self.assertEqual(props["_key"], f'django_app_feedbacksubmission:["{submission_id}"]')
        self.assertEqual(props["user_id"], str(user_id))
        self.assertTrue(props["created_at"].endswith("Z"))
        self.assertTrue(props["updated_at"].endswith("Z"))
        edge_cypher, edge_params = client.calls[1]
        self.assertIn("UNWIND $edges AS edge", edge_cypher)
        self.assertEqual(edge_params["edges"], [{
            "parent": f'django_app_user:["{user_id}"]',
            "column": "user_id",
            "name": "django_app_feedbacksubmission_user_id_fk",
        }])

    def test_update_replaces_node_and_refreshes_foreign_key_edges(self):
        client = FakeGraphClient([
            [{"matched": 1}],
            [],  # remove existing FK edges
            [{"linked": 1}],
        ])
        repo = GraphRepository(FeedbackSubmission, client=client)
        user_id = uuid.uuid4()
        submission = FeedbackSubmission(
            id=uuid.uuid4(), user_id=user_id, gateway_user_id="gateway-1",
            request_id=uuid.uuid4(), category="content", title="Old", message="Message",
            status="open",
        )
        submission.created_at = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)
        submission.updated_at = dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc)

        returned = repo.update(submission, title="New")

        self.assertIs(returned, submission)
        self.assertEqual(submission.title, "New")
        self.assertGreater(submission.updated_at, dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc))
        update_cypher, update_params = client.calls[0]
        self.assertIn("SET n = $props RETURN count(n) AS matched", update_cypher)
        self.assertEqual(update_params["props"]["title"], "New")
        self.assertEqual(client.calls[1][0], "MATCH (n:Row {_key: $key})-[r:FK]->() DELETE r")
        self.assertEqual(client.calls[2][0].count("MERGE (n)-[r:FK"), 1)

    def test_update_missing_row_raises_does_not_exist(self):
        client = FakeGraphClient([[{"matched": 0}]])
        repo = GraphRepository(GrammarLessonCategoryModel, client=client)
        category = GrammarLessonCategoryModel(id="missing", name="Missing")
        with self.assertRaises(GrammarLessonCategoryModel.DoesNotExist):
            repo.update(category, name="Changed")

    def test_delete_reports_deleted_count_without_sql(self):
        client = FakeGraphClient([[{"deleted": 1}]])
        repo = GraphRepository(GrammarLessonCategoryModel, client=client)
        self.assertEqual(repo.delete("category-1"), 1)
        cypher, params = client.calls[0]
        self.assertIn("FOREACH (x IN nodes | DETACH DELETE x)", cypher)
        self.assertEqual(params["key"], 'django_app_grammarlessoncategorymodel:["category-1"]')

    def test_auto_primary_key_uses_sequence_node(self):
        client = FakeGraphClient([
            [{"max_id": 41}],
            [{"value": 42}],
            [],
            [{"linked": 1}],
        ])
        repo = GraphRepository(StudentProfile, client=client)
        user_id = uuid.uuid4()

        profile = repo.create(user_id=user_id)

        self.assertEqual(profile.id, 42)
        sequence_cypher, sequence_params = client.calls[1]
        self.assertIn("MERGE (s:Sequence {table: $table})", sequence_cypher)
        self.assertEqual(sequence_params, {"table": "django_app_studentprofile", "max_id": 41})
        create_params = client.calls[2][1]
        self.assertEqual(create_params["props"]["id"], 42)
        self.assertEqual(create_params["props"]["weekly_active_days"], "[]")


@skipUnless(os.getenv("TEST_NEO4J") == "1", "set TEST_NEO4J=1 and NEO4J_* to run against Aura")
class GraphRepositoryAuraIntegrationTests(SimpleTestCase):
    def test_failed_writes_roll_back_rows_and_relationships(self):
        client = GraphClient()
        if not client.enabled:
            self.skipTest("NEO4J_URI is not configured")
        self.addCleanup(client.close)

        user_id = uuid.uuid4()
        missing_user_id = uuid.uuid4()
        submission_id = uuid.uuid4()
        user_key = row_key("django_app_user", [str(user_id)])
        submission_key = row_key("django_app_feedbacksubmission", [str(submission_id)])
        self.addCleanup(
            client.query,
            "MATCH (n:Row) WHERE n._key IN $keys DETACH DELETE n",
            {"keys": [user_key, submission_key]},
        )
        repo = GraphRepository(FeedbackSubmission, client=client)
        fields = {
            "id": submission_id, "title": "Original", "message": "Feedback",
            "gateway_user_id": str(user_id), "request_id": uuid.uuid4(), "category": "content",
        }

        with self.assertRaises(IntegrityError):
            repo.create(user_id=missing_user_id, **fields)
        self.assertFalse(repo.exists(pk=submission_id))

        GraphRepository(User, client=client).create(
            id=user_id, email=f"{user_id}@example.invalid", username=f"neo4j-it-{user_id}",
        )
        submission = repo.create(user_id=user_id, **fields)
        with self.assertRaises(IntegrityError):
            repo.update(submission, user_id=missing_user_id, title="Changed")

        stored = repo.get(pk=submission_id, user__id=user_id)
        self.assertEqual(stored.title, "Original")
        self.assertEqual(stored.user_id, user_id)

        query = GraphTransaction.query

        def fail_user_delete(transaction, cypher, params=None):
            if "DETACH DELETE" in cypher and params["key"] == user_key:
                raise RuntimeError("injected delete failure")
            return query(transaction, cypher, params)

        with patch.object(GraphTransaction, "query", new=fail_user_delete):
            with self.assertRaisesRegex(RuntimeError, "injected delete failure"):
                GraphRepository(User, client=client).delete(user_id)
        self.assertTrue(repo.exists(pk=submission_id, user__id=user_id))

    def test_repository_round_trip_against_aura(self):
        client = GraphClient()
        if not client.enabled:
            self.skipTest("NEO4J_URI is not configured")

        suffix = uuid.uuid4().hex[:10]
        category_id = "neo4j-it-category-" + suffix
        email = f"neo4j-it-{suffix}@example.invalid"
        keys = []
        category_repo = GraphRepository(GrammarLessonCategoryModel, client=client)
        user_repo = GraphRepository(User, client=client)
        profile_repo = GraphRepository(StudentProfile, client=client)

        try:
            category = category_repo.create(
                id=category_id,
                name="Aura Repository Test",
                description="",
                icon_name="test",
                order_index=9999,
            )
            keys.append(row_key("django_app_grammarlessoncategorymodel", [category_id]))
            self.assertEqual(category_repo.get(id=category_id).name, "Aura Repository Test")

            listed = category_repo.filter(
                name__icontains="aura repository", order_by="-order_index", limit=10
            )
            self.assertIn(category_id, [item.id for item in listed])
            updated = category_repo.update(category, name="Aura Repository Updated")
            self.assertEqual(updated.name, "Aura Repository Updated")
            self.assertEqual(category_repo.get_by_pk(category_id).name, "Aura Repository Updated")

            user = user_repo.create(
                email=email,
                username="neo4j_it_" + suffix,
                password="test-only",
                first_name="Aura",
                last_name="Test",
            )
            keys.append(row_key("django_app_user", [str(user.id)]))
            self.assertEqual(user_repo.get(email=email).id, user.id)

            profile = profile_repo.create(user=user, target_overall_band=6.5)
            keys.append(row_key("django_app_studentprofile", [profile.id]))
            self.assertIsInstance(profile.id, int)
            stored = profile_repo.get_by_pk(profile.id)
            self.assertEqual(stored.user_id, user.id)
            self.assertEqual(stored.target_overall_band, 6.5)
            self.assertEqual(stored.weekly_active_days, [])

            related = profile_repo.filter(user__email=email)
            self.assertEqual([item.id for item in related], [profile.id])
            edge_count = client.query(
                "MATCH (p:Row {_key: $profile_key})-[:FK {column: 'user_id'}]->"
                "(u:Row {_key: $user_key}) RETURN count(*) AS count",
                {
                    "profile_key": row_key("django_app_studentprofile", [profile.id]),
                    "user_key": row_key("django_app_user", [str(user.id)]),
                },
            )
            self.assertEqual(edge_count[0]["count"], 1)

            profile_repo.update(profile, target_overall_band=7.5)
            refreshed = profile_repo.get_by_pk(profile.id)
            self.assertEqual(refreshed.target_overall_band, 7.5)
            self.assertEqual(
                profile_repo.filter(user__email=email)[0].target_overall_band, 7.5
            )

            self.assertEqual(user_repo.delete(user), 2)
            with self.assertRaises(StudentProfile.DoesNotExist):
                profile_repo.get_by_pk(profile.id)
            with self.assertRaises(User.DoesNotExist):
                user_repo.get_by_pk(user.id)
            self.assertEqual(category_repo.delete(category), 1)
            with self.assertRaises(GrammarLessonCategoryModel.DoesNotExist):
                category_repo.get_by_pk(category_id)
        finally:
            if keys:
                client.query(
                    "MATCH (n:Row) WHERE n._key IN $keys DETACH DELETE n",
                    {"keys": keys},
                )
            client.query(
                "MATCH (s:Sequence {table: 'django_app_studentprofile'}) DELETE s"
            )
            client.close()
