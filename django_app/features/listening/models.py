from django.db import models


class PodcastLessonModel(models.Model):
    """
    Short IELTS podcast lesson with interactive transcripts & word explanations.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    topic = models.CharField(max_length=100, default='Academic')
    audio_url = models.URLField()
    duration_seconds = models.IntegerField(default=180)
    transcript_segments = models.JSONField(default=list)  # [{start: 0.0, end: 4.5, text: "...", target_words: [...]}]
    vocabulary_notes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} ({self.topic})"
