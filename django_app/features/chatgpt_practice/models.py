import uuid

from django.conf import settings
from django.db import models


class ChatGPTPracticeSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    content = models.JSONField()
    prompt = models.TextField()
    report = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    imported_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        app_label = 'django_app'


class ChatGPTLearningState(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    kind = models.CharField(max_length=10, choices=[('vocabulary', 'Vocabulary'), ('grammar', 'Grammar')])
    item_key = models.CharField(max_length=220)
    label = models.CharField(max_length=200)
    word = models.ForeignKey('django_app.WordBankItem', null=True, blank=True, on_delete=models.SET_NULL)
    topic = models.ForeignKey('django_app.GrammarTopicModel', null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=8, choices=[('learning', 'Learning'), ('learned', 'Learned')])
    latest_session = models.ForeignKey(ChatGPTPracticeSession, on_delete=models.CASCADE)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        constraints = [
            models.UniqueConstraint(fields=['user', 'kind', 'item_key'], name='unique_chatgpt_learning_item'),
        ]
