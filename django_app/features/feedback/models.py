import uuid

from django.conf import settings
from django.db import models


class FeedbackSubmission(models.Model):
    class Category(models.TextChoices):
        FEEDBACK = 'feedback', 'General feedback'
        REPORT = 'report', 'Problem report'
        SUGGESTION = 'suggestion', 'Suggestion'

    class Status(models.TextChoices):
        NEW = 'new', 'New'
        IN_PROGRESS = 'in_progress', 'In progress'
        RESOLVED = 'resolved', 'Resolved'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    gateway_user_id = models.CharField(max_length=255, editable=False)
    request_id = models.UUIDField(editable=False)
    category = models.CharField(max_length=16, choices=Category.choices)
    title = models.CharField(max_length=120)
    message = models.TextField(max_length=4000)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('-created_at', '-id')
        constraints = [
            models.UniqueConstraint(fields=('user', 'request_id'), name='unique_feedback_request'),
        ]
