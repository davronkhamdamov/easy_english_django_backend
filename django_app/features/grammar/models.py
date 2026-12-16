from django.db import models
from django_app.features.identity.models import User


class GrammarLessonCategoryModel(models.Model):
    """A user-managed bucket that groups related grammar and IELTS lessons."""
    id = models.SlugField(max_length=50, primary_key=True)
    name = models.CharField(max_length=120, unique=True)
    description = models.TextField(blank=True, default='')
    icon_name = models.CharField(max_length=50, default='book')
    order_index = models.PositiveIntegerField(default=1)

    class Meta:
        app_label = 'django_app'
        ordering = ['order_index', 'name']

    def __str__(self):
        return self.name


class GrammarMistakeHistory(models.Model):
    """
    Aggregates long-term grammar mistakes detected across Writing, Speaking, Sentence Builder, and Exercises.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='grammar_mistakes')
    category = models.CharField(max_length=100)  # e.g., "Subject-Verb Agreement", "Articles", "Conditionals"
    source_module = models.CharField(max_length=50, default='writing')  # writing, speaking, sentence_builder, grammar
    original_text = models.TextField()
    corrected_text = models.TextField()
    explanation = models.TextField()
    occurrence_count = models.IntegerField(default=1)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    is_resolved = models.BooleanField(default=False)

    class Meta:
        app_label = 'django_app'
        indexes = [
            models.Index(fields=['user', 'is_resolved']),
            models.Index(fields=['user', 'category']),
        ]


    def __str__(self):
        return f"{self.user.email} - {self.category} ({self.occurrence_count}x)"


class GrammarTopicModel(models.Model):
    """
    Grammar topic in adaptive roadmap graph with rich DSRichMarkdown lesson support.
    """
    id = models.CharField(max_length=100, primary_key=True)
    type = models.CharField(max_length=50, default='grammar', db_index=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, default='')
    category = models.CharField(max_length=100, default='General Grammar', blank=True)
    cefr_level = models.CharField(max_length=10, default='B1')
    order_index = models.IntegerField(default=1)
    prerequisite_ids = models.JSONField(default=list)
    icon_name = models.CharField(max_length=50, default='book')
    markdown_content = models.TextField(blank=True, default='')
    rules_data = models.JSONField(default=list)
    exercises_data = models.JSONField(default=list)

    class Meta:
        app_label = 'django_app'

    @property
    def rules(self):
        return self.rules_data or []

    @property
    def exercises(self):
        return self.exercises_data or []

    def __str__(self):
        return f"{self.title} ({self.cefr_level})"


class UserGrammarTopicProgress(models.Model):
    """
    User mastery progress per grammar topic.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='grammar_progress')
    topic = models.ForeignKey(GrammarTopicModel, on_delete=models.CASCADE)
    status = models.CharField(max_length=20, default='locked')
    mastery_percentage = models.FloatField(default=0.0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        app_label = 'django_app'
        unique_together = ('user', 'topic')

    def __str__(self):
        return f"{self.user.username} - {self.topic.title} ({self.status})"


class GrammarBreakdown(models.Model):
    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        PUBLISHED = 'published', 'Published'
        ARCHIVED = 'archived', 'Archived'

    id = models.SlugField(max_length=64, primary_key=True)
    title = models.CharField(max_length=200)
    topic = models.CharField(max_length=120, db_index=True, blank=True)
    tense = models.CharField(max_length=64, db_index=True, blank=True)
    cefr_level = models.CharField(max_length=2, db_index=True, blank=True)
    draft = models.JSONField()
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT, db_index=True)
    version = models.PositiveIntegerField(default=1)
    published_version = models.PositiveIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', 'id']


class GrammarBreakdownRevision(models.Model):
    breakdown = models.ForeignKey(GrammarBreakdown, on_delete=models.CASCADE, related_name='revisions')
    version = models.PositiveIntegerField()
    content = models.JSONField()
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['breakdown', 'version'], name='grammar_breakdown_version_unique'),
        ]


class GrammarLessonBreakdown(models.Model):
    lesson = models.ForeignKey(GrammarTopicModel, on_delete=models.CASCADE, related_name='grammar_references')
    breakdown = models.ForeignKey(GrammarBreakdown, on_delete=models.PROTECT, related_name='lesson_references')
    revision = models.ForeignKey(GrammarBreakdownRevision, on_delete=models.PROTECT)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['lesson', 'breakdown'], name='grammar_lesson_breakdown_unique'),
        ]
