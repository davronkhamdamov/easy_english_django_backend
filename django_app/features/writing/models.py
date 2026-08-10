from django.db import models


class WritingPromptModel(models.Model):
    """
    First-class writing task prompts (Task 1 / Task 2).
    """
    id = models.CharField(max_length=255, primary_key=True)
    title = models.CharField(max_length=255)
    task_type = models.CharField(max_length=50, choices=[('task_1', 'Task 1'), ('task_2', 'Task 2')])
    prompt_text = models.TextField()
    sample_response = models.TextField(blank=True, null=True)
    cefr_level = models.CharField(max_length=10, blank=True, null=True)
    target_band = models.FloatField(blank=True, null=True)
    category = models.CharField(max_length=100, blank=True, null=True)
    tags = models.JSONField(default=list, blank=True)
    locale = models.CharField(max_length=10, default='en')
    version = models.IntegerField(default=1)
    is_premium = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)
    estimated_minutes = models.IntegerField(default=40)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} ({self.task_type})"
