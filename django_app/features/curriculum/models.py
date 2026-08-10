from django.db import models


class CurriculumStage(models.Model):
    """
    Curriculum progression stage (e.g. Foundation Band 4.0-5.5, Intermediate Band 5.5-6.5, Advanced Band 6.5-7.5, Mastery Band 7.5-9.0).
    """
    id = models.CharField(max_length=50, primary_key=True)  # e.g., 'stage_1', 'foundation'
    stage_level = models.IntegerField(default=1, db_index=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    target_band_min = models.FloatField(default=4.0)
    target_band_max = models.FloatField(default=5.5)
    icon_name = models.CharField(max_length=50, default='school')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['stage_level']

    def __str__(self):
        return f"Stage {self.stage_level}: {self.title} (Band {self.target_band_min}-{self.target_band_max})"


class CurriculumTopicNode(models.Model):
    """
    Curriculum Topic Node representing a structured learning topic within a stage.
    """
    SKILL_CHOICES = [
        ('all', 'All Skills'),
        ('reading', 'Reading'),
        ('listening', 'Listening'),
        ('writing', 'Writing'),
        ('speaking', 'Speaking'),
        ('vocabulary', 'Vocabulary'),
        ('grammar', 'Grammar'),
    ]

    id = models.CharField(max_length=100, primary_key=True)
    stage = models.ForeignKey(CurriculumStage, on_delete=models.CASCADE, related_name='topic_nodes')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    skill_category = models.CharField(max_length=50, choices=SKILL_CHOICES, default='vocabulary')
    order_index = models.IntegerField(default=1)
    cefr_level = models.CharField(max_length=10, default='B2')
    target_band = models.FloatField(default=7.0)
    is_unlocked_by_default = models.BooleanField(default=False)
    prerequisite_node_ids = models.JSONField(default=list)  # List of prerequisite topic node IDs
    learning_objectives = models.JSONField(default=list)
    estimated_minutes = models.IntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'
        ordering = ['stage__stage_level', 'order_index']

    def __str__(self):
        return f"{self.id} - {self.title} ({self.skill_category})"
