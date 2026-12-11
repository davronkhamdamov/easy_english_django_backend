from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import PracticeContent


@override_settings(GATEWAY_SECRET='practice-test-secret')
class PracticeContentApiTests(TestCase):
    route = '/api/v1/practice/content'
    admin = {
        'HTTP_X_GATEWAY_SECRET': 'practice-test-secret',
        'HTTP_X_USER_ID': 'practice-admin',
        'HTTP_X_USER_ROLES': 'admin',
    }

    def setUp(self):
        self.client = APIClient()
        PracticeContent.objects.create(
            id='published', title='Speaking prompt', module='speaking',
            difficulty='band_7_plus', is_published=True,
        )
        PracticeContent.objects.create(
            id='draft', title='Reading prompt', module='reading', difficulty='hard',
        )

    def test_public_collection_filters_only_published_records(self):
        for query in ('', '?module=speaking', '?difficulty=band_7_plus'):
            with self.subTest(query=query):
                response = self.client.get(self.route + query)
                self.assertEqual(response.status_code, 200)
                self.assertEqual([item['id'] for item in response.data['items']], ['published'])
        self.assertEqual(self.client.get(self.route + '?module=reading').data['count'], 0)
        self.assertEqual(self.client.get(self.route + '/draft').status_code, 404)

    def test_admin_edits_and_publishes_by_id(self):
        payload = {
            'title': 'Automated Test Cue Card',
            'module': 'speaking',
            'difficulty': 'hard',
            'question_prompt': 'Describe a modern technological breakthrough.',
            'sample_answer': 'Quantum computing and generative foundation models.',
        }
        response = self.client.post(self.route, payload, format='json', **self.admin)
        self.assertEqual(response.status_code, 201, response.data)
        item_id = response.data['id']
        detail = f'{self.route}/{item_id}'
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.get(detail + '?include_drafts=true').status_code, 401)
        self.assertEqual(self.client.get(detail + '?include_drafts=true', **self.admin).data['id'], item_id)
        self.assertEqual(self.client.get(self.route + '?include_drafts=true', **self.admin).data['count'], 3)

        learner = {**self.admin, 'HTTP_X_USER_ID': 'practice-learner', 'HTTP_X_USER_ROLES': 'student'}
        self.assertEqual(self.client.patch(detail, {'is_published': True}, format='json', **learner).status_code, 403)
        self.assertEqual(self.client.get(detail + '?include_drafts=true', **learner).status_code, 403)

        updated = self.client.patch(
            detail, {'title': 'Edited title', 'is_published': True}, format='json', **self.admin,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        public = self.client.get(detail).data
        self.assertEqual(public['id'], item_id)
        self.assertEqual(public['title'], 'Edited title')
        self.assertEqual(public['sample_answer'], payload['sample_answer'])
        self.assertEqual(PracticeContent.objects.count(), 3)

        self.client.patch(detail, {'is_published': False}, format='json', **self.admin)
        self.assertEqual(self.client.get(detail).status_code, 404)
        self.assertEqual(self.client.delete(detail, **self.admin).status_code, 200)
        self.assertFalse(PracticeContent.objects.filter(pk=item_id).exists())
