from rest_framework import serializers


class ContentItemSummarySerializer(serializers.Serializer):
    """
    Unified query results serializer
    """
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField(required=False, allow_blank=True)
    cefr_level = serializers.CharField(required=False, allow_blank=True)
    skill = serializers.CharField(required=False, allow_blank=True)
    category = serializers.CharField(required=False, allow_blank=True)
    is_premium = serializers.BooleanField()
    estimated_minutes = serializers.IntegerField(required=False)
