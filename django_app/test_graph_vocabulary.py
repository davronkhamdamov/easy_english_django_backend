import os
import uuid
from unittest import skipUnless

from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory, APITestCase, force_authenticate

from django_app.features.analytics.models import LearningActivity
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.identity.models import User
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.vocabulary.models import (
    VocabularyContextAnswer,
    VocabularyEdge,
    VocabularyKnowledgeNode,
    VocabularyMastery,
    VocabularyTestCategory,
    VocabularyTestWord,
    WordBankItem,
)
from django_app.features.vocabulary.views import VocabularyKnowledgeGraphViewSet
from django_app.shared.graph import get_graph_client, graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-vocab-test-secret')
class GraphVocabularyTestBase(APITestCase):
    gateway_secret = 'graph-vocab-test-secret'

    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.client = APIClient()
        self.factory = APIRequestFactory()
        self.suffix = uuid.uuid4().hex[:10]
        self.prefix = f'neo4j_vocab_{self.suffix}'
        self.student_id = uuid.uuid4()
        self.admin_id = uuid.uuid4()
        self.other_id = uuid.uuid4()
        self.tracked_user_ids = {self.student_id, self.admin_id, self.other_id}
        self.student_headers = self._headers(self.student_id, 'student', 'student')
        self.admin_headers = self._headers(self.admin_id, 'admin', 'admin')
        self.other_headers = self._headers(self.other_id, 'student', 'other')
        self.addCleanup(self._cleanup)

    def _headers(self, user_id, role, label):
        return {
            'HTTP_X_USER_ID': str(user_id),
            'HTTP_X_USER_EMAIL': f'{self.prefix}_{label}@example.invalid',
            'HTTP_X_USER_ROLE': role,
            'HTTP_X_GATEWAY_SECRET': self.gateway_secret,
        }

    def _word(self, label):
        return f'{self.prefix}_{label}'

    def _graph_user(self, user_id=None, label='graph'):
        user_id = user_id or self.student_id
        return GraphRepository(User).create(
            id=user_id,
            username=f'{self.prefix}_{label}',
            email=f'{self.prefix}_{label}@example.invalid',
            password='test-only',
        )

    def _word_payload(self, word, definition='A short definition.', example='A short example.'):
        return {
            'word': word,
            'phonetic': '/test/',
            'cefr_level': 'B2',
            'definition': definition,
            'example': example,
            'collocations': ['test collocation'],
            'synonyms': ['test synonym'],
            'antonyms': ['test antonym'],
            'grammatical_forms': ['noun'],
        }

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_ids = [str(user_id) for user_id in self.tracked_user_ids]
        prefix = self.prefix
        params = {'prefix': prefix, 'user_ids': user_ids}

        word_rows = client.query(
            'MATCH (w:Row:T_django_app_wordbankitem) '
            'WHERE w.word STARTS WITH $prefix OR w.owner_id IN $user_ids '
            'RETURN w.id AS id',
            params,
        )
        word_ids = [row['id'] for row in word_rows]

        node_rows = client.query(
            'MATCH (n:Row:T_django_app_vocabularyknowledgenode) '
            'WHERE n.word_item_id IN $word_ids RETURN n.id AS id',
            {'word_ids': word_ids},
        )
        node_ids = [row['id'] for row in node_rows]

        category_rows = client.query(
            'MATCH (c:Row:T_django_app_vocabularytestcategory) '
            'WHERE c.title STARTS WITH $prefix RETURN c.id AS id',
            params,
        )
        category_ids = [row['id'] for row in category_rows]

        quiz_word_rows = client.query(
            'MATCH (w:Row:T_django_app_vocabularytestword) '
            'WHERE w.word STARTS WITH $prefix OR w.category_id IN $category_ids '
            'RETURN w.id AS id',
            {'prefix': prefix, 'category_ids': category_ids},
        )
        quiz_word_ids = [row['id'] for row in quiz_word_rows]

        prompt_rows = client.query(
            'MATCH (p:Row:T_django_app_sentencebuilderpromptmodel) '
            'WHERE p.word_item_id IN $word_ids OR p.id STARTS WITH $prefix '
            'RETURN p.id AS id',
            {'word_ids': word_ids, 'prefix': prefix},
        )
        prompt_ids = [row['id'] for row in prompt_rows]

        reading_rows = client.query(
            'MATCH (r:Row:T_django_app_readinglessonmodel) '
            'WHERE r.id STARTS WITH $prefix RETURN r.id AS id',
            params,
        )
        reading_ids = [row['id'] for row in reading_rows]

        podcast_rows = client.query(
            'MATCH (p:Row:T_django_app_podcastlessonmodel) '
            'WHERE p.id STARTS WITH $prefix RETURN p.id AS id',
            params,
        )
        podcast_ids = [row['id'] for row in podcast_rows]

        for query in (
            (
                'MATCH (e:Row:T_django_app_vocabularyedge) '
                'WHERE e.source_node_id IN $node_ids OR e.target_node_id IN $node_ids '
                'DETACH DELETE e',
                {'node_ids': node_ids},
            ),
            (
                'MATCH (t:Row:T_django_app_vocabularyknowledgenode_reading_lessons) '
                'WHERE t.vocabularyknowledgenode_id IN $node_ids '
                'OR t.readinglessonmodel_id IN $reading_ids DETACH DELETE t',
                {'node_ids': node_ids, 'reading_ids': reading_ids},
            ),
            (
                'MATCH (t:Row:T_django_app_vocabularyknowledgenode_listening_lessons) '
                'WHERE t.vocabularyknowledgenode_id IN $node_ids '
                'OR t.podcastlessonmodel_id IN $podcast_ids DETACH DELETE t',
                {'node_ids': node_ids, 'podcast_ids': podcast_ids},
            ),
            (
                'MATCH (t:Row:T_django_app_vocabularyknowledgenode_sentence_builder_prompts) '
                'WHERE t.vocabularyknowledgenode_id IN $node_ids '
                'OR t.sentencebuilderpromptmodel_id IN $prompt_ids DETACH DELETE t',
                {'node_ids': node_ids, 'prompt_ids': prompt_ids},
            ),
            (
                'MATCH (n:Row:T_django_app_vocabularyknowledgenode) '
                'WHERE n.id IN $node_ids DETACH DELETE n',
                {'node_ids': node_ids},
            ),
            (
                'MATCH (m:Row:T_django_app_vocabularymastery) '
                'WHERE m.user_id IN $user_ids OR m.word_item_id IN $word_ids DETACH DELETE m',
                {'user_ids': user_ids, 'word_ids': word_ids},
            ),
            (
                'MATCH (a:Row:T_django_app_learningactivity) '
                'WHERE a.user_id IN $user_ids DETACH DELETE a',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (s:Row:T_django_app_chatgptpracticesession) '
                'WHERE s.user_id IN $user_ids DETACH DELETE s',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (a:Row:T_django_app_vocabularycontextanswer) '
                'WHERE a.user_id IN $user_ids DETACH DELETE a',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (p:Row:T_django_app_sentencebuilderpromptmodel) '
                'WHERE p.id IN $prompt_ids DETACH DELETE p',
                {'prompt_ids': prompt_ids},
            ),
            (
                'MATCH (r:Row:T_django_app_readinglessonmodel) '
                'WHERE r.id IN $reading_ids DETACH DELETE r',
                {'reading_ids': reading_ids},
            ),
            (
                'MATCH (p:Row:T_django_app_podcastlessonmodel) '
                'WHERE p.id IN $podcast_ids DETACH DELETE p',
                {'podcast_ids': podcast_ids},
            ),
            (
                'MATCH (w:Row:T_django_app_vocabularytestword) '
                'WHERE w.id IN $quiz_word_ids DETACH DELETE w',
                {'quiz_word_ids': quiz_word_ids},
            ),
            (
                'MATCH (c:Row:T_django_app_vocabularytestcategory) '
                'WHERE c.id IN $category_ids DETACH DELETE c',
                {'category_ids': category_ids},
            ),
            (
                'MATCH (w:Row:T_django_app_wordbankitem) '
                'WHERE w.id IN $word_ids DETACH DELETE w',
                {'word_ids': word_ids},
            ),
            (
                'MATCH (g:Row:T_django_app_grammartopicmodel) '
                'WHERE g.id STARTS WITH $prefix DETACH DELETE g',
                params,
            ),
            (
                'MATCH (p:Row:T_django_app_studentprofile) '
                'WHERE p.user_id IN $user_ids DETACH DELETE p',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (u:Row:T_django_app_user) '
                'WHERE u.id IN $user_ids OR u.username STARTS WITH $prefix '
                'OR u.email STARTS WITH $prefix DETACH DELETE u',
                params,
            ),
            (
                'MATCH (s:Sequence) WHERE s.table IN $tables DELETE s',
                {
                    'tables': [
                        'django_app_vocabularymastery',
                        'django_app_vocabularycontextanswer',
                        'django_app_studentprofile',
                        'django_app_vocabularyknowledgenode_reading_lessons',
                        'django_app_vocabularyknowledgenode_listening_lessons',
                        'django_app_vocabularyknowledgenode_sentence_builder_prompts',
                    ],
                },
            ),
        ):
            client.query(query[0], query[1])


class GraphWordBankTests(GraphVocabularyTestBase):
    def test_personal_word_lifecycle_due_review_search_and_delete(self):
        word_text = self._word('resilient')
        payload = self._word_payload(
            word_text,
            definition='Able to quickly return to a previous good condition.',
            example='She is resilient and usually bounces back quickly.',
        )
        created = self.client.post('/api/v1/wordbank/', payload, format='json', **self.student_headers)
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.data['word'], word_text)
        self.assertEqual(created.data['definition'], payload['definition'])
        self.assertEqual(created.data['example'], payload['example'])
        self.assertEqual(created.data['cefr_level'], 'B2')
        self.assertIsNone(created.data['last_reviewed_at'])
        self.assertEqual(created.data['repetition_count'], 0)
        item_id = created.data['id']
        stored = GraphRepository(WordBankItem).get_by_pk(item_id)
        self.assertEqual(stored.word, word_text)
        self.assertEqual(str(stored.owner_id), str(self.student_id))
        self.assertEqual(WordBankItem.objects.count(), 0)
        self.assertEqual(VocabularyMastery.objects.count(), 0)

        repeated = self.client.post(
            '/api/v1/wordbank/',
            {
                'word': word_text.upper(),
                'definition': 'A second meaning.',
                'example': 'A second example.',
            },
            format='json',
            **self.student_headers,
        )
        self.assertEqual(repeated.status_code, 201, repeated.data)
        self.assertEqual(repeated.data['id'], item_id)
        refreshed = GraphRepository(WordBankItem).get_by_pk(item_id)
        self.assertEqual(len(refreshed.meanings), 2)
        self.assertEqual(len(refreshed.examples), 2)

        listed = self.client.get('/api/v1/wordbank/', **self.student_headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data['count'], 1)
        self.assertEqual(listed.data['results'][0]['id'], item_id)
        self.assertEqual(listed.data['results'][0]['word'], word_text)
        self.assertEqual(listed.data['results'][0]['repetition_count'], 0)

        search = self.client.get(
            '/api/v1/wordbank/search/', {'q': word_text, 'cefr': 'b2'}, **self.student_headers,
        )
        self.assertEqual(search.status_code, 200, search.data)
        self.assertEqual([row['id'] for row in search.data], [item_id])

        due = self.client.get('/api/v1/wordbank/due/', **self.student_headers)
        self.assertEqual(due.status_code, 200, due.data)
        self.assertEqual([row['id'] for row in due.data], [item_id])
        self.assertEqual(due.data[0]['sentence_history'], {'count': 0, 'results': []})

        key = str(uuid.uuid4())
        reviewed = self.client.post(
            f'/api/v1/wordbank/{item_id}/review/',
            {'rating': 'good', 'time_spent_seconds': 30},
            format='json',
            HTTP_IDEMPOTENCY_KEY=key,
            **self.student_headers,
        )
        self.assertEqual(reviewed.status_code, 200, reviewed.data)
        self.assertEqual(reviewed.data['word'], word_text)
        self.assertEqual(reviewed.data['repetition_count'], 1)
        self.assertEqual(reviewed.data['interval_days'], 1)
        self.assertEqual(reviewed.data['mastery_level'], 1)
        self.assertIsNotNone(reviewed.data['last_reviewed_at'])
        self.assertEqual(VocabularyMastery.objects.count(), 0)
        self.assertEqual(LearningActivity.objects.count(), 0)
        activities = GraphRepository(LearningActivity).filter(user_id=self.student_id)
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities[0].activity_type, 'review_completed')
        self.assertEqual(activities[0].module_type, 'vocabulary')
        self.assertEqual(activities[0].duration_seconds, 30)
        self.assertEqual(len(GraphRepository(VocabularyMastery).filter(user_id=self.student_id)), 1)

        retried = self.client.post(
            f'/api/v1/wordbank/{item_id}/review/',
            {'rating': 'good', 'time_spent_seconds': 30},
            format='json',
            HTTP_IDEMPOTENCY_KEY=key,
            **self.student_headers,
        )
        self.assertEqual(retried.status_code, 200, retried.data)
        self.assertEqual(retried.data['repetition_count'], 1)
        self.assertEqual(len(GraphRepository(LearningActivity).filter(user_id=self.student_id)), 1)
        mastery = GraphRepository(VocabularyMastery).filter(user_id=self.student_id)[0]
        self.assertEqual(mastery.times_reviewed, 1)

        invalid = self.client.post(
            f'/api/v1/wordbank/{item_id}/review/',
            {'rating': 'invalid'},
            format='json',
            **self.student_headers,
        )
        self.assertEqual(invalid.status_code, 400)
        mastery = GraphRepository(VocabularyMastery).filter(user_id=self.student_id)[0]
        self.assertEqual(mastery.times_reviewed, 1)

        due_after = self.client.get('/api/v1/wordbank/due/', **self.student_headers)
        self.assertEqual(due_after.status_code, 200, due_after.data)
        self.assertEqual(due_after.data, [])

        deleted = self.client.delete(
            f'/api/v1/wordbank/{item_id}/', **self.student_headers,
        )
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(self.client.get('/api/v1/wordbank/', **self.student_headers).data['count'], 0)
        self.assertEqual(self.client.get('/api/v1/wordbank/due/', **self.student_headers).data, [])
        self.assertTrue(GraphRepository(WordBankItem).exists(id=item_id))
        self.assertFalse(GraphRepository(VocabularyMastery).exists(user_id=self.student_id))

    def test_due_includes_graph_practice_history(self):
        word_text = self._word('history')
        created = self.client.post(
            '/api/v1/wordbank/',
            self._word_payload(word_text),
            format='json',
            **self.student_headers,
        )
        self.assertEqual(created.status_code, 201, created.data)
        word_id = created.data['id']
        user = GraphRepository(User).get_by_pk(self.student_id)
        session = GraphRepository(ChatGPTPracticeSession).create(
            user=user,
            content=[],
            prompt='',
            imported_at=timezone.now(),
            report={
                'items': [{
                    'kind': 'vocabulary',
                    'content_id': word_id,
                    'label': word_text,
                    'status': 'learning',
                    'usages': [],
                }],
            },
        )

        due = self.client.get('/api/v1/wordbank/due/', **self.student_headers)
        self.assertEqual(due.status_code, 200, due.data)
        self.assertEqual([row['id'] for row in due.data], [word_id])
        history = due.data[0]['sentence_history']
        self.assertEqual(history['count'], 1)
        result = history['results'][0]
        self.assertEqual(result['session_id'], str(session.id))
        self.assertEqual(result['words'], [word_text])
        self.assertEqual(result['items'][0]['content_id'], word_id)
        self.assertEqual(result['items'][0]['label'], word_text)
        self.assertEqual(ChatGPTPracticeSession.objects.count(), 0)

    def test_personal_words_are_private_and_catalog_words_are_shared(self):
        personal_word = self._word('private')
        catalog_word = self._word('catalog')
        created = self.client.post(
            '/api/v1/wordbank/',
            self._word_payload(personal_word, definition='My personal note.'),
            format='json',
            **self.student_headers,
        )
        self.assertEqual(created.status_code, 201, created.data)
        personal_id = created.data['id']

        catalog = GraphRepository(WordBankItem).create(
            word=catalog_word,
            cefr_level='C1',
            meanings=[{'definition': 'Catalog meaning.', 'part_of_speech': 'noun'}],
            examples=['Catalog example.'],
        )

        for headers in (self.admin_headers, self.other_headers):
            self.assertEqual(self.client.get('/api/v1/wordbank/', **headers).data['count'], 0)
            self.assertEqual(self.client.get(f'/api/v1/wordbank/{personal_id}/', **headers).status_code, 404)
            self.assertEqual(self.client.delete(f'/api/v1/wordbank/{personal_id}/', **headers).status_code, 404)
            self.assertEqual(
                self.client.post(
                    f'/api/v1/wordbank/{personal_id}/review/',
                    {'rating': 'good'}, format='json', **headers,
                ).status_code,
                404,
            )
            search = self.client.get('/api/v1/wordbank/search/', {'q': self.prefix}, **headers)
            self.assertEqual(search.status_code, 200, search.data)
            self.assertEqual([row['id'] for row in search.data], [str(catalog.id)])

        attached = self.client.post(
            '/api/v1/wordbank/',
            {
                'id': str(catalog.id),
                'word': catalog_word,
                'definition': 'Catalog meaning.',
                'example': 'Catalog example.',
            },
            format='json',
            **self.student_headers,
        )
        self.assertEqual(attached.status_code, 201, attached.data)
        self.assertEqual(attached.data['id'], str(catalog.id))
        self.assertEqual(attached.data['definition'], 'Catalog meaning.')
        self.assertEqual(
            len(GraphRepository(WordBankItem).filter(word__iexact=catalog_word)), 1,
        )
        self.assertTrue(
            GraphRepository(VocabularyMastery).exists(user_id=self.student_id, word_item_id=catalog.id),
        )
        self.assertFalse(
            GraphRepository(VocabularyMastery).exists(user_id=self.other_id, word_item_id=catalog.id),
        )

        other_saved = self.client.post(
            '/api/v1/wordbank/',
            {'id': str(catalog.id), 'word': catalog_word, 'definition': 'Catalog meaning.', 'example': 'Catalog example.'},
            format='json',
            **self.other_headers,
        )
        self.assertEqual(other_saved.status_code, 201, other_saved.data)
        self.assertEqual(other_saved.data['id'], str(catalog.id))
        self.assertTrue(
            GraphRepository(VocabularyMastery).exists(user_id=self.other_id, word_item_id=catalog.id),
        )

        copied = self.client.post(
            '/api/v1/wordbank/',
            {
                'id': str(catalog.id),
                'word': catalog_word,
                'definition': 'My own catalog note.',
                'example': 'My own example.',
            },
            format='json',
            **self.other_headers,
        )
        self.assertEqual(copied.status_code, 201, copied.data)
        self.assertNotEqual(copied.data['id'], str(catalog.id))
        self.assertEqual(copied.data['definition'], 'My own catalog note.')
        refreshed = GraphRepository(WordBankItem).get_by_pk(catalog.id)
        self.assertEqual(refreshed.meanings, [{'definition': 'Catalog meaning.', 'part_of_speech': 'noun'}])
        self.assertEqual(len(GraphRepository(WordBankItem).filter(word__iexact=catalog_word)), 2)


class GraphVocabularyMasteryTests(GraphVocabularyTestBase):
    def _save_word(self, label):
        response = self.client.post(
            '/api/v1/wordbank/',
            self._word_payload(self._word(label)),
            format='json',
            **self.student_headers,
        )
        self.assertEqual(response.status_code, 201, response.data)
        return response.data['id']

    def test_mastery_list_and_record_review_use_graph(self):
        word_id = self._save_word('mastery')
        key = str(uuid.uuid4())
        payload = {
            'word_item_id': word_id,
            'rating': 'good',
            'easiness_factor': 2.5,
            'repetition_count': 0,
            'interval_days': 1,
            'mastery_level': 1,
            'time_spent_seconds': 20,
        }
        created = self.client.post(
            '/api/v1/vocabulary/review/', payload, format='json',
            HTTP_IDEMPOTENCY_KEY=key, **self.student_headers,
        )
        self.assertEqual(created.status_code, 200, created.data)
        self.assertEqual(str(created.data['word_item']), word_id)
        self.assertEqual(created.data['word_details']['id'], word_id)
        self.assertEqual(created.data['word_details']['word'], self._word('mastery'))
        self.assertEqual(created.data['times_reviewed'], 1)
        self.assertEqual(created.data['times_correct'], 1)
        self.assertEqual(created.data['mastery_level'], 1)
        self.assertEqual(VocabularyMastery.objects.count(), 0)
        self.assertEqual(LearningActivity.objects.count(), 0)
        masteries = GraphRepository(VocabularyMastery).filter(user_id=self.student_id)
        self.assertEqual(len(masteries), 1)
        self.assertEqual(masteries[0].times_reviewed, 1)
        activities = GraphRepository(LearningActivity).filter(user_id=self.student_id)
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities[0].activity_type, 'review_completed')

        retried = self.client.post(
            '/api/v1/vocabulary/review/', payload, format='json',
            HTTP_IDEMPOTENCY_KEY=key, **self.student_headers,
        )
        self.assertEqual(retried.status_code, 200, retried.data)
        self.assertEqual(retried.data['times_reviewed'], 1)
        self.assertEqual(len(GraphRepository(LearningActivity).filter(user_id=self.student_id)), 1)

        updated = self.client.post(
            '/api/v1/vocabulary/review/',
            {**payload, 'rating': 'hard', 'interval_days': 2, 'mastery_level': 2},
            format='json',
            **self.student_headers,
        )
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.data['times_reviewed'], 2)
        self.assertEqual(updated.data['times_correct'], 2)
        self.assertEqual(updated.data['mastery_level'], 2)
        self.assertEqual(updated.data['interval_days'], 2)
        mastery = GraphRepository(VocabularyMastery).filter(user_id=self.student_id)[0]
        self.assertEqual(mastery.times_reviewed, 2)
        self.assertEqual(mastery.times_correct, 2)

        listed = self.client.get('/api/v1/vocabulary/', **self.student_headers)
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data['count'], 1)
        self.assertEqual(str(listed.data['results'][0]['word_item']), word_id)
        self.assertEqual(listed.data['results'][0]['word_details']['word'], self._word('mastery'))

        detail = self.client.get(f"/api/v1/vocabulary/{mastery.id}/", **self.student_headers)
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(str(detail.data['word_item']), word_id)

        self.assertEqual(
            self.client.get(f'/api/v1/vocabulary/{mastery.id}/', **self.other_headers).status_code,
            404,
        )
        not_visible = self.client.post(
            '/api/v1/vocabulary/review/',
            {'word_item_id': word_id, 'rating': 'good'},
            format='json',
            **self.other_headers,
        )
        self.assertEqual(not_visible.status_code, 404)

        invalid_time = self.client.post(
            '/api/v1/vocabulary/review/',
            {**payload, 'time_spent_seconds': -1},
            format='json',
            **self.student_headers,
        )
        self.assertEqual(invalid_time.status_code, 400)
        invalid_key = self.client.post(
            '/api/v1/vocabulary/review/',
            payload,
            format='json',
            HTTP_IDEMPOTENCY_KEY='not-a-uuid',
            **self.student_headers,
        )
        self.assertEqual(invalid_key.status_code, 400)
        mastery = GraphRepository(VocabularyMastery).filter(user_id=self.student_id)[0]
        self.assertEqual(mastery.times_reviewed, 2)
        self.assertEqual(len(GraphRepository(LearningActivity).filter(user_id=self.student_id)), 2)

    def test_mastery_crud_uses_graph_and_enforces_ownership(self):
        catalog = GraphRepository(WordBankItem).create(
            word=self._word('crud'),
            cefr_level='B2',
            meanings=[{'definition': 'CRUD word.'}],
            examples=['CRUD example.'],
        )
        created = self.client.post(
            '/api/v1/vocabulary/', {'word_item': str(catalog.id)},
            format='json', **self.student_headers,
        )
        self.assertEqual(created.status_code, 201, created.data)
        mastery_id = created.data['id']
        self.assertEqual(created.data['word_details']['word'], self._word('crud'))
        self.assertEqual(VocabularyMastery.objects.count(), 0)
        self.assertTrue(
            GraphRepository(VocabularyMastery).exists(user_id=self.student_id, word_item_id=catalog.id),
        )

        patched = self.client.patch(
            f'/api/v1/vocabulary/{mastery_id}/', {'mastery_level': 4},
            format='json', **self.student_headers,
        )
        self.assertEqual(patched.status_code, 200, patched.data)
        self.assertEqual(patched.data['mastery_level'], 4)
        self.assertEqual(
            GraphRepository(VocabularyMastery).get_by_pk(mastery_id).mastery_level, 4,
        )
        self.assertEqual(
            self.client.patch(
                f'/api/v1/vocabulary/{mastery_id}/', {'mastery_level': 5},
                format='json', **self.other_headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(f'/api/v1/vocabulary/{mastery_id}/', **self.student_headers).status_code,
            204,
        )
        self.assertFalse(GraphRepository(VocabularyMastery).exists(id=mastery_id))
        self.assertEqual(VocabularyMastery.objects.count(), 0)


class GraphVocabularyKnowledgeGraphTests(GraphVocabularyTestBase):
    def _graph_user_for_view(self):
        return self._graph_user(self.student_id, 'student')

    def _call_graph(self, user, word_id):
        request = self.factory.get(f'/api/v1/vocabulary/graph/{word_id}/')
        force_authenticate(request, user=user)
        view = VocabularyKnowledgeGraphViewSet.as_view({'get': 'get_graph'})
        return view(request, word_id=str(word_id))

    def test_get_graph_traversal_and_connected_prompts(self):
        user = self._graph_user_for_view()
        word = GraphRepository(WordBankItem).create(
            word=self._word('focus'),
            cefr_level='C1',
            meanings=[{'definition': 'Focus graph word.'}],
            examples=['Focus graph example.'],
        )
        neighbor_word = GraphRepository(WordBankItem).create(
            word=self._word('neighbor'),
            cefr_level='B2',
            meanings=[{'definition': 'Neighbor graph word.'}],
            examples=['Neighbor graph example.'],
        )
        node = GraphRepository(VocabularyKnowledgeNode).create(
            word_item=word,
            cefr_level='C1',
            frequency_score=0.9,
            semantic_category='Environment',
            collocation_weight=1.5,
            mastery_threshold=85.0,
            writing_prompts=[{'prompt_id': 'w_task2_custom', 'prompt_text': 'Custom writing prompt.'}],
            speaking_prompts=[{'prompt_id': 'sp_part2_custom', 'prompt_text': 'Custom speaking prompt.'}],
        )
        neighbor = GraphRepository(VocabularyKnowledgeNode).create(
            word_item=neighbor_word,
            cefr_level='B2',
            frequency_score=0.7,
            semantic_category='Environment',
        )
        edge = GraphRepository(VocabularyEdge).create(
            source_node=node,
            target_node=neighbor,
            relation_type='synonym',
            weight=0.8,
            description='Close in meaning.',
        )
        reading = GraphRepository(ReadingLessonModel).create(
            id=f'{self.prefix}_reading',
            title='Graph Reading Lesson',
            skill_category='skimming',
            cefr_level='C1',
            passage_text='A graph reading passage.',
            questions_data=[],
            target_word_ids=[],
        )
        podcast = GraphRepository(PodcastLessonModel).create(
            id=f'{self.prefix}_podcast',
            title='Graph Podcast Lesson',
            topic='Academic',
            audio_url='https://example.invalid/podcast.mp3',
            duration_seconds=120,
            transcript_segments=[],
            vocabulary_notes={},
        )
        prompt = GraphRepository(SentenceBuilderPromptModel).create(
            id=f'{self.prefix}_prompt',
            word_item=word,
            prompt_instructions='Connect this prompt to the node.',
            grammar_focus='Relative Clauses',
        )
        through_specs = (
            ('reading_lessons', 'readinglessonmodel', reading),
            ('listening_lessons', 'podcastlessonmodel', podcast),
            ('sentence_builder_prompts', 'sentencebuilderpromptmodel', prompt),
        )
        for field_name, target_name, target in through_specs:
            through = VocabularyKnowledgeNode._meta.get_field(field_name).remote_field.through
            GraphRepository(through).create(
                **{'vocabularyknowledgenode': node, target_name: target},
            )
        GraphRepository(VocabularyMastery).create(
            user=user,
            word_item=word,
            mastery_level=3,
            times_reviewed=2,
            times_correct=2,
        )

        response = self._call_graph(user, node.id)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['status'], 'success')
        node_data = response.data['node']
        self.assertEqual(node_data['id'], str(node.id))
        self.assertEqual(node_data['word_details']['word'], self._word('focus'))
        self.assertEqual(node_data['topic_node'], None)
        self.assertEqual(node_data['writing_prompts'], [{'prompt_id': 'w_task2_custom', 'prompt_text': 'Custom writing prompt.'}])
        self.assertEqual(node_data['speaking_prompts'], [{'prompt_id': 'sp_part2_custom', 'prompt_text': 'Custom speaking prompt.'}])
        self.assertEqual(node_data['reading_lessons'], [reading.id])
        self.assertEqual(node_data['listening_lessons'], [podcast.id])
        self.assertEqual(node_data['sentence_builder_prompts'], [prompt.id])
        self.assertEqual(
            [lesson['id'] for lesson in node_data['connected_reading_lessons']], [reading.id],
        )
        self.assertEqual(
            [lesson['id'] for lesson in node_data['connected_listening_lessons']], [podcast.id],
        )
        self.assertEqual(
            [item['id'] for item in node_data['connected_sentence_builder_prompts']], [prompt.id],
        )

        self.assertEqual(len(response.data['edges']), 1)
        self.assertEqual(response.data['edges'][0]['id'], str(edge.id))
        self.assertEqual(response.data['edges'][0]['source_word'], self._word('focus'))
        self.assertEqual(response.data['edges'][0]['target_word'], self._word('neighbor'))
        self.assertEqual(response.data['edges'][0]['relation_type'], 'synonym')
        self.assertEqual(len(response.data['neighbors']), 1)
        self.assertEqual(response.data['neighbors'][0]['id'], str(neighbor.id))
        self.assertEqual(response.data['neighbors'][0]['word_details']['word'], self._word('neighbor'))
        prompts = response.data['connected_prompts']
        self.assertEqual([lesson['id'] for lesson in prompts['reading_lessons']], [reading.id])
        self.assertEqual([lesson['id'] for lesson in prompts['listening_podcasts']], [podcast.id])
        self.assertEqual(
            [item['id'] for item in prompts['sentence_builder_prompts']], [prompt.id],
        )
        self.assertEqual(prompts['writing_prompts'][0]['prompt_id'], 'w_task2_custom')
        self.assertEqual(prompts['speaking_prompts'][0]['prompt_id'], 'sp_part2_custom')
        mastery = response.data['user_mastery']
        self.assertEqual(mastery['mastery_level'], 3)
        self.assertEqual(mastery['times_reviewed'], 2)
        self.assertEqual(mastery['word_details']['word'], self._word('focus'))

        by_word = self._call_graph(user, word.word)
        self.assertEqual(by_word.status_code, 200, by_word.data)
        self.assertEqual(by_word.data['node']['id'], str(node.id))
        by_word_id = self._call_graph(user, word.id)
        self.assertEqual(by_word_id.status_code, 200, by_word_id.data)
        self.assertEqual(by_word_id.data['node']['id'], str(node.id))

        self.assertEqual(WordBankItem.objects.count(), 0)
        self.assertEqual(VocabularyMastery.objects.count(), 0)
        self.assertEqual(VocabularyKnowledgeNode.objects.count(), 0)
        self.assertEqual(VocabularyEdge.objects.count(), 0)

    def test_get_graph_creates_fallback_sentence_prompt(self):
        user = self._graph_user_for_view()
        word = GraphRepository(WordBankItem).create(
            word=self._word('fallback'),
            cefr_level='B2',
            meanings=[{'definition': 'Fallback graph word.'}],
            examples=['Fallback graph example.'],
        )
        node = GraphRepository(VocabularyKnowledgeNode).create(
            word_item=word,
            cefr_level='B2',
            frequency_score=0.5,
            semantic_category='Academic',
        )

        response = self._call_graph(user, word.word)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['node']['id'], str(node.id))
        self.assertEqual(response.data['edges'], [])
        self.assertEqual(response.data['neighbors'], [])
        self.assertEqual(response.data['node']['connected_sentence_builder_prompts'], [])
        fallback = response.data['connected_prompts']['sentence_builder_prompts']
        self.assertEqual(len(fallback), 1)
        expected_prompt_id = f'sb_{word.id}_graph'
        self.assertEqual(fallback[0]['id'], expected_prompt_id)
        self.assertEqual(str(fallback[0]['word_item']), str(word.id))
        self.assertIn(self._word('fallback'), fallback[0]['prompt_instructions'])
        self.assertTrue(
            GraphRepository(SentenceBuilderPromptModel).exists(id=expected_prompt_id),
        )
        self.assertEqual(response.data['user_mastery']['mastery_level'], 0)
        self.assertEqual(response.data['user_mastery']['status'], 'Not Started')
        self.assertEqual(SentenceBuilderPromptModel.objects.count(), 0)


class GraphVocabularyQuizTests(GraphVocabularyTestBase):
    word_payload = {
        'word': 'placeholder',
        'part_of_speech': 'verb',
        'context_sentence': 'She runs the research laboratory.',
        'highlighted_word': 'runs',
        'options': ['Move fast', 'Manage', 'Flow', 'Campaign'],
        'correct_option_index': 1,
        'explanation': 'Here, runs means manages the laboratory.',
    }

    def _quiz_word_payload(self, label, correct_option_index=1):
        word = self._word(label)
        return {
            **self.word_payload,
            'word': word,
            'context_sentence': f'Graph quiz uses {word} in context.',
            'highlighted_word': word,
            'correct_option_index': correct_option_index,
            'explanation': f'Explanation for {word}.',
        }

    def _create_lesson(self, label='lesson', lesson_type='vocabulary'):
        return GraphRepository(GrammarTopicModel).create(
            id=f'{self.prefix}_{label}',
            type=lesson_type,
            title=f'{self.prefix} {label} title',
        )

    def test_admin_public_submit_flow_uses_graph(self):
        lesson = self._create_lesson()
        category = self.client.post(
            '/api/v1/vocabulary/admin/test-categories/',
            {'title': f'{self.prefix} Quiz', 'description': 'Graph quiz description'},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(category.status_code, 201, category.data)
        category_id = category.data['id']
        self.assertEqual(category.data['title'], f'{self.prefix} Quiz')
        self.assertIsNone(category.data['lesson_id'])
        self.assertIsNone(category.data['lesson_title'])
        self.assertFalse(category.data['is_published'])
        self.assertEqual(category.data['word_count'], 0)
        self.assertEqual(VocabularyTestCategory.objects.count(), 0)
        self.assertEqual(VocabularyTestWord.objects.count(), 0)

        words_url = f'/api/v1/vocabulary/admin/test-categories/{category_id}/words/'
        first = self.client.post(
            words_url, self._quiz_word_payload('alpha', 1), format='json', **self.admin_headers,
        )
        self.assertEqual(first.status_code, 201, first.data)
        first_id = first.data['id']
        self.assertEqual(first.data['word'], self._word('alpha'))
        second = self.client.post(
            words_url, self._quiz_word_payload('beta', 0), format='json', **self.admin_headers,
        )
        self.assertEqual(second.status_code, 201, second.data)
        second_id = second.data['id']
        self.assertEqual(VocabularyTestWord.objects.count(), 0)

        admin_detail_url = f'/api/v1/vocabulary/admin/test-categories/{category_id}/'
        admin_detail = self.client.get(admin_detail_url, **self.admin_headers)
        self.assertEqual(admin_detail.status_code, 200, admin_detail.data)
        self.assertEqual(admin_detail.data['word_count'], 2)
        self.assertEqual(
            [word['id'] for word in admin_detail.data['words']], [first_id, second_id],
        )

        word_detail_url = f'{words_url}{first_id}/'
        patched_word = self.client.patch(
            word_detail_url, {'explanation': 'Updated graph explanation.'},
            format='json', **self.admin_headers,
        )
        self.assertEqual(patched_word.status_code, 200, patched_word.data)
        self.assertEqual(patched_word.data['explanation'], 'Updated graph explanation.')
        self.assertEqual(
            GraphRepository(VocabularyTestWord).get_by_pk(first_id).explanation,
            'Updated graph explanation.',
        )
        self.assertEqual(VocabularyTestWord.objects.count(), 0)

        missing_lesson = self.client.patch(
            admin_detail_url, {'is_published': True}, format='json', **self.admin_headers,
        )
        self.assertEqual(missing_lesson.status_code, 400)
        self.assertIn('lesson_id', missing_lesson.data)
        wrong_lesson = self._create_lesson('grammar', lesson_type='grammar')
        invalid_lesson = self.client.patch(
            admin_detail_url,
            {'is_published': True, 'lesson_id': wrong_lesson.id},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(invalid_lesson.status_code, 400)
        self.assertIn('lesson_id', invalid_lesson.data)
        unknown_lesson = self.client.patch(
            admin_detail_url,
            {'lesson_id': f'{self.prefix}_missing'},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(unknown_lesson.status_code, 400)
        self.assertIn('lesson_id', unknown_lesson.data)

        published = self.client.patch(
            admin_detail_url,
            {'is_published': True, 'lesson_id': lesson.id},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(published.status_code, 200, published.data)
        self.assertTrue(published.data['is_published'])
        self.assertEqual(published.data['lesson_id'], lesson.id)
        self.assertEqual(published.data['lesson_title'], f'{self.prefix} lesson title')
        self.assertEqual(published.data['word_count'], 2)

        catalog = self.client.get('/api/v1/vocabulary/tests/', {'lesson_id': lesson.id})
        self.assertEqual(catalog.status_code, 200, catalog.data)
        self.assertEqual(catalog.data, [{
            'id': category_id,
            'title': f'{self.prefix} Quiz',
            'description': 'Graph quiz description',
            'word_count': 2,
        }])

        public_detail_url = f'/api/v1/vocabulary/tests/{category_id}/'
        public_detail = self.client.get(public_detail_url)
        self.assertEqual(public_detail.status_code, 200, public_detail.data)
        self.assertEqual(public_detail.data['word_count'], 2)
        self.assertEqual(
            [word['id'] for word in public_detail.data['words']], [first_id, second_id],
        )

        submit_url = f'/api/v1/vocabulary/tests/{category_id}/submit/'
        self.assertEqual(
            self.client.post(
                submit_url,
                {'answers': {first_id: 1, second_id: 0}},
                format='json',
            ).status_code,
            401,
        )
        wrong = self.client.post(
            submit_url,
            {'answers': {first_id: 0, second_id: 1}},
            format='json',
            **self.student_headers,
        )
        self.assertEqual(wrong.status_code, 204)
        self.assertFalse(
            GraphRepository(VocabularyContextAnswer).exists(user_id=self.student_id),
        )
        self.assertEqual(VocabularyContextAnswer.objects.count(), 0)

        correct_payload = {'answers': {first_id: 1, second_id: 0}}
        for _ in range(2):
            correct = self.client.post(
                submit_url, correct_payload, format='json', **self.student_headers,
            )
            self.assertEqual(correct.status_code, 204)
        self.assertEqual(
            len(GraphRepository(VocabularyContextAnswer).filter(user_id=self.student_id)), 2,
        )
        self.assertEqual(
            GraphRepository(VocabularyContextAnswer).count(user_id=self.student_id), 2,
        )
        self.assertEqual(VocabularyContextAnswer.objects.count(), 0)

        missing = self.client.post(
            submit_url, {'answers': {first_id: 1}}, format='json', **self.student_headers,
        )
        self.assertEqual(missing.status_code, 400)
        unknown = self.client.post(
            submit_url,
            {'answers': {first_id: 1, second_id: 0, 'unknown': 1}},
            format='json',
            **self.student_headers,
        )
        self.assertEqual(unknown.status_code, 400)

        other_correct = self.client.post(
            submit_url, correct_payload, format='json', **self.other_headers,
        )
        self.assertEqual(other_correct.status_code, 204)
        self.assertEqual(
            GraphRepository(VocabularyContextAnswer).count(user_id=self.other_id), 2,
        )
        self.assertEqual(
            GraphRepository(VocabularyContextAnswer).count(user_id=self.student_id), 2,
        )

        second_category = self.client.post(
            '/api/v1/vocabulary/admin/test-categories/',
            {'title': f'{self.prefix} Second Quiz', 'lesson_id': lesson.id},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(second_category.status_code, 201, second_category.data)
        second_category_id = second_category.data['id']
        self.assertEqual(
            self.client.delete(
                f'/api/v1/vocabulary/admin/test-categories/{second_category_id}/words/{first_id}/',
                **self.admin_headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(
                f'/api/v1/vocabulary/admin/test-categories/{second_category_id}/words/{first_id}/',
                {'explanation': 'Wrong category.'},
                format='json',
                **self.admin_headers,
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.delete(word_detail_url, **self.admin_headers).status_code, 204,
        )
        self.assertFalse(GraphRepository(VocabularyTestWord).exists(id=first_id))
        remaining = self.client.get(admin_detail_url, **self.admin_headers)
        self.assertEqual(remaining.status_code, 200, remaining.data)
        self.assertEqual(remaining.data['word_count'], 1)
        self.assertEqual(
            [word['id'] for word in remaining.data['words']], [second_id],
        )
        self.assertEqual(
            self.client.delete(admin_detail_url, **self.admin_headers).status_code, 204,
        )
        self.assertFalse(GraphRepository(VocabularyTestCategory).exists(id=category_id))
        self.assertEqual(self.client.get(public_detail_url).status_code, 404)

    def test_admin_routes_require_admin_role(self):
        self.assertEqual(
            self.client.get('/api/v1/vocabulary/admin/test-categories/').status_code, 401,
        )
        self.assertEqual(
            self.client.get(
                '/api/v1/vocabulary/admin/test-categories/',
                **{**self.admin_headers, 'HTTP_X_GATEWAY_SECRET': 'incorrect'},
            ).status_code,
            401,
        )
        self.assertEqual(
            self.client.get(
                '/api/v1/vocabulary/admin/test-categories/', **self.student_headers,
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                '/api/v1/vocabulary/admin/test-categories/',
                {'title': f'{self.prefix} Forbidden'},
                format='json',
                **self.student_headers,
            ).status_code,
            403,
        )

    def test_deleting_lesson_nulls_category_link(self):
        lesson = self._create_lesson('removed')
        category = self.client.post(
            '/api/v1/vocabulary/admin/test-categories/',
            {'title': f'{self.prefix} Removed', 'lesson_id': lesson.id},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(category.status_code, 201, category.data)
        category_id = category.data['id']
        words_url = f'/api/v1/vocabulary/admin/test-categories/{category_id}/words/'
        word = self.client.post(
            words_url, self._quiz_word_payload('removed'), format='json', **self.admin_headers,
        )
        self.assertEqual(word.status_code, 201, word.data)
        published = self.client.patch(
            f'/api/v1/vocabulary/admin/test-categories/{category_id}/',
            {'is_published': True, 'lesson_id': lesson.id},
            format='json',
            **self.admin_headers,
        )
        self.assertEqual(published.status_code, 200, published.data)

        GraphRepository(GrammarTopicModel).delete(lesson)

        detail = self.client.get(
            f'/api/v1/vocabulary/admin/test-categories/{category_id}/', **self.admin_headers,
        )
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertIsNone(detail.data['lesson_id'])
        self.assertEqual(detail.data['word_count'], 1)
        self.assertEqual(self.client.get(f'/api/v1/vocabulary/tests/{category_id}/').status_code, 404)
        self.assertEqual(
            self.client.get('/api/v1/vocabulary/tests/', {'lesson_id': lesson.id}).data, [],
        )
