from rest_framework import serializers


class ContentRecommendationItemSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    cefr_level = serializers.CharField(required=False, allow_blank=True, allow_null=True)
    target_band = serializers.FloatField(required=False, allow_null=True)
    skill = serializers.CharField()
    reason = serializers.CharField()
    priority = serializers.IntegerField(default=5)
    estimated_minutes = serializers.IntegerField(required=False, default=10)
    metadata = serializers.DictField(required=False, default=dict)


class ContentRecommendationResponseSerializer(serializers.Serializer):
    user_context = serializers.DictField()
    recommendations = serializers.DictField()
    total_items = serializers.IntegerField()
    generated_at = serializers.DateTimeField()
