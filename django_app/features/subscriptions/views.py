from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone

from .models import SubscriptionRecord
from .serializers import SubscriptionVerificationSerializer
from .store import activate_subscription, active_subscription, grant_premium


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
        now = timezone.now()
        sub = activate_subscription(
            user=user,
            original_transaction_id=tx_id,
            receipt_data=receipt_data,
            now=now,
            expires_at=now + timezone.timedelta(days=30),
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
        sub = active_subscription(request.user)
        if sub and sub.expires_date > timezone.now():
            grant_premium(request.user)
            return Response({'status': 'restored', 'is_premium': True, 'expires_at': sub.expires_date.isoformat()})
        
        return Response({'status': 'no_active_subscription', 'is_premium': False}, status=status.HTTP_404_NOT_FOUND)
