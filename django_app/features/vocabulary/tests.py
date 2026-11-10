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
