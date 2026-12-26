import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.listening.models import PodcastLessonModel
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.speaking.models import SpeakingPromptModel
from django_app.features.writing.models import WritingPromptModel
from django_app.shared.graph import get_graph_client, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-content-test-secret')
class GraphContentModelViewSetTests(APITestCase):
    def setUp(self):
        if not get_graph_client().enabled:
            self.skipTest('NEO4J_URI is not configured')

        self.suffix = uuid.uuid4().hex[:12]
        self.admin_id = uuid.uuid4()
        self.headers = {
            'HTTP_X_USER_ID': str(self.admin_id),
            'HTTP_X_USER_ROLE': 'admin',
            'HTTP_X_USER_EMAIL': f'graph-content-{self.suffix}@example.invalid',
            'HTTP_X_GATEWAY_SECRET': 'graph-content-test-secret',
        }
        self.addCleanup(lambda: User.objects.filter(pk=self.admin_id).delete())
        self.reading_id = 'neo4j-reading-' + self.suffix
        self.podcast_id = 'neo4j-podcast-' + self.suffix
        self.writing_id = 'neo4j-writing-' + self.suffix
        self.speaking_id = 'neo4j-speaking-' + self.suffix
        self.keys = [
            row_key('django_app_readinglessonmodel', [self.reading_id]),
            row_key('django_app_podcastlessonmodel', [self.podcast_id]),
            row_key('django_app_writingpromptmodel', [self.writing_id]),
            row_key('django_app_speakingpromptmodel', [self.speaking_id]),
        ]
        self.addCleanup(self._cleanup_graph)

    def _cleanup_graph(self):
        get_graph_client().query(
            'MATCH (n:Row) WHERE n._key IN $keys DETACH DELETE n',
            {'keys': self.keys},
        )

    def test_reading_and_listening_crud_uses_graph(self):
        reading_payload = {
            'id': self.reading_id,
            'title': 'Graph Reading Lesson',
            'passage_text': 'A short passage for the graph path.',
            'questions_data': [{'question': 'What is tested?', 'answer': 'Neo4j'}],
            'target_word_ids': ['word-1'],
        }
        created = self.client.post('/api/v1/reading/', reading_payload, format='json', **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['id'], self.reading_id)
        self.assertEqual(created.data['questions_data'], reading_payload['questions_data'])
        self.assertFalse(ReadingLessonModel.objects.filter(pk=self.reading_id).exists())

        listed = self.client.get('/api/v1/reading/', **self.headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertIn(self.reading_id, [item['id'] for item in listed.data['results']])
        detail = self.client.get(f'/api/v1/reading/{self.reading_id}/', **self.headers)
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data['title'], 'Graph Reading Lesson')

        patched = self.client.patch(
            f'/api/v1/reading/{self.reading_id}/',
            {'title': 'Graph Reading Updated'},
            format='json',
            **self.headers,
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['title'], 'Graph Reading Updated')
        stored = GraphRepository(ReadingLessonModel).get_by_pk(self.reading_id)
        self.assertEqual(stored.title, 'Graph Reading Updated')
        self.assertEqual(stored.questions_data, reading_payload['questions_data'])

        deleted = self.client.delete(f'/api/v1/reading/{self.reading_id}/', **self.headers)
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(
            self.client.get(f'/api/v1/reading/{self.reading_id}/', **self.headers).status_code, 404
        )

        podcast_payload = {
            'id': self.podcast_id,
            'title': 'Graph Podcast',
            'audio_url': 'https://example.invalid/audio.mp3',
            'transcript_segments': [{'start': 0.0, 'end': 2.5, 'text': 'Hello'}],
        }
        created = self.client.post('/api/v1/podcast/', podcast_payload, format='json', **self.headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['id'], self.podcast_id)
        deleted = self.client.delete(f'/api/v1/podcast/{self.podcast_id}/', **self.headers)
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(GraphRepository(PodcastLessonModel).exists(pk=self.podcast_id))

    def test_unified_content_lists_writing_and_speaking_prompts_from_graph(self):
        GraphRepository(WritingPromptModel).create(
            id=self.writing_id,
            title='Graph Writing Prompt',
            task_type='task_2',
            prompt_text='Discuss the effect of the change.',
            tags=['environment'],
        )
        GraphRepository(SpeakingPromptModel).create(
            id=self.speaking_id,
            title='Graph Speaking Prompt',
            part=2,
            prompt_text='Describe a useful skill you learned.',
            tags=['learning'],
        )

        writing = self.client.get('/api/v1/content/writing-prompts/', **self.headers)
        self.assertEqual(writing.status_code, 200, writing.data)
        self.assertIn(self.writing_id, [item['id'] for item in writing.data])
        speaking = self.client.get('/api/v1/content/speaking-prompts/', **self.headers)
        self.assertEqual(speaking.status_code, 200, speaking.data)
        self.assertIn(self.speaking_id, [item['id'] for item in speaking.data])
        self.assertEqual(WritingPromptModel.objects.filter(pk=self.writing_id).count(), 0)
