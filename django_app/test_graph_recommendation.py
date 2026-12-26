import datetime
import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from django_app.features.assessment.models import MockExamPaperModel, TestResult
from django_app.features.curriculum.models import CurriculumStage
from django_app.features.grammar.models import (
    GrammarMistakeHistory,
    GrammarTopicModel,
    UserGrammarTopicProgress,
)
from django_app.features.identity.models import StudentProfile
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.practice.models import PracticeAttempt
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.recommendation.services import (
    ContentRecommendationEngine,
)
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.speaking.models import SpeakingPromptModel
from django_app.features.vocabulary.models import VocabularyMastery, WordBankItem
from django_app.features.writing.models import WritingPromptModel
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()

AUTO_ID_TABLES = {
    'django_app_studentprofile',
    'django_app_userlearningmemory',
    'django_app_grammarmistakehistory',
    'django_app_testresult',
    'django_app_vocabularymastery',
    'django_app_usergrammartopicprogress',
}


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-recommendation-test-secret')
class GraphRecommendationTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.prefix = 'neo4j_recommendation_' + self.suffix
        self.user_id = uuid.uuid4()
        self.email = f'neo4j_recommendation_{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-recommendation-test-secret',
        }
        self.addCleanup(self._cleanup)

    # -- helpers ---------------------------------------------------------

    def _create_user(self, **profile_values):
        user = GraphRepository(User).create(
            id=self.user_id,
            email=self.email,
            username=self.email,
            password='',
            first_name='',
            last_name='',
        )
        profile = GraphRepository(StudentProfile).create(user=user, **profile_values)
        return user, profile

    def _get_user(self):
        return GraphRepository(User).get_by_pk(self.user_id)

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_id = str(self.user_id)
        for label in (
            'grammarmistakehistory',
            'testresult',
            'vocabularymastery',
            'usergrammartopicprogress',
            'userlearningmemory',
            'practiceattempt',
            'studentprofile',
        ):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.user_id = $user_id '
                'DETACH DELETE n',
                {'user_id': user_id},
            )
        client.query(
            "MATCH (n:Row:T_django_app_wordbankitem) WHERE n.word STARTS WITH $prefix "
            'DETACH DELETE n',
            {'prefix': self.prefix},
        )
        for label in (
            'grammartopicmodel',
            'readinglessonmodel',
            'podcastlessonmodel',
            'writingpromptmodel',
            'speakingpromptmodel',
            'sentencebuilderpromptmodel',
            'mockexampapermodel',
            'curriculumstage',
        ):
            client.query(
                f'MATCH (n:Row:T_django_app_{label}) WHERE n.id STARTS WITH $prefix '
                'DETACH DELETE n',
                {'prefix': self.prefix},
            )
        client.query(
            "MATCH (u:Row:T_django_app_user) WHERE u._key = $key "
            "OR u.email STARTS WITH $prefix DETACH DELETE u",
            {'key': row_key('django_app_user', [user_id]), 'prefix': self.prefix},
        )
        client.query(
            'MATCH (s:Sequence) WHERE s.table IN $tables DELETE s',
            {'tables': sorted(AUTO_ID_TABLES)},
        )

    # -- RecommendationEngine / viewset ---------------------------------

    def test_five_tier_recommendations_use_graph(self):
        user, _ = self._create_user(target_overall_band=7.5, current_level='6.5')

        topic = GraphRepository(GrammarTopicModel).create(
            id=self.prefix + '_topic',
            title='Unique Roadmap Topic',
            description='Unique roadmap description',
            cefr_level='C1',
            order_index=7,
        )
        progress = GraphRepository(UserGrammarTopicProgress).create(
            user=user, topic=topic, status='current', mastery_percentage=62.5
        )

        GraphRepository(GrammarMistakeHistory).create(
            user=user,
            category='Unique Category High',
            original_text='High original',
            corrected_text='High corrected',
            explanation='High explanation',
            occurrence_count=4,
            is_resolved=False,
        )
        GraphRepository(GrammarMistakeHistory).create(
            user=user,
            category='Unique Category Medium',
            original_text='Medium original',
            corrected_text='Medium corrected',
            explanation='Medium explanation',
            occurrence_count=2,
            is_resolved=False,
        )
        GraphRepository(GrammarMistakeHistory).create(
            user=user,
            category='Resolved Category',
            original_text='Resolved original',
            corrected_text='Resolved corrected',
            explanation='Resolved explanation',
            occurrence_count=9,
            is_resolved=True,
        )

        old_result = GraphRepository(TestResult).create(
            user=user,
            skill='reading',
            overall_band=8.0,
            sub_scores={'reading': 8.0},
            user_submission='Old submission',
        )
        GraphRepository(TestResult).update(
            old_result, created_at=timezone.now() - datetime.timedelta(days=2)
        )
        latest_result = GraphRepository(TestResult).create(
            user=user,
            skill='writing',
            overall_band=6.0,
            sub_scores={'task_response': 6.0},
            user_submission='Latest submission',
        )

        now = timezone.now()
        due_a = GraphRepository(WordBankItem).create(
            word=self.prefix + '_due_a', cefr_level='C1'
        )
        due_b = GraphRepository(WordBankItem).create(
            word=self.prefix + '_due_b', cefr_level='C1'
        )
        future = GraphRepository(WordBankItem).create(
            word=self.prefix + '_future', cefr_level='C1'
        )
        GraphRepository(VocabularyMastery).create(
            user=user,
            word_item=due_a,
            mastery_level=1,
            next_review_at=now - datetime.timedelta(hours=2),
        )
        GraphRepository(VocabularyMastery).create(
            user=user,
            word_item=due_b,
            mastery_level=2,
            next_review_at=now - datetime.timedelta(hours=1),
        )
        GraphRepository(VocabularyMastery).create(
            user=user,
            word_item=future,
            mastery_level=0,
            next_review_at=now + datetime.timedelta(days=1),
        )

        memory = GraphRepository(UserLearningMemory).create(
            user=user,
            predicted_overall_band=6.8,
            skill_mastery_vector={'writing': 6.5},
            retention_rate=0.82,
            weak_grammar_topics=['Articles'],
            remediation_plan={
                'daily_focus': 'Unique Daily Focus',
                'recommended_tasks': ['Unique Task A', 'Unique Task B'],
            },
            ai_coach_notes='Unique coach note',
            critical_weaknesses=['Unique weakness'],
        )

        reading = GraphRepository(ReadingLessonModel).create(
            id=self.prefix + '_reading',
            title='Unique Reading Lesson',
            cefr_level='B2',
            passage_text='Unique passage',
        )
        podcast = GraphRepository(PodcastLessonModel).create(
            id=self.prefix + '_podcast',
            title='Unique Podcast Lesson',
            topic='Academic',
            duration_seconds=125,
        )

        response = self.client.get('/api/v1/recommendations/', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data
        self.assertEqual(data['status'], 'success')
        self.assertEqual(data['user_email'], self.email)
        self.assertEqual(data['target_overall_band'], 7.5)
        self.assertEqual(data['predicted_overall_band'], 6.8)

        tiers = data['tiers']
        tier1 = tiers['1_critical_weaknesses']
        self.assertEqual(
            [item['category'] for item in tier1],
            ['Unique Category High', 'Unique Category Medium', 'writing'],
        )
        self.assertEqual([item['severity'] for item in tier1], ['High', 'Medium', 'High'])
        self.assertEqual(tier1[0]['title'], 'Critical Weakness: Unique Category High')
        self.assertEqual(tier1[0]['description'], "Occurred 4x: 'High original'")
        self.assertEqual(
            tier1[0]['action_url'], '/grammar/practice?category=Unique Category High'
        )
        self.assertEqual(
            tier1[0]['metadata'],
            {
                'original_text': 'High original',
                'corrected_text': 'High corrected',
                'explanation': 'High explanation',
            },
        )
        self.assertEqual(tier1[2]['id'], f'rec_tier1_test_{latest_result.id}')
        self.assertEqual(tier1[2]['title'], 'Low Score Warning: Writing (Band 6.0)')
        self.assertEqual(
            tier1[2]['description'],
            'Your latest writing score (Band 6.0) is below target Band 7.5.',
        )
        self.assertEqual(tier1[2]['metadata'], {'sub_scores': {'task_response': 6.0}})
        self.assertNotIn('Resolved Category', [item['category'] for item in tier1])

        tier2 = tiers['2_scheduled_reviews']
        self.assertEqual(len(tier2), 1)
        self.assertEqual(tier2[0]['id'], 'rec_tier2_vocab_due')
        self.assertEqual(tier2[0]['due_count'], 2)
        self.assertEqual(tier2[0]['title'], 'Spaced Repetition Review (2 words due)')
        self.assertEqual(
            tier2[0]['metadata']['due_words'],
            [self.prefix + '_due_a', self.prefix + '_due_b'],
        )
        self.assertEqual(
            tier2[0]['description'],
            'Words to review today: '
            + self.prefix
            + '_due_a, '
            + self.prefix
            + '_due_b',
        )

        tier3 = tiers['3_learning_roadmap']
        self.assertEqual(len(tier3), 1)
        self.assertEqual(tier3[0]['id'], f'rec_tier3_topic_{topic.id}')
        self.assertEqual(tier3[0]['title'], 'Roadmap Focus: Unique Roadmap Topic')
        self.assertEqual(tier3[0]['description'], 'Master C1 topic: Unique roadmap description')
        self.assertEqual(tier3[0]['topic_id'], topic.id)
        self.assertEqual(tier3[0]['mastery_percentage'], 62.5)
        self.assertEqual(tier3[0]['action_url'], f'/grammar/topic/{topic.id}')

        tier4 = tiers['4_ai_suggestions']
        self.assertEqual(len(tier4), 1)
        self.assertEqual(tier4[0]['id'], f'rec_tier4_ai_{memory.id}')
        self.assertEqual(tier4[0]['title'], 'AI Coach Plan: Unique Daily Focus')
        self.assertEqual(tier4[0]['description'], 'Unique coach note')
        self.assertEqual(tier4[0]['predicted_overall_band'], 6.8)
        self.assertEqual(tier4[0]['recommended_tasks'], ['Unique Task A', 'Unique Task B'])
        self.assertEqual(
            tier4[0]['metadata'],
            {'retention_rate': 0.82, 'skill_mastery_vector': {'writing': 6.5}},
        )

        tier5 = tiers['5_optional_practice']
        tier5_ids = [item['id'] for item in tier5]
        reading_items = [item for item in tier5 if item['id'].startswith('rec_tier5_reading_')]
        podcast_items = [item for item in tier5 if item['id'].startswith('rec_tier5_podcast_')]
        # Our rows guarantee at least one reading and one podcast exist in the
        # graph; the first-by-pk lesson may belong to concurrently running tests.
        self.assertEqual(len(reading_items), 1)
        self.assertEqual(len(podcast_items), 1)
        self.assertEqual(tier5_ids[-1], 'rec_tier5_sentence_builder')
        self.assertLess(tier5_ids.index(reading_items[0]['id']), tier5_ids.index(podcast_items[0]['id']))
        recommended_reading = GraphRepository(ReadingLessonModel).get_by_pk(
            reading_items[0]['id'].removeprefix('rec_tier5_reading_')
        )
        recommended_podcast = GraphRepository(PodcastLessonModel).get_by_pk(
            podcast_items[0]['id'].removeprefix('rec_tier5_podcast_')
        )
        self.assertEqual(
            reading_items[0]['title'], f'Reading Practice: {recommended_reading.title}'
        )
        self.assertEqual(
            reading_items[0]['description'],
            f'{recommended_reading.cefr_level} guided reading exercise.',
        )
        self.assertEqual(
            reading_items[0]['action_url'],
            f'/reading/lesson/{recommended_reading.id}',
        )
        self.assertEqual(
            podcast_items[0]['title'], f'Podcast Listening: {recommended_podcast.title}'
        )
        self.assertEqual(
            podcast_items[0]['description'],
            f'Short listening segment ({recommended_podcast.duration_seconds // 60} min).',
        )
        self.assertEqual(
            podcast_items[0]['action_url'],
            f'/podcast/lesson/{recommended_podcast.id}',
        )

        self.assertEqual(
            data['summary'],
            {
                'total_recommendations': 9,
                'critical_weaknesses_count': 3,
                'scheduled_reviews_count': 1,
                'roadmap_count': 1,
                'ai_suggestions_count': 1,
                'optional_practice_count': 3,
            },
        )
        self.assertEqual(
            [item['id'] for item in data['prioritized_list']],
            [item['id'] for tier in tiers.values() for item in tier],
        )

        prioritized = self.client.get(
            '/api/v1/recommendations/prioritized/', **self.headers
        )
        self.assertEqual(prioritized.status_code, 200, prioritized.data)
        self.assertEqual(prioritized.data['status'], 'success')
        self.assertEqual(
            [item['id'] for item in prioritized.data['recommendations']],
            [item['id'] for item in data['prioritized_list']],
        )
        self.assertEqual(prioritized.data['summary'], data['summary'])

        # Locked-topic fallback uses the forward topic relation for ordering.
        locked_topic = GraphRepository(GrammarTopicModel).create(
            id=self.prefix + '_topic_locked',
            title='Locked Roadmap Topic',
            description='Locked roadmap description',
            cefr_level='B2',
            order_index=1,
        )
        GraphRepository(UserGrammarTopicProgress).create(
            user=user,
            topic=locked_topic,
            status='locked',
            mastery_percentage=10.0,
        )
        GraphRepository(UserGrammarTopicProgress).update(progress, status='locked')
        fallback = self.client.get('/api/v1/recommendations/', **self.headers)
        self.assertEqual(fallback.status_code, 200, fallback.data)
        fallback_tier3 = fallback.data['tiers']['3_learning_roadmap']
        self.assertEqual(len(fallback_tier3), 1)
        self.assertEqual(fallback_tier3[0]['id'], f'rec_tier3_topic_{locked_topic.id}')
        self.assertEqual(fallback_tier3[0]['title'], 'Roadmap Focus: Locked Roadmap Topic')
        self.assertEqual(fallback_tier3[0]['mastery_percentage'], 10.0)

        # None of the recommendation data touched the relational test database.
        self.assertFalse(User.objects.filter(pk=self.user_id).exists())
        self.assertFalse(StudentProfile.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(GrammarMistakeHistory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(TestResult.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(VocabularyMastery.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(UserGrammarTopicProgress.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(UserLearningMemory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(GrammarTopicModel.objects.filter(pk=topic.id).exists())
        self.assertFalse(GrammarTopicModel.objects.filter(pk=locked_topic.id).exists())
        self.assertFalse(WordBankItem.objects.filter(id__in=[due_a.id, due_b.id, future.id]).exists())
        self.assertFalse(ReadingLessonModel.objects.filter(pk=reading.id).exists())
        self.assertFalse(PodcastLessonModel.objects.filter(pk=podcast.id).exists())

    def test_five_tier_defaults_and_memory_seed_use_graph(self):
        self._create_user(target_overall_band=7.0)

        response = self.client.get('/api/v1/recommendations/', **self.headers)
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data
        tiers = data['tiers']

        self.assertEqual(
            [item['id'] for item in tiers['1_critical_weaknesses']], ['rec_tier1_default']
        )
        self.assertEqual(
            [item['id'] for item in tiers['2_scheduled_reviews']], ['rec_tier2_default']
        )
        self.assertEqual(tiers['2_scheduled_reviews'][0]['due_count'], 5)
        self.assertEqual(
            [item['id'] for item in tiers['3_learning_roadmap']], ['rec_tier3_default']
        )
        self.assertEqual(tiers['3_learning_roadmap'][0]['topic_id'], 'topic_conditionals')

        memory = GraphRepository(UserLearningMemory).first(user_id=self.user_id)
        self.assertIsNotNone(memory)
        self.assertEqual(memory.predicted_overall_band, 6.5)
        self.assertEqual(memory.retention_rate, 0.85)
        self.assertEqual(memory.weak_grammar_topics, ['Conditionals', 'Articles'])
        self.assertEqual(
            memory.remediation_plan,
            {
                'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar',
                'recommended_tasks': [
                    'Complete 1 Sentence Builder exercise focusing on Conditionals',
                    'Review 10 C1 Academic Flashcards',
                ],
            },
        )
        self.assertEqual(
            memory.ai_coach_notes,
            'You are making steady progress! Focus on varied sentence structures in Writing Task 2.',
        )
        tier4 = tiers['4_ai_suggestions']
        self.assertEqual(len(tier4), 1)
        self.assertEqual(tier4[0]['id'], f'rec_tier4_ai_{memory.id}')
        self.assertEqual(
            tier4[0]['title'], 'AI Coach Plan: Task 2 Essay Cohesion & Complex Grammar'
        )
        self.assertEqual(tier4[0]['predicted_overall_band'], 6.5)
        self.assertEqual(
            tier4[0]['recommended_tasks'],
            [
                'Complete 1 Sentence Builder exercise focusing on Conditionals',
                'Review 10 C1 Academic Flashcards',
            ],
        )
        self.assertEqual(
            tier4[0]['metadata'],
            {'retention_rate': 0.85, 'skill_mastery_vector': {}},
        )

        tier5_ids = [item['id'] for item in tiers['5_optional_practice']]
        self.assertIn('rec_tier5_sentence_builder', tier5_ids)
        self.assertLessEqual(len(tier5_ids), 3)
        self.assertEqual(
            data['summary']['total_recommendations'],
            len(data['prioritized_list']),
        )
        self.assertEqual(
            data['summary']['critical_weaknesses_count'],
            len(tiers['1_critical_weaknesses']),
        )
        self.assertEqual(
            data['summary']['optional_practice_count'],
            len(tiers['5_optional_practice']),
        )
        self.assertFalse(UserLearningMemory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(StudentProfile.objects.filter(user_id=self.user_id).exists())

    def test_recommendation_endpoints_require_authentication(self):
        self.assertEqual(self.client.get('/api/v1/recommendations/').status_code, 401)
        self.assertEqual(
            self.client.get('/api/v1/recommendations/prioritized/').status_code, 401
        )
        self.assertEqual(
            self.client.get('/api/v1/content-recommendations/').status_code, 401
        )

    # -- ContentRecommendationEngine / viewset --------------------------

    def test_content_recommendations_use_graph_and_scoring(self):
        user, _ = self._create_user(target_overall_band=9.0, current_level='5.0')

        stage = GraphRepository(CurriculumStage).create(
            id=self.prefix + '_stage',
            stage_level=1,
            title='Unique Stage Title',
            target_band_min=11.0,
            target_band_max=13.0,
        )
        weak_topic = GraphRepository(GrammarTopicModel).create(
            id=self.prefix + '_grammar_weak',
            title='Unique Weak Grammar Topic',
            description='Unique weak grammar description',
            cefr_level='C1',
            order_index=3,
        )
        GraphRepository(UserLearningMemory).create(
            user=user,
            predicted_overall_band=12.0,
            skill_mastery_vector={'vocabulary': 8.0, 'grammar': 8.0, 'reading': 8.0},
            weak_grammar_topics=[weak_topic.id],
            critical_weaknesses=['Unique Weakness'],
            ai_coach_notes='',
            remediation_plan={},
        )

        include_word = GraphRepository(WordBankItem).create(
            word=self.prefix + '_vocab_include', cefr_level='C2'
        )
        mastered_word = GraphRepository(WordBankItem).create(
            word=self.prefix + '_vocab_mastered', cefr_level='C2'
        )
        owned_word = GraphRepository(WordBankItem).create(
            word=self.prefix + '_vocab_owned', cefr_level='C2', owner=user
        )
        wrong_level_word = GraphRepository(WordBankItem).create(
            word=self.prefix + '_vocab_wronglevel', cefr_level='C1'
        )
        GraphRepository(VocabularyMastery).create(
            user=user, word_item=mastered_word, mastery_level=3
        )
        GraphRepository(VocabularyMastery).create(
            user=user, word_item=include_word, mastery_level=2
        )

        reading = GraphRepository(ReadingLessonModel).create(
            id=self.prefix + '_reading',
            title='Unique Content Reading',
            cefr_level='C2',
            passage_text='Unique content passage',
        )
        podcast = GraphRepository(PodcastLessonModel).create(
            id=self.prefix + '_podcast',
            title='Unique Content Podcast',
            topic='Academic',
            duration_seconds=180,
        )
        writing = GraphRepository(WritingPromptModel).create(
            id=self.prefix + '_writing',
            title='Unique Writing Prompt',
            task_type='task_2',
            prompt_text='Unique writing prompt text',
            target_band=9.0,
            cefr_level='C2',
        )
        speaking = GraphRepository(SpeakingPromptModel).create(
            id=self.prefix + '_speaking',
            title='Unique Speaking Prompt',
            part=2,
            prompt_text='Unique speaking prompt text',
            target_band=9.0,
            cefr_level='C2',
        )
        sentence_prompt = GraphRepository(SentenceBuilderPromptModel).create(
            id=self.prefix + '_sentence',
            word_item=include_word,
            prompt_instructions='Unique sentence builder instructions',
            grammar_focus='Unique Grammar Focus',
        )
        mock_paper = GraphRepository(MockExamPaperModel).create(
            id=self.prefix + '_mock',
            title='Unique Mock Paper',
            description='Unique mock description',
        )

        response = self.client.get(
            '/api/v1/content-recommendations/?limit_per_skill=200', **self.headers
        )
        self.assertEqual(response.status_code, 200, response.data)
        data = response.data
        self.assertEqual(
            set(data['user_context'].keys()),
            {'predicted_band', 'target_band', 'current_stage', 'focus_skill', 'weak_areas'},
        )
        self.assertEqual(data['user_context']['predicted_band'], 12.0)
        self.assertEqual(data['user_context']['target_band'], 9.0)
        self.assertEqual(data['user_context']['current_stage'], 'Unique Stage Title')
        self.assertEqual(
            data['user_context']['focus_skill'], 'Writing & Grammar Remediation'
        )
        self.assertEqual(data['user_context']['weak_areas'], ['Unique Weakness'])
        self.assertEqual(data['recommendations'].keys(), {
            'vocabulary',
            'grammar',
            'reading',
            'listening',
            'writing',
            'speaking',
            'sentence_builder',
            'mock_exam',
        })
        recommendations = data['recommendations']
        self.assertEqual(
            data['total_items'], sum(len(items) for items in recommendations.values())
        )
        parsed = datetime.datetime.fromisoformat(
            data['generated_at'].replace('Z', '+00:00')
        )
        self.assertIsNotNone(parsed.tzinfo)

        vocab_ids = [item['id'] for item in recommendations['vocabulary']]
        self.assertIn(str(include_word.id), vocab_ids)
        self.assertNotIn(str(mastered_word.id), vocab_ids)
        self.assertNotIn(str(owned_word.id), vocab_ids)
        self.assertNotIn(str(wrong_level_word.id), vocab_ids)
        vocab_item = next(
            item for item in recommendations['vocabulary'] if item['id'] == str(include_word.id)
        )
        self.assertEqual(vocab_item['title'], self.prefix + '_vocab_include')
        self.assertEqual(vocab_item['cefr_level'], 'C2')
        self.assertEqual(vocab_item['reason'], 'Recommended for your current level')
        self.assertEqual(vocab_item['priority'], 2)

        grammar_item = next(
            item for item in recommendations['grammar'] if item['id'] == weak_topic.id
        )
        self.assertEqual(grammar_item['title'], 'Unique Weak Grammar Topic')
        self.assertEqual(grammar_item['cefr_level'], 'C1')
        self.assertEqual(grammar_item['reason'], 'Targeted practice for weak areas')
        self.assertEqual(grammar_item['priority'], 1)

        reading_item = next(
            item for item in recommendations['reading'] if item['id'] == reading.id
        )
        self.assertEqual(reading_item['cefr_level'], 'C2')
        self.assertEqual(reading_item['reason'], 'Optimal difficulty for reading practice')
        self.assertEqual(reading_item['priority'], 3)

        listening_item = next(
            item for item in recommendations['listening'] if item['id'] == podcast.id
        )
        self.assertIsNone(listening_item['cefr_level'])
        self.assertEqual(listening_item['reason'], 'Listening practice')
        self.assertEqual(listening_item['priority'], 3)

        writing_item = next(
            item for item in recommendations['writing'] if item['id'] == writing.id
        )
        self.assertEqual(writing_item['target_band'], 9.0)
        self.assertEqual(writing_item['reason'], 'Matches your target band')
        self.assertEqual(writing_item['priority'], 3)

        speaking_item = next(
            item for item in recommendations['speaking'] if item['id'] == speaking.id
        )
        self.assertEqual(speaking_item['target_band'], 9.0)
        self.assertEqual(speaking_item['reason'], 'Matches your target band')
        self.assertEqual(speaking_item['priority'], 3)

        sentence_item = next(
            item
            for item in recommendations['sentence_builder']
            if item['id'] == sentence_prompt.id
        )
        self.assertEqual(sentence_item['title'], sentence_prompt.id)
        self.assertEqual(sentence_item['reason'], 'Sentence construction practice')
        self.assertEqual(sentence_item['priority'], 3)

        mock_items = recommendations['mock_exam']
        self.assertLessEqual(len(mock_items), 1)
        for item in mock_items:
            self.assertEqual(item['content_type'], 'mock_exam')
            self.assertEqual(item['reason'], 'Weekly mock exam recommendation')
            self.assertEqual(item['priority'], 1)

        # by_skill serializes items (and fills the declared skill field).
        by_vocab = self.client.get(
            '/api/v1/content-recommendations/by_skill/',
            {'skill': 'vocabulary', 'limit': 200},
            **self.headers,
        )
        self.assertEqual(by_vocab.status_code, 200, by_vocab.data)
        by_vocab_ids = [item['id'] for item in by_vocab.data]
        self.assertIn(str(include_word.id), by_vocab_ids)
        self.assertNotIn(str(mastered_word.id), by_vocab_ids)
        self.assertNotIn(str(owned_word.id), by_vocab_ids)
        self.assertNotIn(str(wrong_level_word.id), by_vocab_ids)
        vocab_payload = next(
            item for item in by_vocab.data if item['id'] == str(include_word.id)
        )
        self.assertEqual(vocab_payload['skill'], 'vocabulary')
        self.assertEqual(vocab_payload['priority'], 2)

        by_writing = self.client.get(
            '/api/v1/content-recommendations/by_skill/',
            {'skill': 'writing', 'limit': 200},
            **self.headers,
        )
        self.assertEqual(by_writing.status_code, 200, by_writing.data)
        self.assertIn(writing.id, [item['id'] for item in by_writing.data])

        by_mock = self.client.get(
            '/api/v1/content-recommendations/by_skill/',
            {'skill': 'mock_exam', 'limit': 200},
            **self.headers,
        )
        self.assertEqual(by_mock.status_code, 200, by_mock.data)
        mock_payload = next(
            item for item in by_mock.data if item['id'] == mock_paper.id
        )
        self.assertEqual(mock_payload['skill'], 'mock_exam')

        next_writing = self.client.get(
            '/api/v1/content-recommendations/next/',
            {'module_type': 'writing'},
            **self.headers,
        )
        self.assertEqual(next_writing.status_code, 200, next_writing.data)
        self.assertIn(next_writing.data['id'], [item['id'] for item in recommendations['writing']])
        self.assertEqual(next_writing.data['skill'], 'writing')

        self.assertFalse(StudentProfile.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(UserLearningMemory.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(VocabularyMastery.objects.filter(user_id=self.user_id).exists())
        self.assertFalse(GrammarTopicModel.objects.filter(pk=weak_topic.id).exists())
        self.assertFalse(CurriculumStage.objects.filter(pk=stage.id).exists())
        self.assertFalse(
            WordBankItem.objects.filter(
                id__in=[
                    include_word.id,
                    mastered_word.id,
                    owned_word.id,
                    wrong_level_word.id,
                ]
            ).exists()
        )
        self.assertFalse(ReadingLessonModel.objects.filter(pk=reading.id).exists())
        self.assertFalse(PodcastLessonModel.objects.filter(pk=podcast.id).exists())
        self.assertFalse(WritingPromptModel.objects.filter(pk=writing.id).exists())
        self.assertFalse(SpeakingPromptModel.objects.filter(pk=speaking.id).exists())
        self.assertFalse(
            SentenceBuilderPromptModel.objects.filter(pk=sentence_prompt.id).exists()
        )
        self.assertFalse(MockExamPaperModel.objects.filter(pk=mock_paper.id).exists())

    def test_content_recommendation_next_and_mock_exam_suppression_use_graph(self):
        user, _ = self._create_user(target_overall_band=-1.0, current_level='5.0')
        writing = GraphRepository(WritingPromptModel).create(
            id=self.prefix + '_writing_next',
            title='Unique Next Writing Prompt',
            task_type='task_2',
            prompt_text='Unique next writing prompt text',
            target_band=-1.0,
        )
        mock_paper = GraphRepository(MockExamPaperModel).create(
            id=self.prefix + '_mock_next',
            title='Unique Next Mock Paper',
        )

        next_writing = self.client.get(
            '/api/v1/content-recommendations/next/',
            {'module_type': 'writing'},
            **self.headers,
        )
        self.assertEqual(next_writing.status_code, 200, next_writing.data)
        self.assertEqual(next_writing.data['id'], writing.id)
        self.assertEqual(next_writing.data['content_type'], 'writing')
        self.assertEqual(next_writing.data['target_band'], -1.0)
        self.assertEqual(next_writing.data['skill'], 'writing')
        self.assertEqual(next_writing.data['priority'], 3)

        by_writing = self.client.get(
            '/api/v1/content-recommendations/by_skill/',
            {'skill': 'writing', 'limit': 5},
            **self.headers,
        )
        self.assertEqual(by_writing.status_code, 200, by_writing.data)
        self.assertEqual([item['id'] for item in by_writing.data], [writing.id])

        engine = ContentRecommendationEngine(user)
        self.assertEqual(
            engine._get_optimal_difficulty_band('vocabulary'), 5.5
        )
        self.assertEqual(engine._get_cefr_for_band(8.5), 'C2')
        self.assertEqual(engine._get_cefr_for_band(7.0), 'C1')
        grammar = engine.recommend_for_skill('grammar', limit=200)
        self.assertIsInstance(grammar, list)
        self.assertTrue(all(item['content_type'] == 'grammar' for item in grammar))
        self.assertIn(
            mock_paper.id,
            [item['id'] for item in engine.recommend_for_skill('mock_exam', limit=200)],
        )

        attempt = GraphRepository(PracticeAttempt).create(
            user=user,
            module_type='mock_exam',
            practice_type='mock_exam',
            skill='reading',
            score=7.0,
            accuracy_rate=80.0,
        )
        self.assertEqual(engine.recommend_for_skill('mock_exam', limit=200), [])
        suppressed = self.client.get(
            '/api/v1/content-recommendations/next/',
            {'module_type': 'mock_exam'},
            **self.headers,
        )
        self.assertEqual(suppressed.status_code, 404)
        self.assertEqual(suppressed.data, {'detail': 'No content available.'})

        GraphRepository(PracticeAttempt).update(
            attempt, created_at=timezone.now() - datetime.timedelta(days=8)
        )
        self.assertIn(
            mock_paper.id,
            [item['id'] for item in engine.recommend_for_skill('mock_exam', limit=200)],
        )

        unknown = self.client.get(
            '/api/v1/content-recommendations/next/',
            {'module_type': 'unknown-skill'},
            **self.headers,
        )
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(unknown.data, {'detail': 'No content available.'})

        self.assertFalse(WritingPromptModel.objects.filter(pk=writing.id).exists())
        self.assertFalse(MockExamPaperModel.objects.filter(pk=mock_paper.id).exists())
        self.assertFalse(PracticeAttempt.objects.filter(user_id=self.user_id).exists())
