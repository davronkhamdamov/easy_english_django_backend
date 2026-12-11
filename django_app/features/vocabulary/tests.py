from django.test import TestCase
from rest_framework.test import APIRequestFactory, force_authenticate
from django_app.features.identity.models import User
from .models import WordBankItem, VocabularyMastery
from .views import WordBankViewSet


class WordBankViewSetTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()
        self.user = User.objects.create_user(
            username='student_wb',
            email='student_wb@easyenglish.uz',
            password='password123'
        )

    def test_post_create_wordbank_item(self):
        view = WordBankViewSet.as_view({'post': 'create'})
        payload = {
            'id': 'wb_1730000000000',
            'word': 'resilient',
            'phonetic': '/rɪˈzɪl.jənt/',
            'cefr_level': 'B2',
            'definition': 'Able to quickly return to a previous good condition.',
            'example': 'She is resilient and usually bounces back quickly.',
            'collocations': ['resilient economy'],
            'synonyms': ['tough', 'adaptable'],
            'antonyms': ['fragile'],
            'grammatical_forms': ['adjective']
        }
        request = self.factory.post('/api/v1/wordbank/', payload, format='json')
        force_authenticate(request, user=self.user)

        response = view(request)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['word'], 'resilient')
        self.assertEqual(response.data['definition'], 'Able to quickly return to a previous good condition.')
        self.assertEqual(response.data['example'], 'She is resilient and usually bounces back quickly.')
        self.assertEqual(response.data['cefr_level'], 'B2')
        self.assertIn('id', response.data)

        # Check DB
        self.assertTrue(WordBankItem.objects.filter(word='resilient').exists())
        self.assertTrue(VocabularyMastery.objects.filter(user=self.user, word_item__word='resilient').exists())

    def test_get_due_cards(self):
        item = WordBankItem.objects.create(
            word='ubiquitous',
            cefr_level='C1',
            meanings=[{'definition': 'Present everywhere.', 'part_of_speech': 'adj'}]
        )
        VocabularyMastery.objects.create(
            user=self.user,
            word_item=item,
            mastery_level=1
        )
        view = WordBankViewSet.as_view({'get': 'due'})
        request = self.factory.get('/api/v1/wordbank/due/')
        force_authenticate(request, user=self.user)

        response = view(request)
        self.assertEqual(response.status_code, 200)
        self.assertGreaterEqual(len(response.data), 1)

    def test_post_review_word(self):
        item = WordBankItem.objects.create(
            word='ephemeral',
            cefr_level='C2',
            meanings=[{'definition': 'Lasting for a very short time.', 'part_of_speech': 'adj'}]
        )
        VocabularyMastery.objects.create(user=self.user, word_item=item)
        view = WordBankViewSet.as_view({'post': 'review'})
        request = self.factory.post(f'/api/v1/wordbank/{item.id}/review/', {'rating': 'good'}, format='json')
        force_authenticate(request, user=self.user)

        response = view(request, pk=str(item.id))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['word'], 'ephemeral')
        self.assertIn('mastery_level', response.data)

    def test_delete_wordbank_item(self):
        item = WordBankItem.objects.create(
            word='obsolete',
            cefr_level='B2'
        )
        VocabularyMastery.objects.create(
            user=self.user,
            word_item=item
        )
        view = WordBankViewSet.as_view({'delete': 'destroy'})
        request = self.factory.delete(f'/api/v1/wordbank/{item.id}/')
        force_authenticate(request, user=self.user)

        response = view(request, pk=str(item.id))
        self.assertEqual(response.status_code, 204)
        self.assertFalse(VocabularyMastery.objects.filter(user=self.user, word_item=item).exists())

    def request_action(self, action, method='get', data=None, pk=None, **headers):
        request = getattr(self.factory, method)('/api/v1/wordbank/', data, format='json', **headers)
        force_authenticate(request, user=self.user)
        return WordBankViewSet.as_view({method: action})(request, **({'pk': str(pk)} if pk else {}))

    def test_list_contains_only_saved_words_and_metadata(self):
        mine = WordBankItem.objects.create(word='mine')
        WordBankItem.objects.create(word='catalog')
        other = User.objects.create_user(username='other', email='other@example.com')
        theirs = WordBankItem.objects.create(word='theirs')
        VocabularyMastery.objects.create(user=other, word_item=theirs)
        VocabularyMastery.objects.create(user=self.user, word_item=mine, repetition_count=3, interval_days=15)
        response = self.request_action('list')
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['word'], 'mine')
        self.assertEqual(response.data['results'][0]['repetition_count'], 3)
        self.assertEqual(response.data['results'][0]['interval_days'], 15)

    def test_save_is_immediately_due_and_delete_remains_deleted(self):
        saved = self.request_action('create', 'post', {'word': 'new'})
        self.assertEqual(saved.status_code, 201)
        self.assertIsNone(saved.data['last_reviewed_at'])
        due = self.request_action('due')
        self.assertEqual([row['id'] for row in due.data], [saved.data['id']])
        self.request_action('destroy', 'delete', pk=saved.data['id'])
        self.assertEqual(self.request_action('list').data['count'], 0)
        self.assertEqual(self.request_action('due').data, [])
        self.assertTrue(WordBankItem.objects.filter(pk=saved.data['id']).exists())

    def test_no_due_cards_does_not_substitute_catalog(self):
        from django.utils import timezone
        word = WordBankItem.objects.create(word='later')
        VocabularyMastery.objects.create(user=self.user, word_item=word,
            next_review_at=timezone.now() + timezone.timedelta(days=7))
        self.assertEqual(self.request_action('due').data, [])

    def test_unsaved_word_cannot_be_reviewed(self):
        word = WordBankItem.objects.create(word='unsaved')
        response = self.request_action('review', 'post', {'rating': 'good'}, pk=word.pk)
        self.assertEqual(response.status_code, 404)
        self.assertFalse(VocabularyMastery.objects.filter(user=self.user).exists())

    def test_review_retry_is_idempotent_and_progress_survives_reload(self):
        import uuid
        saved = self.request_action('create', 'post', {'word': 'persist'})
        key = str(uuid.uuid4())
        for _ in range(2):
            response = self.request_action('review', 'post', {'rating': 'good'},
                pk=saved.data['id'], HTTP_IDEMPOTENCY_KEY=key)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.data['repetition_count'], 1)
            self.assertEqual(response.data['interval_days'], 1)
        mastery = VocabularyMastery.objects.get(user=self.user)
        self.assertEqual(mastery.times_reviewed, 1)
        row = self.request_action('list').data['results'][0]
        self.assertEqual(row['repetition_count'], 1)
        self.assertEqual(row['next_review_at'], response.data['next_review_at'])
        self.assertEqual(self.request_action('due').data, [])

    def test_invalid_rating_does_not_update_progress(self):
        saved = self.request_action('create', 'post', {'word': 'valid'})
        response = self.request_action('review', 'post', {'rating': 'invalid'}, pk=saved.data['id'])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(VocabularyMastery.objects.get(user=self.user).times_reviewed, 0)

    def test_saving_existing_word_does_not_reset_progress(self):
        saved = self.request_action('create', 'post', {'word': 'repeat'})
        self.request_action('review', 'post', {'rating': 'easy'}, pk=saved.data['id'])
        repeated = self.request_action('create', 'post', {'word': 'REPEAT'})
        self.assertEqual(repeated.data['id'], saved.data['id'])
        self.assertEqual(repeated.data['interval_days'], 4)
        self.assertEqual(repeated.data['repetition_count'], 1)


    def test_personal_definitions_stay_with_the_account_that_saved_them(self):
        catalog = WordBankItem.objects.create(word='private', meanings=[{'definition': 'Catalog text'}])
        saved = self.request_action('create', 'post', {
            'id': str(catalog.pk), 'word': 'private', 'definition': 'My personal note', 'example': 'Private example',
        })
        self.assertEqual(saved.status_code, 201, saved.data)
        self.assertEqual(saved.data['definition'], 'My personal note')
        self.assertNotEqual(str(saved.data['id']), str(catalog.pk))
        catalog.refresh_from_db()
        self.assertEqual(catalog.meanings, [{'definition': 'Catalog text'}])

        self.user = User.objects.create_user(username='second-wordbank', email='second-wordbank@example.test')
        results = self.request_action('search').data
        self.assertEqual([result['definition'] for result in results], ['Catalog text'])
        self.assertEqual(self.request_action('list').data['results'], [])
        self.assertEqual(self.request_action('retrieve', pk=saved.data['id']).status_code, 404)
