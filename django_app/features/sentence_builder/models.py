import uuid
from django.db import models
from django_app.features.identity.models import User
from django_app.features.vocabulary.models import WordBankItem


class SentenceBuilderPromptModel(models.Model):
    """
    Target vocabulary sentence construction prompt.
    """
    id = models.CharField(max_length=100, primary_key=True)
    word_item = models.ForeignKey(WordBankItem, on_delete=models.CASCADE)
    target_meaning_index = models.IntegerField(default=0)
    prompt_instructions = models.TextField()
    grammar_focus = models.CharField(max_length=100, default='Complex Sentences')

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"SentenceBuilderPrompt: {self.id} ({self.grammar_focus})"


class SentenceBuilderSubmissionModel(models.Model):
    """
    User sentence builder attempt with AI feedback.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sentence_submissions')
    prompt = models.ForeignKey(SentenceBuilderPromptModel, on_delete=models.CASCADE)
    user_sentence = models.TextField()
    is_correct = models.BooleanField(default=True)
    grammar_score = models.FloatField(default=100.0)
    ai_feedback = models.JSONField(default=dict)  # Suggestions, alternative band 8 expressions
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.user.username} - {self.prompt.id}"
