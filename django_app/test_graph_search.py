import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.vocabulary.models import WordBankItem
from django_app.shared.graph import get_graph_client, graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-search-test-secret')
class GraphSearchTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.term = 'neo4jquery' + self.suffix
        self.user_id = uuid.uuid4()
        self.email = f'graph-search-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-search-test-secret',
        }
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        client.query(
            "MATCH (w:Row:T_django_app_wordbankitem) WHERE w.word STARTS WITH $term DETACH DELETE w",
            {'term': self.term},
        )
        client.query(
            "MATCH (g:Row:T_django_app_grammartopicmodel) WHERE g.title STARTS WITH $term DETACH DELETE g",
            {'term': self.term},
        )
        client.query(
            "MATCH (p:Row:T_django_app_studentprofile) WHERE p.user_id = $user_id DETACH DELETE p",
            {'user_id': str(self.user_id)},
        )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u.email STARTS WITH 'graph-search-' DETACH DELETE u"
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN ['django_app_studentprofile'] DELETE s"
        )

    def test_search_and_suggest_read_graph_content_models(self):
        word = GraphRepository(WordBankItem).create(
            word=self.term,
            cefr_level='C1',
            meanings=[{'definition': 'A uniquely named graph search term.'}],
            examples=['Use the graph search term in a sentence.'],
        )
        topic = GraphRepository(GrammarTopicModel).create(
            id='neo4j-grammar-' + self.suffix,
            title=self.term + ' grammar',
            description='A uniquely named graph search topic.',
            cefr_level='B2',
        )

        response = self.client.get('/api/v1/search/', {'q': self.term}, **self.headers)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['query'], self.term)
        self.assertGreaterEqual(response.data['total_count'], 2)
        by_type = {(item['content_type'], item['id']) for item in response.data['results']}
        self.assertIn(('vocabulary', str(word.id)), by_type)
        self.assertIn(('grammar', topic.id), by_type)
        self.assertTrue(all(item['relevance_score'] > 0 for item in response.data['results']))
        self.assertEqual(WordBankItem.objects.count(), 0)
        self.assertFalse(GrammarTopicModel.objects.filter(pk=topic.id).exists())

        suggestions = self.client.get(
            '/api/v1/search/suggest/', {'q': self.term, 'limit': 5}, **self.headers
        )
        self.assertEqual(suggestions.status_code, 200, suggestions.data)
        self.assertIn(self.term, suggestions.data['suggestions'])
        self.assertIn(self.term + ' grammar', suggestions.data['suggestions'])
        self.assertLessEqual(len(suggestions.data['suggestions']), 5)
