from django.db import models


class SpeakingPromptModel(models.Model):
    """
    First-class speaking task prompts (Part 1, Part 2, Part 3).
    """
    id = models.CharField(max_length=255, primary_key=True)
    title = models.CharField(max_length=255)
    part = models.IntegerField(choices=[(1, 'Part 1'), (2, 'Part 2'), (3, 'Part 3')])
    prompt_text = models.TextField()
    follow_up_questions = models.JSONField(default=list, blank=True)
    cefr_level = models.CharField(max_length=10, blank=True, null=True)
    target_band = models.FloatField(blank=True, null=True)
    category = models.CharField(max_length=100, blank=True, null=True)
    tags = models.JSONField(default=list, blank=True)
    locale = models.CharField(max_length=10, default='en')
    version = models.IntegerField(default=1)
    is_premium = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    estimated_minutes = models.IntegerField(default=15)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} (Part {self.part})"
