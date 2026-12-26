from rest_framework import serializers


class ContentRecommendationItemSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    cefr_level = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    target_band = serializers.FloatField(required=False, allow_null=True)
    skill = serializers.CharField(required=False, allow_blank=True)
    reason = serializers.CharField()
    priority = serializers.IntegerField(default=5)
    estimated_minutes = serializers.IntegerField(required=False, default=10)
    metadata = serializers.DictField(required=False, default=dict)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        # Recommendation engines describe items by content_type and do not
        # always carry a separate skill key; fall back to content_type so the
        # declared response shape stays complete.
        if not data.get('skill'):
            data['skill'] = data.get('content_type') or ''
        return data


class ContentRecommendationResponseSerializer(serializers.Serializer):
    user_context = serializers.DictField()
    recommendations = serializers.DictField()
    total_items = serializers.IntegerField()
    generated_at = serializers.DateTimeField()
