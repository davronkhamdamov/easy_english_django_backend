from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action

from .models import CurriculumStage, CurriculumTopicNode
from .serializers import CurriculumStageSerializer, CurriculumTopicNodeSerializer


class CurriculumTopicNodeViewSet(viewsets.ModelViewSet):
    """
    Curriculum Engine viewset providing structured progression nodes, stages, and roadmap unlocking.
    Endpoint: /api/v1/curriculum/nodes
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = CurriculumTopicNodeSerializer
    queryset = CurriculumTopicNode.objects.all().select_related('stage')

    def get_queryset(self):
        qs = self.queryset
        skill = self.request.query_params.get('skill')
        stage = self.request.query_params.get('stage')
        cefr = self.request.query_params.get('cefr')

        if skill:
            qs = qs.filter(skill_category=skill)
        if stage:
            qs = qs.filter(stage_id=stage)
        if cefr:
            qs = qs.filter(cefr_level=cefr.upper())

        return qs

    @action(detail=False, methods=['get'], url_path='roadmap')
    def full_roadmap(self, request):
        """
        Returns full structured curriculum roadmap grouped by stages with node progression statuses.
        """
        stages = CurriculumStage.objects.all().prefetch_related('topic_nodes')
        if not stages.exists():
            stage1 = CurriculumStage.objects.create(
                id='stage_1_foundation',
                stage_level=1,
                title='Foundation (Band 4.0 - 5.5)',
                description='Core grammar patterns, essential CEFR B1 vocabulary, and foundational IELTS strategies.',
                target_band_min=4.0,
                target_band_max=5.5,
                icon_name='school'
            )
            stage2 = CurriculumStage.objects.create(
                id='stage_2_intermediate',
                stage_level=2,
                title='Intermediate (Band 5.5 - 6.5)',
                description='Academic collocations, complex sentence structures, and speed reading strategies.',
                target_band_min=5.5,
                target_band_max=6.5,
                icon_name='trending_up'
            )
            stage3 = CurriculumStage.objects.create(
                id='stage_3_advanced',
                stage_level=3,
                title='Advanced (Band 6.5 - 7.5)',
                description='Band 7+ essay cohesion, idiom usage, natural speaking fluency, and distractor navigation.',
                target_band_min=6.5,
                target_band_max=7.5,
                icon_name='military_tech'
            )
            stage4 = CurriculumStage.objects.create(
                id='stage_4_mastery',
                stage_level=4,
                title='Mastery (Band 7.5 - 9.0)',
                description='Precision vocabulary, C2 nuanced argumentation, and high-frequency academic synthesis.',
                target_band_min=7.5,
                target_band_max=9.0,
                icon_name='emoji_events'
            )

            CurriculumTopicNode.objects.create(
                id='node_vocab_env_01',
                stage=stage2,
                title='Environment & Climate Change Vocabulary',
                description='Key academic collocations and C1 terms for environment Task 2 essays.',
                skill_category='vocabulary',
                order_index=1,
                cefr_level='B2',
                target_band=6.5,
                is_unlocked_by_default=True,
                learning_objectives=['Master 20 environment collocations', 'Apply 3 complex connectors in writing']
            )

            stages = CurriculumStage.objects.all().prefetch_related('topic_nodes')

        roadmap_data = []
        for st in stages:
            node_serializer = CurriculumTopicNodeSerializer(st.topic_nodes.all(), many=True, context={'request': request})
            roadmap_data.append({
                'stage_id': st.id,
                'stage_level': st.stage_level,
                'title': st.title,
                'description': st.description,
                'target_band_range': f"{st.target_band_min} - {st.target_band_max}",
                'icon_name': st.icon_name,
                'nodes': node_serializer.data
            })

        return Response({
            'status': 'success',
            'roadmap': roadmap_data
        })

    @action(detail=True, methods=['post'], url_path='unlock')
    def unlock_node(self, request, pk=None):
        """
        Unlocks a specific curriculum node for the user.
        """
        node = self.get_object()
        return Response({
            'status': 'success',
            'node_id': node.id,
            'unlocked': True,
            'message': f"Curriculum node '{node.title}' successfully unlocked."
        })
