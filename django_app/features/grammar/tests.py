from django.test import TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework import status
from django_app.features.identity.models import User
from django_app.features.grammar.models import GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory


class GrammarFeatureTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(
            username='grammartest',
            email='grammartest@example.com',
            password='password123'
        )
        self.client.force_authenticate(user=self.user)

        self.topic = GrammarTopicModel.objects.create(
            id='g_articles_test',
            title='English Articles: A, An, The & Zero Article',
            description='Master usage of articles.',
            category='Determiners & Nouns',
            cefr_level='B1',
            order_index=1,
            prerequisite_ids=[],
            icon_name='menu_book',
            markdown_content='# 📚 Master English Articles\n\n> [!IMPORTANT] Phonetic Rule\n> Sound, not spelling!\n\n| Sound | Article |\n| :--- | :--- |\n| Consonant | `a` |',
            rules_data=[
                {
                    'id': 'rule_1',
                    'title': 'Sound vs Spelling',
                    'summary': 'Initial sound governs the article.',
                    'detailed_explanation': '> [!IMPORTANT]\n> Use `a` before consonant sounds.',
                    'examples': ['a university', 'an hour'],
                    'common_pitfalls': ['an university'],
                    'tip': 'Pronounce before choosing.'
                }
            ],
            exercises_data=[
                {
                    'id': 'ex_1',
                    'prompt': 'Choose the right option',
                    'sentence_with_blank': 'She is _____ honest worker.',
                    'options': ['a', 'an', 'the'],
                    'correct_answer': 'an',
                    'explanation': '> [!IMPORTANT] Silent H\n> Honest begins with a vowel sound.'
                }
            ]
        )

    def test_get_grammar_topics(self):
        response = self.client.get('/api/v1/grammar/topics/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = {topic['id']: topic for topic in response.data.get('results', response.data)}
        self.assertIn(self.topic.id, results)
        item = results[self.topic.id]
        self.assertIn('markdown_content', item)
        self.assertIn('rules', item)
        self.assertIn('exercises', item)
        self.assertEqual(item['category'], 'Determiners & Nouns')
        self.assertNotIn('read_time', item)

    def test_get_grammar_articles(self):
        response = self.client.get('/api/v1/grammar/topics/articles/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'success')
        articles = {article['id']: article for article in response.data['articles']}
        self.assertIn(self.topic.id, articles)
        art = articles[self.topic.id]
        self.assertIn('markdown_content', art)
        self.assertTrue(art['markdown_content'].startswith('# 📚'))
        self.assertTrue(len(art['quiz_questions']) == 1)
        self.assertEqual(art['quiz_questions'][0]['correct_answer'], 'an')

    def test_evaluate_sentence_error(self):
        response = self.client.post('/api/v1/grammar/evaluate/', {
            'user_sentence': "She don't like playing tennis."
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data.get('data', response.data)
        self.assertFalse(data['is_correct'])
        self.assertEqual(data['error_type'], 'Subject-Verb Agreement')
        self.assertIn("She doesn't like playing tennis.", data['corrected_sentence'])
        self.assertIn('> [!IMPORTANT]', data['explanation'])
        self.assertIn('[badge:success:Required]', data['explanation'])

        # Verify mistake was logged
        mistake = GrammarMistakeHistory.objects.filter(user=self.user).first()
        self.assertIsNotNone(mistake)
        self.assertEqual(mistake.category, 'Subject-Verb Agreement')

    def test_evaluate_sentence_phonetic_article_error(self):
        response = self.client.post('/api/v1/grammar/evaluate/', {
            'user_sentence': 'He studies at an university in Europe.'
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data.get('data', response.data)
        self.assertFalse(data['is_correct'])
        self.assertEqual(data['error_type'], 'Article Usage')
        self.assertIn('> [!IMPORTANT] Phonetic Rule: Sound, Not Spelling!', data['explanation'])

    def test_evaluate_sentence_clean(self):
        response = self.client.post('/api/v1/grammar/evaluate/', {
            'user_sentence': 'The government allocated substantial funds to renewable energy.'
        })
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data.get('data', response.data)
        self.assertTrue(data['is_correct'])
        self.assertEqual(data['score'], 100)
        self.assertIn('> [!TIP]', data['explanation'])

    def test_submit_exercise(self):
        response = self.client.post('/api/v1/grammar/exercise/submit/', {
            'topic_id': 'g_articles_test',
            'answers': {'ex_1': 'an'}
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['score_percentage'], 100.0)
        self.assertEqual(response.data['correct_count'], 1)

        progress = UserGrammarTopicProgress.objects.filter(user=self.user, topic=self.topic).first()
        self.assertIsNotNone(progress)
        self.assertTrue(progress.mastery_percentage > 0)

    def test_legacy_quiz_ids_and_retry_update_progress_once(self):
        exercise = {key: value for key, value in self.topic.exercises_data[0].items() if key != 'id'}
        self.topic.exercises_data = [exercise, {**exercise, 'sentence_with_blank': 'It was _____ hour ago.'}]
        self.topic.save(update_fields=['exercises_data'])
        detail = self.client.get(f'/api/v1/grammar/topics/{self.topic.pk}/').data
        first, second = [item['id'] for item in detail['exercises']]
        self.assertNotEqual(first, second)

        payload = {'topic_id': self.topic.pk, 'answers': {first: 'an', second: 'a'}}
        route = '/api/v1/grammar/exercise/submit/'
        headers = {'HTTP_IDEMPOTENCY_KEY': 'ad2a59b9-a4c0-4562-9d65-90c226d89ba5'}
        first_response = self.client.post(route, payload, format='json', **headers)
        self.assertEqual(first_response.status_code, 200, first_response.data)
        self.assertEqual(first_response.data['score_percentage'], 50)
        self.assertEqual(self.client.post(route, payload, format='json', **headers).status_code, 200)
        self.assertEqual(GrammarMistakeHistory.objects.get(user=self.user).occurrence_count, 1)
        self.assertEqual(UserGrammarTopicProgress.objects.get(user=self.user, topic=self.topic).mastery_percentage, 30)

    @override_settings(GATEWAY_SECRET='test-gateway-secret')
    def test_crud_grammar_topic(self):
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_X_GATEWAY_SECRET='test-gateway-secret',
                                HTTP_X_USER_ID=str(self.user.pk), HTTP_X_USER_ROLES='admin')
        # Create
        create_resp = self.client.post('/api/v1/grammar/topics/', {
            'title': 'Inversion Structures',
            'category': 'Complex Sentences',
            'cefr_level': 'C1',
            'markdown_content': '# Inversion Rules\n\nRarely had he seen such precision.'
        }, format='json')
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        new_id = create_resp.data['id']

        # Read
        get_resp = self.client.get(f'/api/v1/grammar/topics/{new_id}/')
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data['title'], 'Inversion Structures')
        self.assertNotIn('read_time', get_resp.data)

        # Update
        patch_resp = self.client.patch(f'/api/v1/grammar/topics/{new_id}/', {
            'title': 'Advanced Inversion Structures'
        }, format='json')
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_resp.data['title'], 'Advanced Inversion Structures')

        # Delete
        del_resp = self.client.delete(f'/api/v1/grammar/topics/{new_id}/')
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)

    def test_seeded_vocabulary_lessons_are_available_to_learners(self):
        categories = self.client.get('/api/v1/grammar/categories/?paginate=false')
        self.assertIn('vocabulary', [category['id'] for category in categories.data])

        response = self.client.get('/api/v1/grammar/topics/?type=vocabulary&paginate=false')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual([lesson['cefr_level'] for lesson in response.data], ['A1', 'A2', 'B1', 'B2', 'C1'])
        self.assertIn('### close /kləʊz/', response.data[0]['markdown_content'])
        self.assertIn('### catch /kætʃ/', response.data[1]['markdown_content'])
        for lesson in response.data:
            with self.subTest(lesson=lesson['id']):
                self.assertEqual(lesson['type'], 'vocabulary')
                self.assertEqual(lesson['exercises'], [])
                self.assertEqual(lesson['markdown_content'].count('### '), 6)

    @override_settings(GATEWAY_SECRET='test-gateway-secret')
    def test_authored_vocabulary_lesson_appears_in_vocabulary_catalog(self):
        self.client.force_authenticate(user=None)
        self.client.credentials(HTTP_X_GATEWAY_SECRET='test-gateway-secret',
                                HTTP_X_USER_ID=str(self.user.pk), HTTP_X_USER_ROLES='admin')
        topics_url = '/api/v1/grammar/topics/'
        response = self.client.post(topics_url, {
            'title': 'Study Habits Vocabulary',
            'type': 'vocabulary',
            'cefr_level': 'B1',
            'markdown_content': '### revise\nStudy a subject again. *I revise after dinner.*',
        }, format='json')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED, response.data)
        lesson_id = response.data['id']
        lesson = self.client.get(f'{topics_url}{lesson_id}/?view=lesson')
        self.assertIn('### revise', lesson.data['markdown_content'])

        vocabulary = self.client.get(f'{topics_url}?type=vocabulary&paginate=false')
        self.assertIn(lesson_id, [item['id'] for item in vocabulary.data])
        grammar = self.client.get(f'{topics_url}?type=grammar&paginate=false')
        self.assertNotIn(lesson_id, [item['id'] for item in grammar.data])



    def test_shared_content_reads_and_write_permissions(self):
        guest = APIClient()
        for collection in ('topics', 'categories'):
            url = f'/api/v1/grammar/{collection}/'
            self.assertEqual(guest.get(url).status_code, 200)
            self.assertEqual(guest.post(url, {}, format='json').status_code, 401)
            self.assertEqual(self.client.post(url, {}, format='json').status_code, 403)
        self.assertEqual(self.client.delete(f'/api/v1/grammar/topics/{self.topic.id}/').status_code, 403)
