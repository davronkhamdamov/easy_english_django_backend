from rest_framework import serializers
from .models import SubscriptionRecord


class SubscriptionVerificationSerializer(serializers.Serializer):
    receipt_data = serializers.CharField(required=True)
    original_transaction_id = serializers.CharField(required=False, allow_blank=True)


class SubscriptionRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionRecord
        fields = '__all__'
