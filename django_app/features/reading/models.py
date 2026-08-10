from django.db import models


class ReadingLessonModel(models.Model):
    """
    Guided Reading Lesson with Skill Pyramid taxonomy (Skimming, Scanning, Detailed Reading, Inference).
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    skill_category = models.CharField(max_length=50, default='skimming')
    cefr_level = models.CharField(max_length=10, default='B2')
    passage_text = models.TextField()
    questions_data = models.JSONField(default=list)  # AI & human curated questions with explanations
    target_word_ids = models.JSONField(default=list)  # Tagged WordBankItem IDs
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} ({self.cefr_level})"
