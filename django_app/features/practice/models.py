import uuid
from django.db import models
from django_app.features.identity.models import User


class PracticeContent(models.Model):
    """Published, server-managed learning content.

    Module-specific fields live in ``payload`` so new exercise types can be
    published without a mobile release. The mobile API receives a flattened
    representation through ``as_payload``.
    """
    id = models.CharField(max_length=100, primary_key=True)
    module = models.CharField(max_length=50, db_index=True)
    title = models.CharField(max_length=255)
    difficulty = models.CharField(max_length=50, blank=True, default='')
    payload = models.JSONField(default=dict)
    is_published = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['module', 'title', 'id']

    def as_payload(self):
        return {
            **(self.payload or {}),
            'id': self.id,
            'module': self.module,
            'title': self.title,
            'difficulty': self.difficulty,
            'is_published': self.is_published,
        }

    def __str__(self):
        return f'{self.module}: {self.title}'


class PracticeAttempt(models.Model):
    """
    Unified practice attempt ledger across all learning modules.
    Standardized tracking for real-time progress, accuracy rates, band scores, and weakness analysis.
    """
    PRACTICE_TYPES = [
        ('reading', 'Reading Passage Practice'),
        ('listening', 'Listening Practice'),
        ('writing', 'Writing Essay Practice'),
        ('speaking', 'Speaking Audio Practice'),
        ('grammar', 'Grammar Exercise'),
        ('flashcard', 'Vocabulary Flashcard'),
        ('sentence_builder', 'Sentence Construction'),
        ('mock_exam', 'Mock Exam Paper/Section'),
        ('diagnostic', 'Placement Diagnostic Test'),
        ('podcast', 'Podcast Audio Comprehension'),
    ]

    SKILL_CHOICES = [
        ('reading', 'Reading'),
        ('listening', 'Listening'),
        ('writing', 'Writing'),
        ('speaking', 'Speaking'),
        ('grammar', 'Grammar'),
        ('vocabulary', 'Vocabulary'),
        ('overall', 'Overall'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='practice_attempts')
    module_type = models.CharField(max_length=50, choices=PRACTICE_TYPES, default='reading', db_index=True)
    practice_type = models.CharField(max_length=50, choices=PRACTICE_TYPES, default='reading', db_index=True)
    skill = models.CharField(max_length=50, choices=SKILL_CHOICES, default='reading', db_index=True)
    score = models.FloatField()
    max_score = models.FloatField(default=10.0)
    accuracy_rate = models.FloatField(default=0.0)  # Percentage 0.0 to 100.0
    band_score = models.FloatField(null=True, blank=True)  # Estimated IELTS band (0.0 - 9.0)
    correct_answers = models.IntegerField(default=0)
    total_questions = models.IntegerField(default=0)
    time_spent_seconds = models.IntegerField(default=0)
    weakness_tags = models.JSONField(default=list)  # e.g. ["Conditionals", "True/False/Not Given"]
    metadata = models.JSONField(default=dict)
    client_event_id = models.UUIDField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['-created_at', '-id']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['user', 'module_type']),
            models.Index(fields=['user', 'skill']),
        ]
        constraints = [
            models.CheckConstraint(
                check=models.Q(time_spent_seconds__gte=0, time_spent_seconds__lte=86400),
                name='practice_duration_24h_chk',
            ),
            models.UniqueConstraint(
                fields=['user', 'client_event_id'],
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_practice_client_event',
            ),
        ]


    def save(self, *args, **kwargs):
        if self.practice_type and not self.module_type:
            self.module_type = self.practice_type
        elif self.module_type and not self.practice_type:
            self.practice_type = self.module_type

        if self.max_score and self.max_score > 0:
            self.accuracy_rate = round(float(self.score / self.max_score) * 100.0, 2)

        super().save(*args, **kwargs)

    @classmethod
    def log_attempt(cls, *args, **kwargs):
        """
        Delegates to PracticeAttemptService.log_attempt for backwards compatibility.
        """
        from .services import PracticeAttemptService
        return PracticeAttemptService.log_attempt(*args, **kwargs)

    def __str__(self):
        return f"{self.user.email} - {self.practice_type} ({self.accuracy_rate}% accuracy)"
