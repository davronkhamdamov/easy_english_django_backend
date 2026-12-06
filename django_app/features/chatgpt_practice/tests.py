import copy
import json
from unittest.mock import patch

from django.test import TestCase
from rest_framework.test import APIClient

from django_app.features.grammar.models import GrammarMistakeHistory, GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.identity.models import User
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from .models import ChatGPTLearningState, ChatGPTPracticeSession
from .mcp.actions import run_action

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

    def test_mobile_lesson_session_can_be_read_and_saved_by_plugin(self):
        response = self.client.post(BASE, {
            'grammar_ids': [self.topic.pk], 'delivery': 'plugin',
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        session_id = response.data['session_id']
        self.assertIn(session_id, response.data['launch_prompt'])
        self.assertIn('get_practice_session', response.data['launch_prompt'])

        session = run_action(self.user.pk, 'get_practice_session', {'session_id': session_id})
        self.assertEqual([item['content_id'] for item in session['content']], [self.topic.pk])
        self.assertIn('submit_practice_report', session['prompt'])
        with self.assertRaisesMessage(ValueError, 'not found'):
            run_action(self.other.pk, 'get_practice_session', {'session_id': session_id})

        report = self.report()
        report['session_id'] = session_id
        report['items'] = [report['items'][1]]
        result = run_action(self.user.pk, 'submit_practice_report', {
            'session_id': session_id, 'report': report,
        })
        self.assertEqual(result['result'], 'imported')
        self.assertEqual(self.client.get(BASE + session_id + '/').data['report'], report)

    def test_sentence_builder_loads_real_prompts_and_saves_the_selected_word(self):
        prompt_url = '/api/v1/sentence-builder/prompt/'
        first = self.client.get(prompt_url)
        self.assertEqual(first.data['target_word'], self.word.word)
        self.assertFalse(SentenceBuilderPromptModel.objects.exists())
        other_word = WordBankItem.objects.create(word='develop')
        next_prompt = self.client.get(prompt_url, {'after_word_id': first.data['word_id']})
        self.assertEqual(next_prompt.data['word_id'], str(other_word.pk))
        SentenceBuilderPromptModel.objects.create(
            id='arrive-passive', word_item=self.word, prompt_instructions='Use a relative clause.',
        )
        self.assertEqual(self.client.get(prompt_url).data['prompt_instructions'], 'Use a relative clause.')
        self.assertEqual(self.client.get(prompt_url, {'after_word_id': 'bad'}).status_code, 400)

        response = self.client.post('/api/v1/chatgpt-practice/sentence-builder/sessions/', {
            'word_id': str(self.word.pk),
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        session_id = response.data['session_id']
        self.assertIn(session_id, response.data['launch_prompt'])
        session = run_action(self.user.pk, 'get_practice_session', {'session_id': session_id})
        self.assertIn('Use a relative clause.', session['prompt'])
        self.assertIn('submit_practice_report', session['prompt'])
        with self.assertRaisesMessage(ValueError, 'not found'):
            run_action(self.other.pk, 'get_practice_session', {'session_id': session_id})

        report = self.report()
        report['session_id'] = session_id
        arguments = {'session_id': session_id, 'report': report}
        with self.assertRaisesMessage(ValueError, 'Report only the target word'):
            run_action(self.user.pk, 'submit_practice_report', arguments)
        report['items'] = report['items'][:1]
        saved = run_action(self.user.pk, 'submit_practice_report', arguments)
        self.assertEqual(saved['result'], 'imported')
        self.assertEqual(run_action(self.user.pk, 'submit_practice_report', arguments)['result'], 'duplicate')
        self.assertEqual(self.client.get(BASE + session_id + '/').data['report'], saved['report'])

        started = run_action(self.user.pk, 'start_sentence_builder', {'word_id': str(other_word.pk)})
        self.assertEqual(started['content'][0]['sentence_builder']['target_word'], other_word.word)

    @patch('django_app.shared.ai.client.AIEngineClient.evaluate_free_sentence')
    def test_free_sentence_checks_grammar_and_finds_whole_word_bank_entries(self, evaluate):
        WordBankItem.objects.create(word='early bird')
        WordBankItem.objects.create(word='bird')
        WordBankItem.objects.create(word='rival')
        evaluate.return_value = {
            'is_correct': True, 'feedback': 'Good sentence.',
            'corrections': [], 'band_8_expressions': [],
        }
        sentence = 'An EARLY bird saw the arrival.'
        path = '/api/v1/sentence-builder/free-check/'
        response = self.client.post(path, {'sentence': sentence}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['evaluation']['feedback'], 'Good sentence.')
        self.assertEqual([item['word'] for item in response.data['word_bank_matches']], ['early bird', 'bird'])
        self.assertEqual(run_action(self.user.pk, 'check_free_sentence', {'sentence': sentence}), response.data)
        self.assertEqual(self.client.post(path, {'sentence': '  '}, format='json').status_code, 400)
        self.client.force_authenticate(user=None)
        self.assertIn(self.client.post(path, {'sentence': sentence}, format='json').status_code, (401, 403))
        self.assertEqual(evaluate.call_count, 2)

    def test_combined_sentence_builder_session_accepts_all_selected_words(self):
        path = '/api/v1/chatgpt-practice/sentence-builder/sessions/'
        response = self.client.post(path, {
            'selected_words': ['Arrive', 'on time', 'ARRIVE'],
        }, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        session_id = response.data['session_id']
        session = run_action(self.user.pk, 'get_practice_session', {'session_id': session_id})
        self.assertEqual(
            [(item['label'], item['content_id']) for item in session['content']],
            [('arrive', str(self.word.pk)), ('on time', None)],
        )
        self.assertIn('evaluate each target word individually', session['prompt'])
        report = {'schema_version': 1, 'session_id': session_id, 'items': [
            {'kind': 'vocabulary', 'content_id': item['content_id'], 'label': item['label'],
             'status': 'learning', 'usages': [{'original_text': 'I arrive on time.', 'is_correct': True}]}
            for item in session['content']
        ]}
        result = run_action(self.user.pk, 'submit_practice_report', {'session_id': session_id, 'report': report})
        self.assertEqual(result['result'], 'imported')
        self.assertEqual(len(result['report']['items']), 2)

        history = self.client.get(path).data
        self.assertEqual(history['count'], 1)
        self.assertEqual(history['results'][0]['session_id'], session_id)
        self.assertEqual(history['results'][0]['words'], ['arrive', 'on time'])
        self.assertEqual(history['results'][0]['items'], result['report']['items'])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(path).data['count'], 0)

    def test_vocabulary_history_pages_saved_sentences_for_one_word_and_learner(self):
        older = self.report()
        older['items'][0].update(content_id=None, label='ARRIVE')
        self.assertEqual(self.client.post(self.url, older, format='json').status_code, 200)

        session = self.client.post('/api/v1/chatgpt-practice/sentence-builder/sessions/', {
            'selected_words': ['arrive', 'on time'],
        }, format='json')
        self.assertEqual(session.status_code, 201, session.data)
        session_id = session.data['session_id']
        report = self.report()
        report['session_id'] = session_id
        report['items'] = [report['items'][0], {
            'kind': 'vocabulary', 'label': 'on time', 'status': 'learning',
            'usages': [{'original_text': 'I prefer to be on time.', 'is_correct': True}],
        }]
        run_action(self.user.pk, 'submit_practice_report', {'session_id': session_id, 'report': report})

        path = f'/api/v1/chatgpt-practice/vocabulary/{self.word.pk}/history/'
        first_page = self.client.get(path, {'limit': 1})
        self.assertEqual(first_page.status_code, 200, first_page.data)
        self.assertEqual(first_page.data['count'], 2)
        first, = first_page.data['results']
        self.assertEqual(first['session_id'], session_id)
        self.assertEqual(first['words'], ['arrive'])
        self.assertEqual([item['label'] for item in first['items']], ['arrive'])
        self.assertEqual(first['items'][0]['usages'][0]['original_text'], 'I arrive early.')

        second, = self.client.get(path, {'limit': 1, 'offset': 1}).data['results']
        self.assertEqual(second['session_id'], self.session_id)
        self.assertEqual([item['label'] for item in second['items']], ['ARRIVE'])
        empty_word = WordBankItem.objects.create(word='depart')
        for word in (self.word, empty_word):
            VocabularyMastery.objects.get_or_create(user=self.user, word_item=word)
        due_url = '/api/v1/wordbank/due/'
        cards = {card['word']: card['sentence_history'] for card in self.client.get(due_url).data}
        self.assertEqual(cards['arrive'], {'count': 2, 'results': [first, second]})
        self.assertEqual(cards['depart'], {'count': 0, 'results': []})

        VocabularyMastery.objects.create(user=self.other, word_item=self.word)
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(path).data, {'count': 0, 'results': []})
        self.assertEqual(self.client.get(due_url).data[0]['sentence_history'], {'count': 0, 'results': []})

    def test_grammar_history_is_scoped_to_the_requested_lesson_and_learner(self):
        self.assertEqual(self.client.post(self.url, self.report(), format='json').status_code, 200)
        path = f'/api/v1/chatgpt-practice/grammar/{self.topic.pk}/history/'
        history = self.client.get(path).data
        self.assertEqual(history['count'], 1)
        self.assertEqual(history['status'], 'learning')
        self.assertEqual(history['progress_percent'], 0)
        self.assertEqual(history['results'][0]['session_id'], self.session_id)
        self.assertEqual(history['results'][0]['items'], [self.report()['items'][1]])
        self.client.force_authenticate(self.other)
        self.assertEqual(self.client.get(path).data['count'], 0)

    def test_grammar_history_includes_older_sessions_reported_under_another_lesson(self):
        other_topic = GrammarTopicModel.objects.create(id='there-is-are', title='There is / There are')
        item = {
            'kind': 'grammar', 'content_id': other_topic.pk, 'label': other_topic.title,
            'status': 'learning',
            'usages': [{'original_text': 'There are two books.', 'is_correct': True,
                        'corrected_text': '', 'explanation': ''}],
        }
        self.assertEqual(self.client.post(self.url, {
            'schema_version': 1, 'session_id': self.session_id, 'items': [item],
        }, format='json').status_code, 200)

        selected = self.client.get(f'/api/v1/chatgpt-practice/grammar/{self.topic.pk}/history/').data
        self.assertEqual(selected['results'][0]['session_id'], self.session_id)
        self.assertEqual(selected['results'][0]['items'], [])
        self.assertEqual(selected['progress_percent'], 0)

        reported = self.client.get(f'/api/v1/chatgpt-practice/grammar/{other_topic.pk}/history/').data
        self.assertEqual(reported['results'][0]['session_id'], self.session_id)
        self.assertEqual(reported['results'][0]['items'], [item])
        self.assertEqual(reported['progress_percent'], 10)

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
