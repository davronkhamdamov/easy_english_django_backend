"""Graph-backend coverage for ChatGPT practice persistence and MCP actions."""
import copy
import json
import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.chatgpt_practice.mcp.actions import run_action
from django_app.features.chatgpt_practice.models import (
    ChatGPTLearningState,
    ChatGPTPracticeSession,
)
from django_app.features.grammar.models import (
    GrammarMistakeHistory,
    GrammarTopicModel,
    UserGrammarTopicProgress,
)
from django_app.features.identity.models import User
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

BASE = '/api/v1/chatgpt-practice/sessions/'
GATEWAY_SECRET = 'neo4j-chatgpt-gateway-secret'
PREFIX = 'neo4j-chatgpt-'
WORD_PREFIX = 'neo4j_chatgpt_'
SEQUENCE_TABLES = [
    'django_app_chatgptlearningstate',
    'django_app_grammarmistakehistory',
    'django_app_chatgptoauthgrant',
    'django_app_studentprofile',
]


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET=GATEWAY_SECRET)
class GraphChatGPTPracticeTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.other_id = uuid.uuid4()
        self.email = f'neo4j-chatgpt-{self.suffix}@example.invalid'
        self.other_email = f'neo4j-chatgpt-{self.suffix}-other@example.invalid'
        self.username = f'neo4j_chatgpt_{self.suffix}'
        self.other_username = f'neo4j_chatgpt_{self.suffix}_other'
        self.word_text = f'neo4j_chatgpt_word_{self.suffix}'
        self.topic_id = f'neo4j-chatgpt-topic-{self.suffix}'
        self.prompt_id = f'neo4j-chatgpt-prompt-{self.suffix}'
        self.sequences = {}
        self.addCleanup(self._cleanup)
        self.sequences = self._snapshot_sequences()

        self.user = GraphRepository(User).create(
            id=self.user_id, email=self.email, username=self.username,
            password='', first_name='', last_name='', is_active=True,
        )
        self.other = GraphRepository(User).create(
            id=self.other_id, email=self.other_email, username=self.other_username,
            password='', first_name='', last_name='', is_active=True,
        )
        self.word = GraphRepository(WordBankItem).create(
            word=self.word_text,
            cefr_level='B1',
            meanings=[{'definition': 'reach a place'}],
            examples=[{'sentence': 'I arrive early.'}],
        )
        self.topic = GraphRepository(GrammarTopicModel).create(
            id=self.topic_id,
            title=f'Articles {self.suffix}',
            cefr_level='A2',
            description='Choose the right article.',
            markdown_content='Use an before vowel sounds.',
            rules_data=[{'rule': 'an + vowel sound'}],
        )
        GraphRepository(SentenceBuilderPromptModel).create(
            id=self.prompt_id,
            word_item=self.word,
            prompt_instructions='Use a relative clause.',
            grammar_focus='Relative Clauses',
        )
        self.headers = self._headers(self.user_id, self.email)
        self.other_headers = self._headers(self.other_id, self.other_email)

    @staticmethod
    def _headers(user_id, email):
        return {
            'HTTP_X_USER_ID': str(user_id),
            'HTTP_X_USER_EMAIL': email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': GATEWAY_SECRET,
        }

    def _snapshot_sequences(self):
        rows = get_graph_client().query(
            'MATCH (s:Sequence) WHERE s.table IN $tables '
            'RETURN s.table AS table, s.value AS value',
            {'tables': SEQUENCE_TABLES},
        )
        return {row['table']: row['value'] for row in rows}

    def _restore_sequences(self, client):
        for table in SEQUENCE_TABLES:
            original = self.sequences.get(table)
            if original is not None:
                client.query(
                    'MERGE (s:Sequence {table: $table}) SET s.value = $value',
                    {'table': table, 'value': original},
                )
                continue
            rows = client.query(
                f'MATCH (n:Row:T_{table}) WHERE n.id IS NOT NULL '
                'RETURN max(toInteger(n.id)) AS max_id'
            )
            max_id = int(rows[0]['max_id'] or 0) if rows else 0
            if max_id:
                client.query(
                    'MERGE (s:Sequence {table: $table}) SET s.value = $value',
                    {'table': table, 'value': max_id},
                )
            else:
                client.query(
                    'MATCH (s:Sequence {table: $table}) DELETE s',
                    {'table': table},
                )

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_ids = [str(self.user_id), str(self.other_id)]
        statements = [
            (
                'MATCH (s:Row:T_django_app_chatgptpracticesession) '
                'WHERE s.user_id IN $user_ids DETACH DELETE s',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (n:Row:T_django_app_chatgptlearningstate) '
                'WHERE n.user_id IN $user_ids DETACH DELETE n',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (n:Row:T_django_app_grammarmistakehistory) '
                'WHERE n.user_id IN $user_ids DETACH DELETE n',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (g:Row:T_django_app_chatgptoauthgrant) '
                'WHERE g.state STARTS WITH $prefix DETACH DELETE g',
                {'prefix': PREFIX},
            ),
            (
                'MATCH (p:Row:T_django_app_sentencebuilderpromptmodel) '
                'WHERE p.id STARTS WITH $prefix DETACH DELETE p',
                {'prefix': PREFIX},
            ),
            (
                'MATCH (w:Row:T_django_app_wordbankitem) '
                'WHERE w.word STARTS WITH $prefix DETACH DELETE w',
                {'prefix': WORD_PREFIX},
            ),
            (
                'MATCH (t:Row:T_django_app_grammartopicmodel) '
                'WHERE t.id STARTS WITH $prefix DETACH DELETE t',
                {'prefix': PREFIX},
            ),
            (
                'MATCH (p:Row:T_django_app_studentprofile) '
                'WHERE p.user_id IN $user_ids DETACH DELETE p',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (u:Row:T_django_app_user) '
                'WHERE u._key IN $user_keys OR u.email STARTS WITH $email_prefix '
                'OR u.username STARTS WITH $username_prefix DETACH DELETE u',
                {
                    'user_keys': [
                        row_key('django_app_user', [str(self.user_id)]),
                        row_key('django_app_user', [str(self.other_id)]),
                    ],
                    'email_prefix': f'neo4j-chatgpt-{self.suffix}',
                    'username_prefix': f'neo4j_chatgpt_{self.suffix}',
                },
            ),
        ]
        errors = []
        for cypher, params in statements:
            try:
                client.query(cypher, params)
            except Exception as error:  # keep cleaning the remaining prefixes
                errors.append(error)
        try:
            self._restore_sequences(client)
        except Exception as error:
            errors.append(error)
        if errors:
            raise errors[0]

    def _report(self, session_id):
        return {
            'schema_version': 1,
            'session_id': session_id,
            'items': [
                {
                    'kind': 'vocabulary', 'content_id': str(self.word.pk), 'label': self.word_text,
                    'status': 'learned',
                    'usages': [{'original_text': 'I arrive early.', 'is_correct': True}],
                },
                {
                    'kind': 'grammar', 'content_id': self.topic_id, 'label': 'Articles',
                    'status': 'learning',
                    'usages': [{
                        'original_text': 'a apple', 'is_correct': False,
                        'corrected_text': 'an apple', 'explanation': 'Vowel sound.',
                    }],
                },
                {
                    'kind': 'vocabulary', 'label': 'early', 'status': 'learning',
                    'usages': [{'original_text': 'I arrive early.', 'is_correct': True}],
                },
                {
                    'kind': 'grammar', 'label': 'Past simple', 'status': 'learning',
                    'usages': [{
                        'original_text': 'I arrive yesterday.', 'is_correct': False,
                        'corrected_text': 'I arrived yesterday.', 'explanation': 'Past time.',
                    }],
                },
            ],
        }

    def test_sessions_report_mistakes_and_history_use_graph(self):
        created = self.client.post(BASE, {
            'vocabulary_ids': [str(self.word.pk)], 'grammar_ids': [self.topic_id],
        }, format='json', **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        session_id = created.data['session_id']
        self.assertEqual([item['kind'] for item in created.data['content']], ['vocabulary', 'grammar'])

        stored = GraphRepository(ChatGPTPracticeSession).get_by_pk(session_id)
        self.assertIsNone(stored.report)
        self.assertFalse(ChatGPTPracticeSession.objects.filter(pk=session_id).exists())

        detail = self.client.get(BASE + session_id + '/', **self.headers)
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertIn('Use an before vowel sounds.', detail.data['prompt'])
        self.assertIn('reach a place', detail.data['prompt'])
        self.assertIn(session_id, detail.data['prompt'])
        self.assertNotIn(self.email, detail.data['prompt'])
        self.assertEqual(
            self.client.get(BASE + session_id + '/', **self.other_headers).status_code, 404,
        )

        report = self._report(session_id)
        imported = self.client.post(
            BASE + session_id + '/report/', report, format='json', **self.headers,
        )
        self.assertEqual(imported.status_code, 200, imported.data)
        self.assertEqual(imported.data['result'], 'imported')

        states = GraphRepository(ChatGPTLearningState).filter(user=self.user)
        self.assertEqual(len(states), 4)
        states_by_key = {state.item_key: state for state in states}
        self.assertEqual(states_by_key[f'id:{self.word.pk}'].status, 'learned')
        self.assertEqual(states_by_key[f'id:{self.word.pk}'].word_id, self.word.pk)
        self.assertEqual(states_by_key[f'id:{self.topic_id}'].topic_id, self.topic_id)
        self.assertEqual(states_by_key[f'id:{self.topic_id}'].status, 'learning')
        self.assertIsNone(states_by_key['label:early'].word_id)
        self.assertIsNone(states_by_key['label:past simple'].topic_id)
        self.assertTrue(all(state.latest_session_id == uuid.UUID(session_id) for state in states))

        mistakes = GraphRepository(GrammarMistakeHistory).filter(user=self.user, order_by='pk')
        self.assertEqual(len(mistakes), 2)
        by_category = {mistake.category: mistake for mistake in mistakes}
        self.assertEqual(by_category['Articles'].occurrence_count, 1)
        self.assertEqual(by_category['Articles'].corrected_text, 'an apple')
        self.assertEqual(by_category['Articles'].explanation, 'Vowel sound.')
        self.assertEqual(by_category['Articles'].source_module, 'chatgpt_practice')
        self.assertFalse(by_category['Articles'].is_resolved)
        self.assertFalse(GrammarMistakeHistory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(VocabularyMastery.objects.exists())
        self.assertFalse(UserGrammarTopicProgress.objects.exists())

        duplicate = self.client.post(BASE + session_id + '/report/', {
            'report': '```json\n' + json.dumps(report) + '\n```',
        }, format='json', **self.headers)
        self.assertEqual(duplicate.status_code, 200, duplicate.data)
        self.assertEqual(duplicate.data['result'], 'duplicate')
        mistake = GraphRepository(GrammarMistakeHistory).first(user=self.user, category='Articles')
        self.assertEqual(mistake.occurrence_count, 1)

        changed = copy.deepcopy(report)
        changed['items'][0]['status'] = 'learning'
        conflict = self.client.post(
            BASE + session_id + '/report/', changed, format='json', **self.headers,
        )
        self.assertEqual(conflict.status_code, 409)
        word_state = GraphRepository(ChatGPTLearningState).first(
            user=self.user, word_id=self.word.pk,
        )
        self.assertEqual(word_state.status, 'learned')

        history = self.client.get(
            f'/api/v1/chatgpt-practice/grammar/{self.topic_id}/history/', **self.headers,
        )
        self.assertEqual(history.status_code, 200, history.data)
        self.assertEqual(history.data['count'], 1)
        self.assertEqual(history.data['status'], 'learning')
        self.assertEqual(history.data['progress_percent'], 0)
        self.assertEqual(history.data['results'][0]['session_id'], session_id)
        stored = GraphRepository(ChatGPTPracticeSession).get_by_pk(session_id)
        expected_items = [
            item for item in stored.report['items']
            if item['kind'] == 'grammar' and item['content_id'] == self.topic_id
        ]
        self.assertEqual(history.data['results'][0]['items'], expected_items)

        vocab_history = self.client.get(
            f'/api/v1/chatgpt-practice/vocabulary/{self.word.pk}/history/', **self.headers,
        )
        self.assertEqual(vocab_history.status_code, 200, vocab_history.data)
        self.assertEqual(vocab_history.data['count'], 1)
        self.assertEqual(vocab_history.data['results'][0]['session_id'], session_id)
        self.assertEqual(vocab_history.data['results'][0]['words'], [self.word_text])

        self.assertEqual(
            self.client.get(
                f'/api/v1/chatgpt-practice/grammar/{self.topic_id}/history/', **self.other_headers,
            ).data['count'],
            0,
        )
        self.assertEqual(
            self.client.get(
                f'/api/v1/chatgpt-practice/vocabulary/{self.word.pk}/history/', **self.other_headers,
            ).data,
            {'count': 0, 'results': []},
        )

        # A later session with correct grammar usage advances progress and history.
        second = self.client.post(BASE, {'grammar_ids': [self.topic_id]}, format='json', **self.headers)
        self.assertEqual(second.status_code, 201, second.data)
        second_id = second.data['session_id']
        second_report = {
            'schema_version': 1, 'session_id': second_id,
            'items': [{
                'kind': 'grammar', 'content_id': self.topic_id, 'label': 'Articles',
                'status': 'learning',
                'usages': [{'original_text': 'There are two books.', 'is_correct': True}],
            }],
        }
        saved = self.client.post(
            BASE + second_id + '/report/', second_report, format='json', **self.headers,
        )
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data['result'], 'imported')

        progress = self.client.get(
            f'/api/v1/chatgpt-practice/grammar/{self.topic_id}/history/', **self.headers,
        ).data
        self.assertEqual(progress['count'], 2)
        self.assertEqual(progress['progress_percent'], 10)
        self.assertEqual([item['session_id'] for item in progress['results']], [second_id, session_id])
        self.assertEqual(progress['results'][0]['correct_uses'], 1)
        self.assertEqual(progress['results'][1]['correct_uses'], 0)

        from django_app.features.chatgpt_practice.services import grammar_progress_by_topic

        by_topic = grammar_progress_by_topic(self.user)
        self.assertEqual(by_topic[self.topic_id]['progress_percent'], 10)
        self.assertEqual(by_topic[self.topic_id]['distinct_correct_uses'], 1)
        self.assertEqual(grammar_progress_by_topic(self.other)[self.topic_id]['progress_percent'], 0)
        self.assertFalse(ChatGPTPracticeSession.objects.exists())
        self.assertFalse(ChatGPTLearningState.objects.exists())

    def test_sentence_builder_sessions_and_history_use_graph(self):
        created = self.client.post('/api/v1/chatgpt-practice/sentence-builder/sessions/', {
            'word_id': str(self.word.pk),
        }, format='json', **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        session_id = created.data['session_id']
        self.assertIn(session_id, created.data['launch_prompt'])
        self.assertEqual(created.data['content'][0]['sentence_builder']['target_word'], self.word_text)

        snapshot = run_action(str(self.user_id), 'get_practice_session', {'session_id': session_id})
        self.assertEqual(snapshot['session_id'], session_id)
        self.assertEqual(snapshot['content'][0]['content_id'], str(self.word.pk))
        self.assertIn('Use a relative clause.', snapshot['prompt'])
        self.assertIn('submit_practice_report', snapshot['prompt'])

        invalid = self.client.post(BASE + session_id + '/report/', {
            'schema_version': 1, 'session_id': session_id,
            'items': [{
                'kind': 'vocabulary', 'content_id': None, 'label': 'unrelated',
                'status': 'learning',
                'usages': [{'original_text': 'An unrelated sentence.', 'is_correct': True}],
            }],
        }, format='json', **self.headers)
        self.assertEqual(invalid.status_code, 400)
        self.assertIn('Report only the target word', str(invalid.data))
        self.assertIsNone(GraphRepository(ChatGPTPracticeSession).get_by_pk(session_id).report)

        report = {
            'schema_version': 1, 'session_id': session_id,
            'items': [{
                'kind': 'vocabulary', 'content_id': str(self.word.pk), 'label': self.word_text,
                'status': 'learning',
                'usages': [{'original_text': f'I use {self.word_text} in a relative clause.',
                            'is_correct': True}],
            }],
        }
        saved = run_action(str(self.user_id), 'submit_practice_report', {
            'session_id': session_id, 'report': report,
        })
        self.assertEqual(saved['result'], 'imported')
        self.assertEqual(saved['saved'], True)
        self.assertEqual(saved['message'], 'Practice report saved in Easy English.')

        duplicate = run_action(str(self.user_id), 'submit_practice_report', {
            'session_id': session_id, 'report': report,
        })
        self.assertEqual(duplicate['result'], 'duplicate')
        self.assertEqual(duplicate['message'], 'Practice report was already saved in Easy English.')
        self.assertEqual(duplicate['imported_at'], saved['imported_at'])

        history = self.client.get(
            '/api/v1/chatgpt-practice/sentence-builder/sessions/', **self.headers,
        )
        self.assertEqual(history.status_code, 200, history.data)
        self.assertEqual(history.data['count'], 1)
        self.assertEqual(history.data['results'][0]['session_id'], session_id)
        self.assertEqual(history.data['results'][0]['words'], [self.word_text])
        self.assertEqual(history.data['results'][0]['items'], saved['report']['items'])
        self.assertEqual(
            self.client.get(
                '/api/v1/chatgpt-practice/sentence-builder/sessions/', **self.other_headers,
            ).data['count'],
            0,
        )

        selected = self.client.post('/api/v1/chatgpt-practice/sentence-builder/sessions/', {
            'selected_words': [self.word_text, 'on time', self.word_text.upper()],
        }, format='json', **self.headers)
        self.assertEqual(selected.status_code, 201, selected.data)
        selected_snapshot = run_action(str(self.user_id), 'get_practice_session', {
            'session_id': selected.data['session_id'],
        })
        self.assertEqual(
            [(item['label'], item['content_id']) for item in selected_snapshot['content']],
            [(self.word_text, str(self.word.pk)), ('on time', None)],
        )
        self.assertIn('Write one sentence using every listed target word.', selected_snapshot['prompt'])

        started = run_action(str(self.user_id), 'start_sentence_builder', {
            'word_id': str(self.word.pk),
        })
        self.assertEqual(started['content'][0]['sentence_builder']['target_word'], self.word_text)
        self.assertIn('submit_practice_report', started['prompt'])

        # The sentence-builder history endpoint only lists sentence sessions.
        manual = self.client.post(BASE, {'grammar_ids': [self.topic_id]}, format='json', **self.headers)
        self.assertEqual(manual.status_code, 201, manual.data)
        self.assertEqual(
            self.client.get(
                '/api/v1/chatgpt-practice/sentence-builder/sessions/', **self.headers,
            ).data['count'],
            1,
        )

    def test_invalid_reports_and_failed_imports_roll_back_graph_changes(self):
        created = self.client.post(BASE, {
            'vocabulary_ids': [str(self.word.pk)], 'grammar_ids': [self.topic_id],
        }, format='json', **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        session_id = created.data['session_id']

        for payload in [
            {},
            {'grammar_ids': ['neo4j-chatgpt-missing']},
            {'vocabulary_ids': ['bad']},
            {'user_id': str(self.other_id)},
        ]:
            response = self.client.post(BASE, payload, format='json', **self.headers)
            self.assertEqual(response.status_code, 400, payload)

        valid = self._report(session_id)
        invalid_reports = []
        for key, value in [('status', 'expert'), ('content_id', 'unknown'), ('usages', [])]:
            report = copy.deepcopy(valid)
            report['items'][1][key] = value
            invalid_reports.append(report)
        report = copy.deepcopy(valid)
        report['items'][0]['content_id'] = 'invalid-uuid'
        invalid_reports.append(report)
        report = copy.deepcopy(valid)
        report['items'][1]['usages'][0].pop('corrected_text')
        invalid_reports.append(report)
        report = copy.deepcopy(valid)
        report['items'].append(copy.deepcopy(report['items'][0]))
        invalid_reports.append(report)
        report = copy.deepcopy(valid)
        report['session_id'] = '00000000-0000-0000-0000-000000000000'
        invalid_reports.append(report)
        invalid_reports.extend([{'report': 'bad json'}, {'report': '```json\n{}'}, {'schema_version': 2}, []])
        for report in invalid_reports:
            with self.subTest(report=report):
                response = self.client.post(
                    BASE + session_id + '/report/', report, format='json', **self.headers,
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    GraphRepository(ChatGPTLearningState).filter(user=self.user), [],
                )
                self.assertEqual(
                    GraphRepository(GrammarMistakeHistory).filter(user=self.user), [],
                )
                self.assertIsNone(
                    GraphRepository(ChatGPTPracticeSession).get_by_pk(session_id).report,
                )

        original_update = GraphRepository.update

        def failing_update(repository, instance, **changes):
            if repository.model is ChatGPTPracticeSession:
                raise RuntimeError('graph failure')
            return original_update(repository, instance, **changes)

        with patch.object(GraphRepository, 'update', new=failing_update):
            with self.assertRaises(RuntimeError):
                self.client.post(
                    BASE + session_id + '/report/', valid, format='json', **self.headers,
                )
        self.assertEqual(GraphRepository(ChatGPTLearningState).filter(user=self.user), [])
        self.assertEqual(GraphRepository(GrammarMistakeHistory).filter(user=self.user), [])
        stored = GraphRepository(ChatGPTPracticeSession).get_by_pk(session_id)
        self.assertIsNone(stored.report)
        self.assertIsNone(stored.imported_at)

        saved = self.client.post(
            BASE + session_id + '/report/', valid, format='json', **self.headers,
        )
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data['result'], 'imported')

    def test_mcp_actions_and_grammar_progress_use_graph(self):
        found = run_action(str(self.user_id), 'find_practice_content', {
            'query': self.suffix, 'kind': 'all',
        })
        self.assertEqual(found['limit_per_kind'], 20)
        self.assertEqual([item['kind'] for item in found['items']], ['grammar', 'vocabulary'])
        self.assertEqual(found['items'][0]['content_id'], self.topic_id)
        self.assertEqual(found['items'][1]['content_id'], str(self.word.pk))

        grammar_only = run_action(str(self.user_id), 'find_practice_content', {
            'query': self.suffix, 'kind': 'grammar',
        })
        self.assertEqual([item['kind'] for item in grammar_only['items']], ['grammar'])
        vocab_only = run_action(str(self.user_id), 'find_practice_content', {
            'query': self.suffix, 'kind': 'vocabulary',
        })
        self.assertEqual([item['kind'] for item in vocab_only['items']], ['vocabulary'])
        with self.assertRaisesMessage(ValueError, 'Use a query up to 200 characters'):
            run_action(str(self.user_id), 'find_practice_content', {'kind': 'other'})

        session = run_action(str(self.user_id), 'start_practice', {
            'grammar_ids': [self.topic_id], 'vocabulary_ids': [str(self.word.pk)],
        })
        self.assertEqual(len(session['content']), 2)
        self.assertIn('submit_practice_report', session['prompt'])
        self.assertEqual(
            run_action(str(self.user_id), 'get_practice_session', {
                'session_id': session['session_id'],
            }),
            session,
        )
        with self.assertRaisesMessage(ValueError, 'not found'):
            run_action(str(self.other_id), 'get_practice_session', {
                'session_id': session['session_id'],
            })

        report = {
            'schema_version': 1, 'session_id': session['session_id'],
            'items': [{
                'kind': 'grammar', 'content_id': self.topic_id, 'label': 'Articles',
                'status': 'learning',
                'usages': [{'original_text': 'There are two books.', 'is_correct': True}],
            }],
        }
        saved = run_action(str(self.user_id), 'submit_practice_report', {
            'session_id': session['session_id'], 'report': report,
        })
        self.assertEqual(saved['result'], 'imported')
        self.assertTrue(saved['saved'])
        self.assertIsNotNone(saved['imported_at'])

        duplicate = run_action(str(self.user_id), 'submit_practice_report', {
            'session_id': session['session_id'], 'report': report,
        })
        self.assertEqual(duplicate['result'], 'duplicate')

        progress = run_action(str(self.user_id), 'get_grammar_progress', {
            'grammar_id': self.topic_id, 'offset': 0, 'limit': 1,
        })
        self.assertEqual(progress['progress_percent'], 10)
        self.assertEqual(progress['distinct_correct_uses'], 1)
        self.assertEqual(progress['report_count'], 1)
        self.assertEqual(progress['reports'][0]['correct_uses'], 1)
        self.assertEqual(progress['reports'][0]['items'], saved['report']['items'])
        other_progress = run_action(str(self.other_id), 'get_grammar_progress', {
            'grammar_id': self.topic_id, 'offset': 0, 'limit': 1,
        })
        self.assertEqual(other_progress['progress_percent'], 0)
        self.assertEqual(other_progress['reports'], [])

        with self.assertRaisesMessage(ValueError, 'different report'):
            changed = copy.deepcopy(report)
            changed['items'][0]['status'] = 'learned'
            run_action(str(self.user_id), 'submit_practice_report', {
                'session_id': session['session_id'], 'report': changed,
            })
        with self.assertRaisesMessage(ValueError, 'not found'):
            run_action(str(self.other_id), 'submit_practice_report', {
                'session_id': session['session_id'], 'report': report,
            })
        with self.assertRaisesMessage(ValueError, 'Grammar topic not found'):
            run_action(str(self.user_id), 'get_grammar_progress', {
                'grammar_id': f'{PREFIX}missing', 'offset': 0, 'limit': 1,
            })
        with self.assertRaisesMessage(ValueError, 'unavailable'):
            run_action(str(uuid.uuid4()), 'find_practice_content', {})
        with self.assertRaisesMessage(ValueError, 'unavailable'):
            run_action('unknown-user', 'find_practice_content', {})

        self.assertFalse(ChatGPTPracticeSession.objects.exists())
        self.assertFalse(ChatGPTLearningState.objects.exists())
        self.assertFalse(GrammarMistakeHistory.objects.exists())
