from unittest.mock import patch
from django.test import TestCase
from django_app.features.identity.models import User
from django_app.features.grammar.models import GrammarTopicModel, GrammarMistakeHistory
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
        self.assertEqual(self.call('submit_practice_report', session_id=session['session_id'], report=report)['result'], 'duplicate')
        self.assertEqual(GrammarMistakeHistory.objects.get(user=self.user).occurrence_count, 1)
        self.assertEqual(ChatGPTLearningState.objects.get(user=self.user).status, 'learning')
        report['items'][0]['status'] = 'learned'
        with self.assertRaisesMessage(ValueError, 'different report'):
            self.call('submit_practice_report', session_id=session['session_id'], report=report)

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
