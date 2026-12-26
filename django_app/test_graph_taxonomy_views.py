import os
import uuid
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.test import override_settings
from rest_framework.test import APITestCase

from django_app.features.achievements.models import AchievementModel, UserAchievementModel
from django_app.features.curriculum.models import CurriculumStage, CurriculumTopicNode
from django_app.shared.graph import get_graph_client, graph_backend_enabled, row_key
from django_app.shared.graph_repository import GraphRepository

User = get_user_model()


@skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@override_settings(GATEWAY_SECRET='graph-taxonomy-test-secret')
class GraphTaxonomyViewTests(APITestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')

        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.email = f'graph-taxonomy-{self.suffix}@example.invalid'
        self.headers = {
            'HTTP_X_USER_ID': str(self.user_id),
            'HTTP_X_USER_EMAIL': self.email,
            'HTTP_X_USER_ROLE': 'student',
            'HTTP_X_GATEWAY_SECRET': 'graph-taxonomy-test-secret',
        }
        self.addCleanup(lambda: User.objects.filter(pk=self.user_id).delete())
        self.keys = []
        self.addCleanup(self._cleanup_graph)

    def _cleanup_graph(self):
        # Also remove prefix-matched rows so a failure before a key is appended
        # to self.keys cannot leave test data in Aura.
        get_graph_client().query(
            "MATCH (n:Row) WHERE n._key IN $keys "
            "OR n._key CONTAINS $achievement_prefix "
            "OR n._key CONTAINS $stage_prefix "
            "OR n._key CONTAINS $node_prefix "
            "OR n.email STARTS WITH $email_prefix "
            "DETACH DELETE n",
            {
                'keys': self.keys,
                'achievement_prefix': 'neo4j-achievement-' + self.suffix,
                'stage_prefix': 'neo4j-stage-' + self.suffix,
                'node_prefix': 'neo4j-node-',
                'email_prefix': 'graph-taxonomy-',
            },
        )
        get_graph_client().query(
            "MATCH (s:Sequence) WHERE s.table IN "
            "['django_app_userachievementmodel'] DELETE s"
        )

    def test_achievements_include_nested_achievement_from_graph(self):
        GraphRepository(User).create(
            id=self.user_id,
            email=self.email,
            username='graph_taxonomy_' + self.suffix,
            password='test-only',
        )
        achievement_id = 'neo4j-achievement-' + self.suffix
        achievement = GraphRepository(AchievementModel).create(
            id=achievement_id,
            title='Graph Achievement',
            description='Unlocked through Aura.',
            badge_icon='trophy',
            category='general',
            required_points=10,
        )
        user_achievement = GraphRepository(UserAchievementModel).create(
            user_id=self.user_id,
            achievement=achievement,
        )
        for key in (
            row_key('django_app_user', [str(self.user_id)]),
            row_key('django_app_achievementmodel', [achievement_id]),
            row_key('django_app_userachievementmodel', [user_achievement.id]),
        ):
            self.keys.append(key)

        response = self.client.get('/api/v1/achievements/', **self.headers)

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 1)
        item = response.data['results'][0]
        self.assertEqual(item['achievement'], achievement_id)
        self.assertEqual(item['achievement_details']['title'], 'Graph Achievement')
        self.assertEqual(item['achievement_details']['category'], 'general')
        self.assertEqual(UserAchievementModel.objects.count(), 0)

    def test_curriculum_list_detail_roadmap_and_unlock_use_graph(self):
        stage_id = 'neo4j-stage-' + self.suffix
        node_ids = ['neo4j-node-a-' + self.suffix, 'neo4j-node-b-' + self.suffix]
        stage = GraphRepository(CurriculumStage).create(
            id=stage_id,
            stage_level=9,
            title='Graph Stage',
            description='Stage used for graph view validation.',
            target_band_min=4.0,
            target_band_max=5.0,
            icon_name='school',
        )
        nodes = []
        for index, node_id in enumerate(node_ids, 1):
            nodes.append(GraphRepository(CurriculumTopicNode).create(
                id=node_id,
                stage=stage,
                title=f'Graph Node {index}',
                description='Curriculum node from Aura.',
                skill_category='vocabulary',
                order_index=index,
                cefr_level='B2',
                target_band=5.0,
                is_unlocked_by_default=index == 1,
                learning_objectives=['Objective one'],
            ))
        self.keys.append(row_key('django_app_curriculumstage', [stage_id]))
        self.keys.extend(row_key('django_app_curriculumtopicnode', [node.id]) for node in nodes)

        listed = self.client.get(
            '/api/v1/curriculum/topics/',
            {'stage': stage_id, 'skill': 'vocabulary', 'cefr': 'b2'},
            **self.headers,
        )
        self.assertEqual(listed.status_code, 200, listed.data)
        self.assertEqual(listed.data['count'], 2)
        self.assertEqual(listed.data['results'][0]['id'], nodes[0].id)
        self.assertEqual(listed.data['results'][0]['stage_details']['title'], 'Graph Stage')
        self.assertEqual(listed.data['results'][0]['stage_details']['id'], stage_id)

        detail = self.client.get(f'/api/v1/curriculum/topics/{nodes[0].id}/', **self.headers)
        self.assertEqual(detail.status_code, 200, detail.data)
        self.assertEqual(detail.data['stage_details']['stage_level'], 9)

        roadmap = self.client.get('/api/v1/curriculum/topics/roadmap/', **self.headers)
        self.assertEqual(roadmap.status_code, 200, roadmap.data)
        stage_entry = next(item for item in roadmap.data['roadmap'] if item['stage_id'] == stage_id)
        self.assertEqual([node['id'] for node in stage_entry['nodes']], node_ids)
        self.assertEqual(stage_entry['nodes'][0]['stage_details']['title'], 'Graph Stage')

        unlocked = self.client.post(
            f'/api/v1/curriculum/topics/{nodes[1].id}/unlock/', format='json', **self.headers
        )
        self.assertEqual(unlocked.status_code, 200, unlocked.data)
        self.assertEqual(unlocked.data['node_id'], nodes[1].id)
        self.assertTrue(unlocked.data['unlocked'])
        self.assertEqual(CurriculumTopicNode.objects.count(), 0)
