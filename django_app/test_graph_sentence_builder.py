import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.sentence_builder.models import (
    SentenceBuilderPromptModel,
    SentenceBuilderSubmissionModel,
)
from django_app.features.vocabulary.models import WordBankItem
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


class _FakeAI:
    def evaluate_free_sentence(self, sentence):
        return {'sentence': sentence, 'band': 8.0}


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-sentence-test-secret')
class GraphSentenceBuilderTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.word_text = 'neo4jsentence' + self.suffix
        self.prompt_id = 'neo4j-sb-prompt-' + self.suffix
        self.user_id = uuid.uuid4()
        self.email = f'graph-sentence-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-sentence-test-secret',
        }
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        client.query(
            "MATCH (s:Row:T_django_app_sentencebuildersubmissionmodel) WHERE s.user_id = $user_id "
            "DETACH DELETE s",
            {'user_id': str(self.user_id)},
        )
        client.query(
            "MATCH (p:Row:T_django_app_sentencebuilderpromptmodel) WHERE p.id STARTS WITH 'neo4j-sb-prompt-' "
            "DETACH DELETE p"
        )
        client.query(
            "MATCH (w:Row:T_django_app_wordbankitem) WHERE w.word STARTS WITH 'neo4jsentence' DETACH DELETE w"
        )
        client.query(
            "MATCH (p:Row:T_django_app_studentprofile) WHERE p.user_id = $user_id DETACH DELETE p",
            {'user_id': str(self.user_id)},
        )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $key OR u.email STARTS WITH 'graph-sentence-' "
            "DETACH DELETE u",
            {'key': row_key('django_app_user', [str(self.user_id)])},
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN ['django_app_studentprofile'] DELETE s"
        )

    def test_sentence_builder_prompt_submission_and_free_check_use_graph(self):
        word = GraphRepository(WordBankItem).create(
            word=self.word_text,
            cefr_level='C1',
            meanings=[{'definition': 'A sentence-builder graph word.'}],
        )
        GraphRepository(SentenceBuilderPromptModel).create(
            id=self.prompt_id,
            word_item=word,
            prompt_instructions='Write one academic sentence using the target word.',
            grammar_focus='Complex Sentences',
        )

        prompt = self.client.get('/api/v1/sentence-builder/prompt/', **self.headers)
        self.assertEqual(prompt.status_code, 200, prompt.data)
        self.assertEqual(prompt.data['word_id'], str(word.id))
        self.assertEqual(prompt.data['target_word'], self.word_text)
        self.assertEqual(prompt.data['grammar_focus'], 'Complex Sentences')
        self.assertEqual(
            prompt.data['prompt_instructions'],
            'Write one academic sentence using the target word.',
        )

        created = self.client.post(
            '/api/v1/sentence-builder/',
            {
                'prompt': self.prompt_id,
                'user_sentence': f'This is a complete academic sentence using {self.word_text}.',
                'grammar_score': 92.0,
                'ai_feedback': {'note': 'Clear and accurate.'},
            },
            format='json',
            **self.headers,
        )
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(str(created.data['user']), str(self.user_id))
        self.assertEqual(created.data['prompt'], self.prompt_id)
        self.assertEqual(created.data['grammar_score'], 92.0)
        submission_id = created.data['id']
        stored = GraphRepository(SentenceBuilderSubmissionModel).get_by_pk(submission_id)
        self.assertEqual(stored.user_id, self.user_id)
        self.assertEqual(stored.prompt_id, self.prompt_id)
        self.assertEqual(SentenceBuilderSubmissionModel.objects.count(), 0)

        listed = self.client.get('/api/v1/sentence-builder/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertIn(submission_id, [item['id'] for item in listed.data['results']])

        with patch(
            'django_app.features.sentence_builder.services.AIEngineClient',
            return_value=_FakeAI(),
        ):
            checked = self.client.post(
                '/api/v1/sentence-builder/free-check/',
                {'sentence': f'This is a complete academic sentence using {self.word_text}.'},
                format='json',
                **self.headers,
            )
        self.assertEqual(checked.status_code, 200, checked.data)
        self.assertEqual(checked.data['evaluation']['band'], 8.0)
        matched_ids = [item['word_id'] for item in checked.data['word_bank_matches']]
        self.assertIn(str(word.id), matched_ids)
        self.assertEqual(WordBankItem.objects.filter(word=self.word_text).count(), 0)
