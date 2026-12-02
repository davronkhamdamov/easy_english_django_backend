import uuid
from django.db import models
from django.utils import timezone
from django_app.features.identity.models import User


class LearningEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_events')
    event_type = models.CharField(max_length=100, db_index=True)
    module_type = models.CharField(max_length=50, blank=True)
    content_id = models.CharField(max_length=200, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'event_type']),
            models.Index(fields=['user', 'created_at']),
        ]


class LearningActivity(models.Model):
    """A completed non-practice activity used for reliable dashboard totals."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='learning_activities')
    activity_type = models.CharField(max_length=40)
    module_type = models.CharField(max_length=50)
    duration_seconds = models.PositiveIntegerField(default=0)
    client_event_id = models.UUIDField(null=True, blank=True)
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta:
        app_label = 'django_app'
        indexes = [models.Index(fields=['user', 'occurred_at'], name='learnact_user_time_idx')]
        constraints = [
            models.CheckConstraint(
                check=models.Q(duration_seconds__lte=86400),
                name='learn_activity_duration_max',
            ),
            models.UniqueConstraint(
                fields=['user', 'client_event_id'],
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_learn_act_client_event',
            ),
        ]


class AnalyticsDailySummary(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='analytics_summaries')
    date = models.DateField(db_index=True)
    total_practice_attempts = models.IntegerField(default=0)
    total_time_spent_seconds = models.IntegerField(default=0)
    modules_practiced = models.JSONField(default=list)
    skills_practiced = models.JSONField(default=list)
    average_accuracy_rate = models.FloatField(default=0.0)
    best_band_score = models.FloatField(null=True)
    events_count = models.IntegerField(default=0)
    vocabulary_reviewed_count = models.IntegerField(default=0)
    summary_data = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        constraints = [models.UniqueConstraint(fields=['user', 'date'], name='uniq_analytics_user_date')]
