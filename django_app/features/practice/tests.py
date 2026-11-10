from django.test import TestCase
from rest_framework.test import APIClient
from rest_framework import status


class PracticeContentApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_list_practice_content_collection(self):
        response = self.client.get('/api/v1/practice/content')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn('items', response.data)
        self.assertIn('count', response.data)
        self.assertGreaterEqual(response.data['count'], 20)

    def test_filter_practice_content_by_module(self):
        response = self.client.get('/api/v1/practice/content?module=speaking')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for item in response.data['items']:
            self.assertEqual(item['module'], 'speaking')

    def test_filter_practice_content_by_difficulty(self):
        response = self.client.get('/api/v1/practice/content?difficulty=band_7_plus')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        for item in response.data['items']:
            self.assertEqual(item['difficulty'], 'band_7_plus')

    def test_create_and_delete_practice_content(self):
        payload = {
            'title': 'Automated Test Cue Card',
            'module': 'speaking',
            'difficulty': 'hard',
            'question_prompt': 'Describe a modern technological breakthrough.',
            'sample_answer': 'Quantum computing and generative foundation models.'
        }
        create_resp = self.client.post('/api/v1/practice/content', payload, format='json')
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        item_id = create_resp.data['id']
        self.assertEqual(create_resp.data['title'], payload['title'])

        # Fetch detail
        detail_resp = self.client.get(f'/api/v1/practice/content/{item_id}')
        self.assertEqual(detail_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_resp.data['id'], item_id)

        # Delete
        del_resp = self.client.delete(f'/api/v1/practice/content/{item_id}')
        self.assertEqual(del_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(del_resp.data['status'], 'deleted')
