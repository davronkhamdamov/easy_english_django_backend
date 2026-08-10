from rest_framework import serializers


class SearchResultSerializer(serializers.Serializer):
    content_type = serializers.CharField()
    id = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    cefr_level = serializers.CharField(allow_null=True, required=False)
    skill = serializers.CharField()
    relevance_score = serializers.FloatField()
    highlight = serializers.CharField(allow_blank=True, required=False)
    metadata = serializers.DictField()


class SearchResponseSerializer(serializers.Serializer):
    results = SearchResultSerializer(many=True)
    total_count = serializers.IntegerField()
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    query = serializers.CharField()
