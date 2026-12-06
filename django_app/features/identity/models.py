import uuid
from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """
    Core User identity model.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    is_premium = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'


class StudentProfile(models.Model):
    """
    Detailed profile storing learning preferences and target scores.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    target_overall_band = models.FloatField(default=7.0)
    target_reading_band = models.FloatField(default=7.0)
    target_listening_band = models.FloatField(default=7.0)
    target_writing_band = models.FloatField(default=7.0)
    target_speaking_band = models.FloatField(default=7.0)
    current_level = models.CharField(max_length=20, default='Intermediate')
    exam_date = models.DateField(null=True, blank=True)
    daily_goal_minutes = models.IntegerField(default=30)
    last_active_date = models.DateField(null=True, blank=True)
    weekly_active_days = models.JSONField(default=list)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"Profile for {self.user.username}"


class TelegramMembershipLink(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    telegram_user_id = models.PositiveBigIntegerField(null=True, unique=True)
    challenge = models.CharField(max_length=32, null=True, unique=True)
    challenge_expires_at = models.DateTimeField(null=True)
    last_left_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = 'django_app'
