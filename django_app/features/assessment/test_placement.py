from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from django_app.features.identity.models import User
from .views import PLACEMENT_V1


@override_settings(PLACEMENT_V1_AUDIO_URL='https://media.example.test/placement.mp3')
class PlacementDiagnosticTests(TestCase):
    def test_served_questions_match_server_grading(self):
        client = APIClient()
        questions_url = '/api/v1/placement/questions/'
        submit_url = '/api/v1/placement/submit/'
        self.assertEqual(client.get(questions_url).status_code, 401)
        client.force_authenticate(User.objects.create_user(username='placement', email='placement@example.test'))
        questions = client.get(questions_url).data
        self.assertEqual([item['id'] for item in questions], [item[0] for item in PLACEMENT_V1])
        self.assertTrue(all('correct_option_index' not in item for item in questions))
        self.assertTrue(all(item.get('audio_url') for item in questions if item['section'] == 'listening'))
        invalid = client.post(submit_url, {'user_answers': {questions[0]['id']: 99}}, format='json')
        self.assertEqual(invalid.status_code, 400)
        answers = {qid: correct for qid, _, _, _, correct, _ in PLACEMENT_V1}
        response = client.post(submit_url, {'user_answers': answers}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['overall_band'], 9)
        self.assertEqual(response.data['accuracy_percentage'], 100)


    @override_settings(PLACEMENT_V1_AUDIO_URL='')
    def test_unconfigured_audio_is_excluded_from_the_diagnostic(self):
        client = APIClient()
        client.force_authenticate(User.objects.create_user(username='placement-lite', email='lite@example.test'))
        questions = client.get('/api/v1/placement/questions/').data
        self.assertEqual(len(questions), 6)
        self.assertNotIn('listening', {item['section'] for item in questions})
        answers = {qid: correct for qid, skill, _, _, correct, _ in PLACEMENT_V1 if skill != 'listening'}
        response = client.post('/api/v1/placement/submit/', {'user_answers': answers}, format='json')
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['overall_band'], 9)
        self.assertNotIn('Listening', response.data['section_scores'])
