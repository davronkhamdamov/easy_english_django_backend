from unittest.mock import patch
from django.test import TestCase
from rest_framework.test import APIClient
from django_app.features.identity.models import User
from django_app.features.grammar.models import GrammarTopicModel, GrammarMistakeHistory, UserGrammarTopicProgress
from django_app.features.vocabulary.models import WordBankItem
from .mcp.actions import run_action
from .mcp.config import MCPConfig
from .models import ChatGPTLearningState, ChatGPTPracticeSession


class PluginActionsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='plugin', email='plugin@example.com')
        self.other = User.objects.create_user(username='another', email='another@example.com')
        self.topic = GrammarTopicModel.objects.create(id='plugin-past', title='Plugin past tense')
        self.word = WordBankItem.objects.create(word='plugin-word')

    def call(self, name, **arguments):
        return run_action(str(self.user.pk), name, arguments)

    def test_content_lookup_and_selected_lesson(self):
        results = self.call('find_practice_content', query='Plugin', kind='all')['items']
        self.assertEqual({item['content_id'] for item in results}, {self.topic.pk, str(self.word.pk)})
        session = self.call('start_practice', grammar_ids=[self.topic.pk], vocabulary_ids=[str(self.word.pk)])
        self.assertIn('submit_practice_report', session['prompt'])
        self.assertNotIn('I will copy it back', session['prompt'])
        self.assertEqual(len(session['content']), 2)
        self.assertEqual(self.call('get_practice_session', session_id=session['session_id']), session)

    def test_save_and_retry(self):
        session = self.call('start_practice', grammar_ids=[self.topic.pk])
        report = {'schema_version': 1, 'session_id': session['session_id'], 'items': [{
            'kind': 'grammar', 'content_id': self.topic.pk, 'label': 'Past tense', 'status': 'learning',
            'usages': [{'original_text': 'I go yesterday.', 'is_correct': False,
                        'corrected_text': 'I went yesterday.', 'explanation': 'Use the past tense.'}],
        }]}
        saved = self.call('submit_practice_report', session_id=session['session_id'], report=report)
        self.assertEqual(saved['result'], 'imported')
        self.assertTrue(saved['saved'])
        self.assertEqual(saved['message'], 'Practice report saved in Easy English.')
        self.assertEqual(saved['session_id'], session['session_id'])
        self.assertIsNotNone(saved['imported_at'])
        duplicate = self.call('submit_practice_report', session_id=session['session_id'], report=report)
        self.assertEqual(duplicate['result'], 'duplicate')
        self.assertTrue(duplicate['saved'])
        self.assertEqual(duplicate['message'], 'Practice report was already saved in Easy English.')
        self.assertEqual(duplicate['imported_at'], saved['imported_at'])
        self.assertEqual(GrammarMistakeHistory.objects.get(user=self.user).occurrence_count, 1)
        self.assertEqual(ChatGPTLearningState.objects.get(user=self.user).status, 'learning')
        progress = self.call('get_grammar_progress', grammar_id=self.topic.pk, offset=0, limit=1)
        self.assertEqual(progress['progress_percent'], 0)
        self.assertEqual(progress['report_count'], 1)
        self.assertEqual(progress['reports'][0]['items'], saved['report']['items'])
        other_progress = run_action(str(self.other.pk), 'get_grammar_progress', {
            'grammar_id': self.topic.pk, 'offset': 0, 'limit': 1,
        })
        self.assertEqual(other_progress['progress_percent'], 0)
        self.assertEqual(other_progress['reports'], [])
        report['items'][0]['status'] = 'learned'
        with self.assertRaisesMessage(ValueError, 'different report'):
            self.call('submit_practice_report', session_id=session['session_id'], report=report)

    def test_grammar_progress_filters_mixed_reports_and_paginates(self):
        other_topic = GrammarTopicModel.objects.create(id='other-topic', title='Other topic')
        selection = [self.topic.pk, other_topic.pk]
        for correct in [False, True]:
            session = self.call('start_practice', grammar_ids=selection)
            self.call('submit_practice_report', session_id=session['session_id'], report={
                'schema_version': 1, 'session_id': session['session_id'], 'items': [
                    {'kind': 'grammar', 'content_id': topic, 'label': topic, 'status': 'learning',
                     'usages': [{'original_text': 'My answer', 'is_correct': is_correct,
                                 'corrected_text': 'A correction', 'explanation': 'An explanation'}]}
                    for topic, is_correct in [(self.topic.pk, correct), (other_topic.pk, True)]
                ],
            })
        first = self.call('get_grammar_progress', grammar_id=self.topic.pk, offset=0, limit=1)
        self.assertEqual(first['progress_percent'], 10)
        self.assertEqual(first['distinct_correct_uses'], 1)
        self.assertEqual(first['reports'][0]['correct_uses'], 1)
        self.assertEqual(len(first['reports'][0]['items']), 1)
        self.assertEqual(first['next_offset'], 1)
        second = self.call('get_grammar_progress', grammar_id=self.topic.pk, offset=1, limit=1)
        self.assertEqual(second['reports'][0]['correct_uses'], 0)
        self.assertIsNone(second['next_offset'])

    def test_grammar_becomes_learned_after_distinct_correct_uses(self):
        def save_examples(examples):
            session = self.call('start_practice', grammar_ids=[self.topic.pk])
            self.assertIn('Have a natural conversation', session['prompt'])
            self.call('submit_practice_report', session_id=session['session_id'], report={
                'schema_version': 1, 'session_id': session['session_id'], 'items': [{
                    'kind': 'grammar', 'content_id': self.topic.pk,
                    'label': self.topic.title, 'status': 'learning',
                    'usages': [{'original_text': example, 'is_correct': True} for example in examples],
                }],
            })
            return self.call('get_grammar_progress', grammar_id=self.topic.pk, offset=0, limit=1)

        progress = save_examples([f'I visited place {number}.' for number in range(9)])
        self.assertEqual((progress['progress_percent'], progress['status']), (90, 'learning'))
        progress = save_examples(['I VISITED  place 0!', 'I walked home.'])
        self.assertEqual((progress['progress_percent'], progress['status']), (100, 'learned'))
        self.assertEqual(progress['distinct_correct_uses'], 10)

        UserGrammarTopicProgress.objects.create(
            user=self.user, topic=self.topic, mastery_percentage=84, status='current',
        )
        client = APIClient()
        for user, mastery, correct_uses in [(self.user, 84, 10), (self.other, None, 0)]:
            client.force_authenticate(user=user)
            response = client.get('/api/v1/grammar/topics/?summary=true&paginate=false')
            self.assertEqual(response.status_code, 200)
            topic = next(item for item in response.data if item['id'] == self.topic.pk)
            self.assertEqual(topic['mastery_percentage'], mastery)
            self.assertEqual(topic['chatgpt_progress']['distinct_correct_uses'], correct_uses)
            self.assertEqual(topic['chatgpt_progress']['progress_percent'], correct_uses * 10)

    def test_account_isolation(self):
        session = self.call('start_practice', grammar_ids=[self.topic.pk])
        for name in ['get_practice_session', 'submit_practice_report']:
            with self.assertRaisesMessage(ValueError, 'not found'):
                run_action(str(self.other.pk), name, {'session_id': session['session_id'], 'report': {}})
        self.user.is_active = False
        self.user.save()
        with self.assertRaisesMessage(ValueError, 'unavailable'):
            self.call('find_practice_content')
        with self.assertRaisesMessage(ValueError, 'unavailable'):
            run_action('unknown-user', 'find_practice_content', {})

    def test_validation_and_empty_report(self):
        with self.assertRaises(ValueError):
            self.call('start_practice', grammar_ids=['not-real'])
        session = self.call('start_practice', grammar_ids=[self.topic.pk])
        with self.assertRaises(ValueError):
            self.call('submit_practice_report', session_id=session['session_id'],
                      report={'schema_version': 1, 'session_id': str(self.other.pk), 'items': []})
        self.assertIsNone(ChatGPTPracticeSession.objects.get(pk=session['session_id']).report)
        result = self.call('submit_practice_report', session_id=session['session_id'],
                           report={'schema_version': 1, 'session_id': session['session_id'], 'items': []})
        self.assertEqual(result['result'], 'imported')


class PluginConfigTests(TestCase):
    def test_requires_https_auth_configuration(self):
        with patch.dict('os.environ', {}, clear=True):
            with self.assertRaisesMessage(ValueError, 'OAuth issuer'):
                MCPConfig.from_env()
        with patch.dict('os.environ', {
            'EASY_ENGLISH_OAUTH_ISSUER': 'https://auth.example.test/',
            'EASY_ENGLISH_OAUTH_JWKS_URL': 'https://auth.example.test/keys',
        }, clear=True):
            self.assertEqual(MCPConfig.from_env().public_url, 'https://mcp.easy-english.uz/mcp')
            with patch.dict('os.environ', {'EASY_ENGLISH_MCP_URL': 'http://mcp.easy-english.uz/mcp'}):
                with self.assertRaises(ValueError):
                    MCPConfig.from_env()
