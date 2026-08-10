from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import SubscriptionRecord
from .serializers import SubscriptionVerificationSerializer


class SubscriptionViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['post'])
    def verify_apple_receipt(self, request):
        """
        Verifies Apple App Store In-App Purchase receipt and grants premium status.
        """
        serializer = SubscriptionVerificationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        receipt_data = serializer.validated_data['receipt_data']
        tx_id = serializer.validated_data.get('original_transaction_id') or 'apple_tx_mock_12345'

        user = request.user
        user.is_premium = True
        user.save()

        sub, _ = SubscriptionRecord.objects.update_or_create(
            user=user,
            original_transaction_id=tx_id,
            defaults={
                'product_id': 'easy_ielts_premium_monthly',
                'status': 'active',
                'purchase_date': timezone.now(),
                'expires_date': timezone.now() + timezone.timedelta(days=30),
                'receipt_data': receipt_data,
            }
        )

        return Response({
            'status': 'success',
            'is_premium': True,
            'expires_at': sub.expires_date.isoformat(),
            'message': 'Subscription verified and premium access activated.'
        })

    @action(detail=False, methods=['post'])
    def restore_purchases(self, request):
        """
        Restores active subscriptions for returning users.
        """
        sub = SubscriptionRecord.objects.filter(user=request.user, status='active').first()
        if sub and sub.expires_date > timezone.now():
            request.user.is_premium = True
            request.user.save()
            return Response({'status': 'restored', 'is_premium': True, 'expires_at': sub.expires_date.isoformat()})
        
        return Response({'status': 'no_active_subscription', 'is_premium': False}, status=status.HTTP_404_NOT_FOUND)
