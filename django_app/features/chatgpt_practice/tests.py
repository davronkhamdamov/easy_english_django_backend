import copy
import json
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from django_app.features.grammar.models import GrammarMistakeHistory, GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.identity.models import User
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from .models import ChatGPTLearningState, ChatGPTPracticeSession

BASE = '/api/v1/chatgpt-practice/sessions/'


class ChatGPTPracticeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='practice', email='practice@example.com', password='test')
        self.other = User.objects.create_user(username='other', email='other@example.com', password='test')
        self.client = APIClient()
        self.client.force_authenticate(self.user)
        self.word = WordBankItem.objects.create(word='arrive', meanings=[{'definition': 'reach a place'}])
        self.topic = GrammarTopicModel.objects.create(id='articles', title='Articles', markdown_content='Use an before vowel sounds.')
        response = self.client.post(BASE, {
            'vocabulary_ids': [str(self.word.pk)], 'grammar_ids': [self.topic.pk],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.session_id = response.data['session_id']
        self.detail = BASE + self.session_id + '/'
        self.url = self.detail + 'report/'

    def report(self):
        return {
            'schema_version': 1, 'session_id': self.session_id, 'items': [
                {'kind': 'vocabulary', 'content_id': str(self.word.pk), 'label': 'arrive',
                 'status': 'learned', 'usages': [{'original_text': 'I arrive early.', 'is_correct': True}]},
                {'kind': 'grammar', 'content_id': self.topic.pk, 'label': 'Articles',
                 'status': 'learning', 'usages': [{'original_text': 'a apple', 'is_correct': False,
                                                'corrected_text': 'an apple', 'explanation': 'Vowel sound.'}]},
                {'kind': 'vocabulary', 'label': 'early', 'status': 'learning',
                 'usages': [{'original_text': 'I arrive early.', 'is_correct': True}]},
            ],
        }

    def test_prompt_uses_backend_and_excludes_identity(self):
        data = self.client.get(self.detail).data
        self.assertIn('Use an before vowel sounds.', data['prompt'])
        self.assertIn('reach a place', data['prompt'])
        self.assertIn(self.session_id, data['prompt'])
        self.assertNotIn(self.user.email, data['prompt'])
        for payload in [{'grammar_ids': [self.topic.pk]}, {'vocabulary_ids': [str(self.word.pk)]}]:
            self.assertEqual(self.client.post(BASE, payload, format='json').status_code, 201)

    def test_import_evidence_status_and_mistakes_without_mastery_changes(self):
        response = self.client.post(self.url, self.report(), format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['result'], 'imported')
        self.assertEqual(ChatGPTLearningState.objects.count(), 3)
        self.assertEqual(ChatGPTLearningState.objects.get(word=self.word).status, 'learned')
        self.assertEqual(ChatGPTLearningState.objects.get(topic=self.topic).status, 'learning')
        mistake = GrammarMistakeHistory.objects.get(user=self.user)
        self.assertEqual(mistake.source_module, 'chatgpt_practice')
        self.assertEqual(mistake.corrected_text, 'an apple')
        self.assertFalse(VocabularyMastery.objects.exists())
        self.assertFalse(UserGrammarTopicProgress.objects.exists())
        self.assertEqual(len(self.client.get(self.detail).data['report']['items']), 3)

    def test_retry_code_fence_and_conflict(self):
        report = self.report()
        self.client.post(self.url, report, format='json')
        response = self.client.post(self.url, {'report': '```json\n' + json.dumps(report) + '\n```'}, format='json')
        self.assertEqual(response.data['result'], 'duplicate')
        self.assertEqual(GrammarMistakeHistory.objects.get().occurrence_count, 1)
        report['items'][0]['status'] = 'learning'
        self.assertEqual(self.client.post(self.url, report, format='json').status_code, 409)
        self.assertEqual(ChatGPTLearningState.objects.get(word=self.word).status, 'learned')

    def test_later_import_updates_status_and_preserves_history(self):
        self.client.post(self.url, self.report(), format='json')
        second = self.client.post(BASE, {'grammar_ids': [self.topic.pk]}, format='json').data['session_id']
        report = self.report()
        report['session_id'] = second
        report['items'][0]['status'] = 'learning'
        response = self.client.post(BASE + second + '/report/', report, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(ChatGPTLearningState.objects.get(word=self.word).status, 'learning')
        self.assertEqual(GrammarMistakeHistory.objects.get().occurrence_count, 2)
        self.assertEqual(self.client.get(self.detail).data['report']['items'][0]['status'], 'learned')

    def test_empty_report_is_imported_and_idempotent(self):
        report = {'schema_version': 1, 'session_id': self.session_id, 'items': []}
        self.assertEqual(self.client.post(self.url, report, format='json').data['result'], 'imported')
        self.assertEqual(self.client.post(self.url, report, format='json').data['result'], 'duplicate')
        self.assertFalse(ChatGPTLearningState.objects.exists())

    def test_invalid_reports_are_atomic(self):
        invalid = []
        for key, value in [('status', 'expert'), ('content_id', 'unknown'), ('usages', [])]:
            report = self.report()
            report['items'][1][key] = value
            invalid.append(report)
        report = self.report()
        report['items'][0]['content_id'] = 'invalid-uuid'
        invalid.append(report)
        report = self.report()
        report['items'][1]['usages'][0].pop('corrected_text')
        invalid.append(report)
        report = self.report()
        report['items'].append(copy.deepcopy(report['items'][0]))
        invalid.append(report)
        report = self.report()
        report['session_id'] = '00000000-0000-0000-0000-000000000000'
        invalid.append(report)
        invalid.extend([{'report': 'bad json'}, {'report': '```json\n{}'}, {'schema_version': 2}, []])
        for report in invalid:
            with self.subTest(report=report):
                self.assertEqual(self.client.post(self.url, report, format='json').status_code, 400)
                self.assertFalse(ChatGPTLearningState.objects.exists())
                self.assertFalse(GrammarMistakeHistory.objects.exists())
                self.assertIsNone(ChatGPTPracticeSession.objects.get(pk=self.session_id).report)

    def test_database_failure_rolls_back_entire_import(self):
        with patch.object(GrammarMistakeHistory, 'save', side_effect=RuntimeError('database failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.url, self.report(), format='json')
        self.assertFalse(ChatGPTLearningState.objects.exists())
        self.assertIsNone(ChatGPTPracticeSession.objects.get(pk=self.session_id).report)

    def test_authentication_and_user_isolation(self):
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(self.detail).status_code, 404)
        self.assertEqual(self.client.post(self.url, self.report(), format='json').status_code, 404)
        self.client.force_authenticate(None)
        for response in [self.client.get(self.detail), self.client.post(self.url, self.report(), format='json'),
                         self.client.post(BASE, {'grammar_ids': [self.topic.pk]}, format='json')]:
            self.assertIn(response.status_code, [401, 403])

    def test_invalid_selection(self):
        for payload in [{}, {'grammar_ids': ['missing']}, {'vocabulary_ids': ['bad']}, {'user_id': str(self.other.pk)}]:
            self.assertEqual(self.client.post(BASE, payload, format='json').status_code, 400)

    def test_incidental_grammar_and_incorrect_vocabulary(self):
        report = self.report()
        report['items'][0]['usages'] = [{
            'original_text': 'I arrive yesterday.', 'is_correct': False,
            'corrected_text': 'I arrived yesterday.', 'explanation': 'Use the past form.',
        }]
        report['items'][0]['status'] = 'learning'
        report['items'].append({
            'kind': 'grammar', 'label': 'Past simple', 'status': 'learning',
            'usages': [{'original_text': 'I arrive yesterday.', 'is_correct': False,
                        'corrected_text': 'I arrived yesterday.', 'explanation': 'Past time.'}],
        })
        response = self.client.post(self.url, {'report': json.dumps(report)}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        incidental = ChatGPTLearningState.objects.get(kind='grammar', label='Past simple')
        self.assertIsNone(incidental.topic_id)
        self.assertEqual(GrammarMistakeHistory.objects.count(), 2)
        self.assertFalse(response.data['report']['items'][0]['usages'][0]['is_correct'])
        self.assertFalse(GrammarTopicModel.objects.filter(title='Past simple').exists())
