import uuid
from django.db import models
from django_app.features.identity.models import User


class TestResult(models.Model):
    """
    Stores full mock exam or section-based practice results & AI band evaluations.
    """
    SKILL_CHOICES = [
        ('writing', 'Writing'),
        ('speaking', 'Speaking'),
        ('reading', 'Reading'),
        ('listening', 'Listening'),
        ('full_mock', 'Full Mock Test'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='test_results')
    skill = models.CharField(max_length=20, choices=SKILL_CHOICES)
    overall_band = models.FloatField()
    sub_scores = models.JSONField(default=dict)  # Criteria breakdown (Task Achievement, Lexical, etc.)
    ai_feedback = models.JSONField(default=dict)  # Structured AI examiner suggestions
    user_submission = models.TextField()  # Essay text or speaking transcript
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.user.email} - {self.skill} (Band {self.overall_band})"


class PlacementDiagnosticResult(models.Model):
    """
    Stores diagnostic placement test evaluation, calculated initial band scores, and personalized study schedule.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='placement_results')
    overall_band = models.FloatField()
    grammar_band = models.FloatField()
    vocabulary_band = models.FloatField()
    reading_band = models.FloatField()
    listening_band = models.FloatField()
    cefr_equivalent = models.CharField(max_length=50)  # e.g., "B2 Upper Intermediate"
    target_band = models.FloatField(default=7.5)
    recommended_daily_minutes = models.IntegerField(default=45)
    estimated_weeks_to_target = models.IntegerField(default=8)
    user_answers = models.JSONField(default=dict)  # question_id -> option_index
    skill_breakdown = models.JSONField(default=dict)
    strengths = models.JSONField(default=list)
    weaknesses = models.JSONField(default=list)
    weekly_schedule = models.JSONField(default=list)  # Array of daily study tasks
    key_milestones = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"Diagnostic: {self.user.email} - Band {self.overall_band}"


class MockExamPaperModel(models.Model):
    """
    IELTS Full Mock Exam paper container model.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    exam_type = models.CharField(max_length=50, default='academic')  # academic, general_training
    description = models.TextField(blank=True)
    difficulty = models.CharField(max_length=50, default='Medium')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.title} ({self.exam_type})"


class MockExamSectionModel(models.Model):
    """
    Individual section (Reading, Listening, Writing, Speaking) in a Mock Exam Paper.
    """
    id = models.CharField(max_length=100, primary_key=True)
    paper = models.ForeignKey(MockExamPaperModel, on_delete=models.CASCADE, related_name='sections')
    skill = models.CharField(max_length=50)  # reading, listening, writing, speaking
    title = models.CharField(max_length=200)
    time_limit_minutes = models.IntegerField(default=60)
    passages = models.JSONField(default=list)
    audio_url = models.URLField(null=True, blank=True)
    transcript = models.TextField(null=True, blank=True)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"{self.paper.title} - {self.skill}"


class MockExamQuestionModel(models.Model):
    """
    Question item for reading & listening mock test sections.
    """
    id = models.CharField(max_length=100, primary_key=True)
    section = models.ForeignKey(MockExamSectionModel, on_delete=models.CASCADE, related_name='questions')
    order_index = models.IntegerField(default=1)
    question_type = models.CharField(max_length=50, default='multiple_choice')
    prompt = models.TextField()
    options = models.JSONField(default=list)
    correct_answer = models.CharField(max_length=200)
    explanation = models.TextField(blank=True)
    passage_id = models.CharField(max_length=100, null=True, blank=True)
    section_number = models.IntegerField(default=1)

    class Meta:
        app_label = 'django_app'

    def __str__(self):
        return f"Q{self.order_index} ({self.question_type}) - {self.section.id}"


class MockExamResultModel(models.Model):
    """
    Persisted results for full mock exams or section-based practice, with official IELTS band scores.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='mock_exam_results')
    exam_paper_id = models.CharField(max_length=100)
    exam_title = models.CharField(max_length=200)
    exam_type = models.CharField(max_length=50, default='academic')
    overall_band = models.FloatField()
    reading_band = models.FloatField(default=0.0)
    listening_band = models.FloatField(default=0.0)
    writing_band = models.FloatField(default=0.0)
    speaking_band = models.FloatField(default=0.0)
    reading_raw_score = models.IntegerField(default=0)
    listening_raw_score = models.IntegerField(default=0)
    total_reading_questions = models.IntegerField(default=40)
    total_listening_questions = models.IntegerField(default=40)
    time_taken_seconds = models.IntegerField(default=0)
    client_event_id = models.UUIDField(null=True, blank=True)
    user_answers = models.JSONField(default=dict)
    all_questions = models.JSONField(default=list)
    detailed_feedback = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'django_app'
        indexes = [models.Index(fields=['user', 'created_at'], name='mock_user_created_idx')]
        constraints = [
            models.CheckConstraint(
                check=models.Q(time_taken_seconds__gte=0, time_taken_seconds__lte=86400),
                name='mock_duration_24h_chk',
            ),
            models.UniqueConstraint(
                fields=['user', 'client_event_id'],
                condition=models.Q(client_event_id__isnull=False),
                name='uniq_mock_exam_client_event',
            ),
        ]

    def __str__(self):
        return f"{self.user.email} - {self.exam_title} (Band {self.overall_band})"
