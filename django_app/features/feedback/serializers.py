from rest_framework import serializers

from .models import FeedbackSubmission


class FeedbackSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = FeedbackSubmission
        fields = ('id', 'category', 'title', 'message', 'status', 'created_at')
        read_only_fields = ('status',)


class AdminFeedbackSerializer(FeedbackSubmissionSerializer):
    class Meta(FeedbackSubmissionSerializer.Meta):
        fields = (*FeedbackSubmissionSerializer.Meta.fields, 'gateway_user_id', 'updated_at')
        read_only_fields = fields


class FeedbackStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=FeedbackSubmission.Status.choices)
