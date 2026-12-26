import os
import uuid
from unittest import skipUnless
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from django_app.features.analytics.models import LearningEvent
from django_app.features.identity.models import StudentProfile
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from django_app.shared.events.bus import EventBus
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository
from django_app.tasks.ai_tasks import async_synthesize_learning_memory
from django_app.tasks.srs_tasks import async_recalculate_due_reviews

User = get_user_model()


class _FakeSynthesis:
    def to_dict(self):
        return {'predicted_overall_band': 7.2, 'retention_rate': 0.88, 'ai_coach_notes': 'Task ok.'}


class _FakeAI:
    def synthesize_learning_memory(self, **kwargs):
        self.kwargs = kwargs
        return _FakeSynthesis()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
class GraphEventsTasksTests(TestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-task-{self.suffix}@example.invalid'
        self.word_text = 'neo4jtaskword' + self.suffix
        self.event_type = 'neo4j_task_event_' + self.suffix
        self.user = GraphRepository(User).create(
            id=self.user_id,
            email=self.email,
            username='graph_task_' + self.suffix,
            password='test-only',
        )
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        for label, field in (
            ('learningevent', 'user_id'),
            ('userlearningmemory', 'user_id'),
            ('vocabularymastery', 'user_id'),
            ('studentprofile', 'user_id'),
        ):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.{field} = $user_id DETACH DELETE n',
                {'user_id': str(self.user_id)},
            )
        client.query(
            "MATCH (w:Row:T_django_app_wordbankitem) WHERE w.word STARTS WITH 'neo4jtaskword' DETACH DELETE w"
        )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $key OR u.email STARTS WITH 'graph-task-' DETACH DELETE u",
            {'key': row_key('django_app_user', [str(self.user_id)])},
        )
        client.query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_userlearningmemory', 'django_app_vocabularymastery', 'django_app_studentprofile'] DELETE s"
        )

    def test_ai_task_event_bus_and_srs_task_use_graph(self):
        with patch('django_app.tasks.ai_tasks.AIEngineClient', return_value=_FakeAI()):
            task_result = async_synthesize_learning_memory.delay(
                user_id=str(self.user_id), request_id='neo4j-task-request'
            )
        self.assertEqual(task_result.result['status'], 'success')
        self.assertEqual(task_result.result['predicted_overall_band'], 7.2)
        memory = GraphRepository(UserLearningMemory).first(user_id=self.user_id)
        self.assertEqual(memory.predicted_overall_band, 7.2)
        self.assertEqual(memory.ai_coach_notes, 'Task ok.')
        self.assertEqual(UserLearningMemory.objects.filter(user_id=self.user_id).count(), 0)
        self.assertTrue(GraphRepository(StudentProfile).exists(user_id=self.user_id))

        event = EventBus.publish(
            self.event_type,
            self.user,
            payload={'source': 'graph-test'},
            module_type='practice',
            content_id='content-1',
        )
        stored_events = GraphRepository(LearningEvent).filter(
            user_id=self.user_id, event_type=self.event_type
        )
        self.assertEqual(len(stored_events), 1)
        self.assertEqual(stored_events[0].payload, {'source': 'graph-test'})
        self.assertEqual(LearningEvent.objects.filter(user_id=self.user_id).exists(), False)
        self.assertEqual(str(event.user_id), str(self.user_id))

        word = GraphRepository(WordBankItem).create(
            word=self.word_text, cefr_level='C1', meanings=[]
        )
        GraphRepository(VocabularyMastery).create(
            user=self.user,
            word_item=word,
            mastery_level=3,
            next_review_at=timezone.now() - timezone.timedelta(days=1),
        )
        srs_result = async_recalculate_due_reviews.delay(user_id=str(self.user_id))
        self.assertEqual(srs_result.result['status'], 'success')
        self.assertEqual(srs_result.result['due_vocab_count'], 1)
        self.assertEqual(srs_result.result['mastered_count'], 1)
        self.assertEqual(VocabularyMastery.objects.filter(user_id=self.user_id).count(), 0)
