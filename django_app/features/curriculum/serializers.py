from rest_framework import serializers
from .models import CurriculumStage, CurriculumTopicNode


class CurriculumStageSerializer(serializers.ModelSerializer):
    class Meta:
        model = CurriculumStage
        fields = '__all__'


class CurriculumTopicNodeSerializer(serializers.ModelSerializer):
    stage_details = CurriculumStageSerializer(source='stage', read_only=True)
    user_status = serializers.SerializerMethodField()

    class Meta:
        model = CurriculumTopicNode
        fields = [
            'id', 'stage', 'stage_details', 'title', 'description',
            'skill_category', 'order_index', 'cefr_level', 'target_band',
            'is_unlocked_by_default', 'prerequisite_node_ids',
            'learning_objectives', 'estimated_minutes', 'user_status', 'created_at'
        ]

    def get_user_status(self, obj):
        request = self.context.get('request')
        if not request or not hasattr(request, 'user') or not request.user.is_authenticated:
            return {'unlocked': obj.is_unlocked_by_default, 'progress_percentage': 0.0, 'status': 'locked'}
        
        if obj.is_unlocked_by_default:
            return {'unlocked': True, 'progress_percentage': 50.0, 'status': 'in_progress'}
        return {'unlocked': True, 'progress_percentage': 0.0, 'status': 'unlocked'}
