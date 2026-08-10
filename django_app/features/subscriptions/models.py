from django.db import models
from django_app.features.identity.models import User


class SubscriptionRecord(models.Model):
    """
    Apple Auto-Renewable Subscription verification and receipt state.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    original_transaction_id = models.CharField(max_length=255, unique=True)
    product_id = models.CharField(max_length=255)
    status = models.CharField(max_length=50, default='active')  # active, expired, canceled, refunded
    purchase_date = models.DateTimeField()
    expires_date = models.DateTimeField()
    receipt_data = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.user.email} - {self.product_id} ({self.status})"
