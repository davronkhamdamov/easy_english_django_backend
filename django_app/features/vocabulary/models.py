import uuid
from django.db import models
from django.utils import timezone
from django_app.features.identity.models import User


class WordBankItem(models.Model):
    """
    Comprehensive Word Bank vocabulary item.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    word = models.CharField(max_length=100, db_index=True)
    phonetic = models.CharField(max_length=100, blank=True)
    cefr_level = models.CharField(max_length=10, default='B2')  # A1, A2, B1, B2, C1, C2
    meanings = models.JSONField(default=list)  # List of definitions per part of speech
    word_family = models.JSONField(default=list)  # Noun, Verb, Adjective, Adverb forms
    collocations = models.JSONField(default=list)  # High-frequency IELTS collocations
    synonyms = models.JSONField(default=list)  # List of synonyms
    antonyms = models.JSONField(default=list)  # List of antonyms
    grammatical_forms = models.JSONField(default=list)  # Inflections & derived forms
    idioms = models.JSONField(default=list)  # Common idioms containing the word
    phrasal_verbs = models.JSONField(default=list)  # Related phrasal verbs
    examples = models.JSONField(default=list)  # Contextual usage sentences
    audio_url = models.URLField(blank=True, null=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['word', 'id']


    def __str__(self):
        return f"{self.word} ({self.cefr_level})"


class VocabularyMastery(models.Model):
    """
    Tracks user spaced-repetition progress per Word Bank item and meaning index using SM-2 metadata.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='vocabulary_mastery')
    word_item = models.ForeignKey(WordBankItem, on_delete=models.CASCADE)
    meaning_index = models.IntegerField(default=0)  # Granular SM-2 stage per sense/meaning
    mastery_level = models.IntegerField(default=0)  # 0 to 5 (Spaced repetition stage)
    easiness_factor = models.FloatField(default=2.5)  # SM-2 EF >= 1.3
    repetition_count = models.IntegerField(default=0)  # SM-2 n count
    interval_days = models.IntegerField(default=0)  # SM-2 interval I in days
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    next_review_at = models.DateTimeField(default=timezone.now)
    times_reviewed = models.IntegerField(default=0)
    times_correct = models.IntegerField(default=0)

    class Meta:
        app_label = 'django_app'
        unique_together = ('user', 'word_item', 'meaning_index')
        indexes = [
            models.Index(fields=['user', 'next_review_at']),
            models.Index(fields=['user', 'mastery_level']),
        ]


    def __str__(self):
        return f"{self.user.username} - {self.word_item.word} (Mastery: {self.mastery_level})"


class VocabularyKnowledgeNode(models.Model):
    """
    Node in the Vocabulary Knowledge Graph, linking WordBank items to Curriculum topics and skill prompts.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    word_item = models.OneToOneField(WordBankItem, on_delete=models.CASCADE, related_name='knowledge_node')
    topic_node = models.ForeignKey('django_app.CurriculumTopicNode', on_delete=models.SET_NULL, null=True, blank=True, related_name='vocab_nodes')
    cefr_level = models.CharField(max_length=10, default='B2', db_index=True)
    frequency_score = models.FloatField(default=0.5, help_text="IELTS exam frequency score 0.0-1.0")
    semantic_category = models.CharField(max_length=100, default='Academic', db_index=True)
    collocation_weight = models.FloatField(default=1.0)
    mastery_threshold = models.FloatField(default=80.0)

    # Connections to skill prompts
    reading_lessons = models.ManyToManyField('django_app.ReadingLessonModel', blank=True, related_name='connected_vocab_nodes')
    listening_lessons = models.ManyToManyField('django_app.PodcastLessonModel', blank=True, related_name='connected_vocab_nodes')
    sentence_builder_prompts = models.ManyToManyField('django_app.SentenceBuilderPromptModel', blank=True, related_name='connected_vocab_nodes')
    writing_prompts = models.JSONField(default=list, blank=True, help_text="List of tagged Writing Task 1/2 prompts")
    speaking_prompts = models.JSONField(default=list, blank=True, help_text="List of tagged Speaking Part 1/2/3 prompts")

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"VocabNode: {self.word_item.word} ({self.cefr_level})"


class VocabularyEdge(models.Model):
    """
    Directed relationship / edge connecting two VocabularyKnowledgeNodes in the Knowledge Graph.
    """
    RELATION_CHOICES = [
        ('synonym', 'Synonym'),
        ('antonym', 'Antonym'),
        ('collocation', 'Collocation'),
        ('word_family', 'Word Family'),
        ('semantic_cluster', 'Semantic Cluster'),
        ('prerequisite', 'Prerequisite'),
        ('topic_related', 'Topic Related'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source_node = models.ForeignKey(VocabularyKnowledgeNode, on_delete=models.CASCADE, related_name='outgoing_edges')
    target_node = models.ForeignKey(VocabularyKnowledgeNode, on_delete=models.CASCADE, related_name='incoming_edges')
    relation_type = models.CharField(max_length=50, choices=RELATION_CHOICES, default='topic_related')
    weight = models.FloatField(default=1.0, help_text="Relationship strength or similarity score")
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        app_label = 'django_app'
        unique_together = ('source_node', 'target_node', 'relation_type')

    def __str__(self):
        return f"{self.source_node.word_item.word} --[{self.relation_type}]--> {self.target_node.word_item.word}"
