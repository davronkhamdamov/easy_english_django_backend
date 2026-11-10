import uuid
from django.db import models
from django_app.features.identity.models import User


class DailyQuestRecord(models.Model):
    """
    Dedicated ledger recording each user's assigned daily quest for a given date.
    Strictly enforces either 1 reading test OR 1 listening test per day.
    """
    QUEST_TYPES = [
        ('reading', 'Reading Test'),
        ('listening', 'Listening Test'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='daily_quests')
    date = models.DateField(db_index=True)
    quest_type = models.CharField(max_length=20, choices=QUEST_TYPES, default='reading')
    title = models.CharField(max_length=150)
    subtitle = models.CharField(max_length=255)
    target_id = models.CharField(max_length=100, blank=True, default='')
    action_route = models.CharField(max_length=100, default='/reading')
    is_completed = models.BooleanField(default=False)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        unique_together = ('user', 'date')
        ordering = ['-date']

    def __str__(self):
        return f"{self.user.username} - {self.date}: {self.title} ({'Done' if self.is_completed else 'Pending'})"


class UserStreak(models.Model):
    """
    User streak state tracking consecutive active days and streak freezes.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='streak')
    current_streak = models.IntegerField(default=0)
    longest_streak = models.IntegerField(default=0)
    last_active_date = models.DateField(null=True, blank=True)
    streak_freeze_count = models.IntegerField(default=1)
    last_freeze_date = models.DateField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.user.username}: {self.current_streak} days streak (freeze: {self.streak_freeze_count})"


class DailyQuestSchedule(models.Model):
    """
    Administrative schedule specifying the exact Reading or Listening quest
    assigned to all users on a given calendar date.
    If no schedule is defined for a day, DailyQuestService falls back
    to the automated alternating parity rule.
    """
    date = models.DateField(primary_key=True, db_index=True)
    quest_type = models.CharField(max_length=20, choices=DailyQuestRecord.QUEST_TYPES, default='reading')
    title = models.CharField(max_length=200)
    subtitle = models.CharField(max_length=255, blank=True, default='')
    target_id = models.CharField(max_length=100, blank=True, default='')
    action_route = models.CharField(max_length=100, default='/reading')
    difficulty = models.CharField(max_length=50, default='medium')
    duration_mins = models.IntegerField(default=15)
    passage_text = models.TextField(blank=True, default='')
    audio_url = models.URLField(max_length=500, blank=True, default='')
    transcript = models.TextField(blank=True, default='')
    questions = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['-date']

    def __str__(self):
        return f"{self.date}: [{self.quest_type.upper()}] {self.title}"
