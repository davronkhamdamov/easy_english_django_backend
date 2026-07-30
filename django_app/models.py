"""
Django Data Models for Easy IELTS Platform.
Covers Custom User, Student Profile, Word Bank, Grammar Mistake History, Test Results, Diagnostic Placement Tests, and Subscriptions.
"""

from django.db import models
from django.contrib.auth.models import AbstractUser
from django.utils import timezone
import uuid


class User(AbstractUser):
    """
    Custom User model extending Django AbstractUser.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    is_premium = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['username']

    def __str__(self):
        return self.email


class StudentProfile(models.Model):
    """
    Student learning profile, target scores, and diagnostic info.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    target_overall_band = models.FloatField(default=7.0)
    target_writing_band = models.FloatField(default=7.0)
    target_speaking_band = models.FloatField(default=7.0)
    target_reading_band = models.FloatField(default=7.0)
    target_listening_band = models.FloatField(default=7.0)
    exam_date = models.DateField(null=True, blank=True)
    current_level = models.CharField(max_length=20, default='Intermediate') # Beginner, Intermediate, Advanced
    daily_goal_minutes = models.IntegerField(default=30)
    streak_count = models.IntegerField(default=0)
    last_active_date = models.DateField(null=True, blank=True)
    streak_freeze_count = models.IntegerField(default=1)
    last_freeze_used_date = models.DateField(null=True, blank=True)
    weekly_active_days = models.JSONField(default=list)

    def __str__(self):
        return f"Profile for {self.user.email} (Target: {self.target_overall_band})"


class WordBankItem(models.Model):
    """
    Comprehensive Word Bank vocabulary item.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    word = models.CharField(max_length=100, db_index=True)
    phonetic = models.CharField(max_length=100, blank=True)
    cefr_level = models.CharField(max_length=10, default='B2') # A1, A2, B1, B2, C1, C2
    meanings = models.JSONField(default=list) # List of definitions per part of speech
    word_family = models.JSONField(default=list) # Noun, Verb, Adjective, Adverb forms
    collocations = models.JSONField(default=list) # High-frequency IELTS collocations
    synonyms = models.JSONField(default=list) # List of synonyms
    antonyms = models.JSONField(default=list) # List of antonyms
    grammatical_forms = models.JSONField(default=list) # Inflections & derived forms
    idioms = models.JSONField(default=list) # Common idioms containing the word
    phrasal_verbs = models.JSONField(default=list) # Related phrasal verbs
    examples = models.JSONField(default=list) # Contextual usage sentences
    audio_url = models.URLField(blank=True, null=True)

    def __str__(self):
        return f"{self.word} ({self.cefr_level})"


class VocabularyMastery(models.Model):
    """
    Tracks user spaced-repetition progress per Word Bank item and meaning index using SM-2 algorithm metadata.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='vocabulary_mastery')
    word_item = models.ForeignKey(WordBankItem, on_delete=models.CASCADE)
    meaning_index = models.IntegerField(default=0) # Granular SM-2 stage per sense/meaning
    mastery_level = models.IntegerField(default=0) # 0 to 5 (Spaced repetition stage)
    easiness_factor = models.FloatField(default=2.5) # SM-2 EF >= 1.3
    repetition_count = models.IntegerField(default=0) # SM-2 n count
    interval_days = models.IntegerField(default=0) # SM-2 interval I in days
    last_reviewed_at = models.DateTimeField(null=True, blank=True)
    next_review_at = models.DateTimeField(default=timezone.now)
    times_reviewed = models.IntegerField(default=0)
    times_correct = models.IntegerField(default=0)

    class Meta:
        unique_together = ('user', 'word_item', 'meaning_index')



class GrammarMistakeHistory(models.Model):
    """
    Aggregates long-term grammar mistakes detected across Writing, Speaking, Sentence Builder, and Exercises.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='grammar_mistakes')
    category = models.CharField(max_length=100) # e.g., "Subject-Verb Agreement", "Articles", "Conditionals"
    source_module = models.CharField(max_length=50, default='writing') # writing, speaking, sentence_builder, grammar
    original_text = models.TextField()
    corrected_text = models.TextField()
    explanation = models.TextField()
    occurrence_count = models.IntegerField(default=1)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)
    is_resolved = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user.email} - {self.category} ({self.occurrence_count}x)"


class GrammarTopicModel(models.Model):
    """
    Grammar topic in adaptive roadmap graph.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    description = models.TextField()
    cefr_level = models.CharField(max_length=10, default='B1')
    order_index = models.IntegerField(default=1)
    prerequisite_ids = models.JSONField(default=list)
    icon_name = models.CharField(max_length=50, default='book')
    rules_data = models.JSONField(default=list)
    exercises_data = models.JSONField(default=list)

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
        unique_together = ('user', 'topic')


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
    sub_scores = models.JSONField(default=dict) # Criteria breakdown (Task Achievement, Lexical, etc.)
    ai_feedback = models.JSONField(default=dict) # Structured AI examiner suggestions
    user_submission = models.TextField() # Essay text or speaking transcript
    created_at = models.DateTimeField(auto_now_add=True)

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
    cefr_equivalent = models.CharField(max_length=50) # e.g., "B2 Upper Intermediate"
    target_band = models.FloatField(default=7.5)
    recommended_daily_minutes = models.IntegerField(default=45)
    estimated_weeks_to_target = models.IntegerField(default=8)
    user_answers = models.JSONField(default=dict) # question_id -> option_index
    skill_breakdown = models.JSONField(default=dict)
    strengths = models.JSONField(default=list)
    weaknesses = models.JSONField(default=list)
    weekly_schedule = models.JSONField(default=list) # Array of daily study tasks
    key_milestones = models.JSONField(default=list)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Diagnostic for {self.user.email} - Band {self.overall_band} ({self.cefr_equivalent})"


class SubscriptionRecord(models.Model):
    """
    Apple Auto-Renewable Subscription verification and receipt state.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    original_transaction_id = models.CharField(max_length=255, unique=True)
    product_id = models.CharField(max_length=255)
    status = models.CharField(max_length=50, default='active') # active, expired, canceled, refunded
    purchase_date = models.DateTimeField()
    expires_date = models.DateTimeField()
    receipt_data = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.user.email} - {self.product_id} ({self.status})"


class MockExamPaperModel(models.Model):
    """
    IELTS Full Mock Exam paper container model.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    exam_type = models.CharField(max_length=50, default='academic') # academic, general_training
    description = models.TextField(blank=True)
    difficulty = models.CharField(max_length=50, default='Medium')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.title} ({self.exam_type})"


class MockExamSectionModel(models.Model):
    """
    Individual section (Reading, Listening, Writing, Speaking) in a Mock Exam Paper.
    """
    id = models.CharField(max_length=100, primary_key=True)
    paper = models.ForeignKey(MockExamPaperModel, on_delete=models.CASCADE, related_name='sections')
    skill = models.CharField(max_length=50) # reading, listening, writing, speaking
    title = models.CharField(max_length=200)
    time_limit_minutes = models.IntegerField(default=60)
    passages = models.JSONField(default=list)
    audio_url = models.URLField(null=True, blank=True)
    transcript = models.TextField(null=True, blank=True)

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
    user_answers = models.JSONField(default=dict)
    all_questions = models.JSONField(default=list)
    detailed_feedback = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.email} - {self.exam_title} (Band {self.overall_band})"


class ReadingLessonModel(models.Model):
    """
    Guided Reading Lesson with Skill Pyramid taxonomy (Skimming, Scanning, Detailed Reading, Inference).
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    skill_category = models.CharField(max_length=50, default='skimming')
    cefr_level = models.CharField(max_length=10, default='B2')
    passage_text = models.TextField()
    questions_data = models.JSONField(default=list) # AI & human curated questions with explanations
    target_word_ids = models.JSONField(default=list) # Tagged WordBankItem IDs
    created_at = models.DateTimeField(auto_now_add=True)


class PodcastLessonModel(models.Model):
    """
    Short IELTS podcast lesson with interactive transcripts & word explanations.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    topic = models.CharField(max_length=100, default='Academic')
    audio_url = models.URLField()
    duration_seconds = models.IntegerField(default=180)
    transcript_segments = models.JSONField(default=list) # [{start: 0.0, end: 4.5, text: "...", target_words: [...]}]
    vocabulary_notes = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)


class SentenceBuilderPromptModel(models.Model):
    """
    Target vocabulary sentence construction prompt.
    """
    id = models.CharField(max_length=100, primary_key=True)
    word_item = models.ForeignKey(WordBankItem, on_delete=models.CASCADE)
    target_meaning_index = models.IntegerField(default=0)
    prompt_instructions = models.TextField()
    grammar_focus = models.CharField(max_length=100, default='Complex Sentences')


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
    ai_feedback = models.JSONField(default=dict) # Suggestions, alternative band 8 expressions
    created_at = models.DateTimeField(auto_now_add=True)


class UserLearningMemory(models.Model):
    """
    Long-term educational learning memory generated by Google Antigravity SDK agent for personalized coaching.
    Synthesizes multi-module cognitive performance, skill mastery vectors, retention rates, and 5-tier remediation.
    """
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='learning_memory')
    predicted_overall_band = models.FloatField(default=6.5)
    skill_mastery_vector = models.JSONField(default=dict) # e.g. {"reading": 7.0, "writing": 6.0, "speaking": 6.5, "listening": 7.0, "grammar": 6.0, "vocabulary": 6.5}
    retention_rate = models.FloatField(default=0.85) # Estimated long-term retention rate (0.0 to 1.0)
    weak_grammar_topics = models.JSONField(default=list)
    vocabulary_gaps = models.JSONField(default=list)
    critical_weaknesses = models.JSONField(default=list) # Tier 1 prioritized weaknesses
    scheduled_reviews = models.JSONField(default=list) # Tier 2 spaced repetition review tasks
    remediation_plan = models.JSONField(default=dict)
    long_term_memory = models.JSONField(default=dict) # Synthesized cognitive patterns, error trends, forgetting curve state
    ai_coach_notes = models.TextField(blank=True)
    last_synthesis_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Learning Memory for {self.user.email} (Predicted Band: {self.predicted_overall_band})"


class PracticeAttempt(models.Model):
    """
    Unified practice attempt ledger across all 10 learning modules.
    Standardized tracking for real-time progress, accuracy rates, band scores, and weakness analysis.
    """
    PRACTICE_TYPES = [
        ('reading', 'Reading Passage Practice'),
        ('listening', 'Listening Practice'),
        ('writing', 'Writing Essay Practice'),
        ('speaking', 'Speaking Audio Practice'),
        ('grammar', 'Grammar Exercise'),
        ('flashcard', 'Vocabulary Flashcard'),
        ('sentence_builder', 'Sentence Construction'),
        ('mock_exam', 'Mock Exam Paper/Section'),
        ('diagnostic', 'Placement Diagnostic Test'),
        ('podcast', 'Podcast Audio Comprehension'),
    ]

    SKILL_CHOICES = [
        ('reading', 'Reading'),
        ('listening', 'Listening'),
        ('writing', 'Writing'),
        ('speaking', 'Speaking'),
        ('grammar', 'Grammar'),
        ('vocabulary', 'Vocabulary'),
        ('overall', 'Overall'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='practice_attempts')
    module_type = models.CharField(max_length=50, choices=PRACTICE_TYPES, default='reading', db_index=True)
    practice_type = models.CharField(max_length=50, choices=PRACTICE_TYPES, default='reading', db_index=True)
    skill = models.CharField(max_length=50, choices=SKILL_CHOICES, default='reading', db_index=True)
    score = models.FloatField()
    max_score = models.FloatField(default=10.0)
    accuracy_rate = models.FloatField(default=0.0) # Percentage 0.0 to 100.0
    band_score = models.FloatField(null=True, blank=True) # Estimated IELTS band (0.0 - 9.0)
    correct_answers = models.IntegerField(default=0)
    total_questions = models.IntegerField(default=0)
    time_spent_seconds = models.IntegerField(default=0)
    weakness_tags = models.JSONField(default=list) # e.g. ["Conditionals", "True/False/Not Given"]
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def save(self, *args, **kwargs):
        if self.practice_type and not self.module_type:
            self.module_type = self.practice_type
        elif self.module_type and not self.practice_type:
            self.practice_type = self.module_type

        if self.max_score and self.max_score > 0:
            self.accuracy_rate = round(float(self.score / self.max_score) * 100.0, 2)

        super().save(*args, **kwargs)

    @classmethod
    def log_attempt(cls, *args, **kwargs):
        """
        Delegates to PracticeAttemptService.log_attempt.
        """
        return PracticeAttemptService.log_attempt(*args, **kwargs)

    def __str__(self):
        return f"{self.user.email} - {self.practice_type} ({self.accuracy_rate}% accuracy)"


class PracticeAttemptService:
    """
    Standardized Practice Engine service for logging practice attempts across all 10 practice types
    and updating student progress metrics in real time.
    """
    MODULE_SKILL_MAP = {
        'reading': 'reading',
        'listening': 'listening',
        'writing': 'writing',
        'speaking': 'speaking',
        'grammar': 'grammar',
        'flashcard': 'vocabulary',
        'sentence_builder': 'writing',
        'mock_exam': 'overall',
        'diagnostic': 'overall',
        'podcast': 'listening',
    }

    @classmethod
    def log_attempt(
        cls,
        user: User,
        module_type: str,
        score: float,
        max_score: float = 10.0,
        time_spent_seconds: int = 0,
        skill: str = None,
        band_score: float = None,
        correct_answers: int = 0,
        total_questions: int = 0,
        weakness_tags: list = None,
        metadata: dict = None
    ) -> PracticeAttempt:
        """
        Standardized tracking across all 10 practice types.
        Computes accuracy rates, maps skills, updates student streak and profile activity.
        """
        module_clean = str(module_type).lower().strip()
        
        valid_modules = dict(PracticeAttempt.PRACTICE_TYPES)
        if module_clean not in valid_modules:
            alias_map = {
                'vocab': 'flashcard',
                'vocabulary': 'flashcard',
                'essay': 'writing',
                'audio': 'speaking',
                'sentence': 'sentence_builder',
                'mock': 'mock_exam',
                'placement': 'diagnostic',
                'audio_podcast': 'podcast'
            }
            module_clean = alias_map.get(module_clean, 'reading')

        if not skill:
            skill = cls.MODULE_SKILL_MAP.get(module_clean, 'reading')

        max_score_val = float(max_score) if max_score > 0 else 10.0
        score_val = float(score)
        accuracy_rate = round((score_val / max_score_val) * 100.0, 2)

        if band_score is None:
            if skill in ['reading', 'listening', 'writing', 'speaking', 'overall']:
                band_score = round(min(9.0, max(4.0, 4.0 + (accuracy_rate / 100.0) * 5.0)) * 2) / 2.0

        if weakness_tags is None:
            weakness_tags = []
        if metadata is None:
            metadata = {}

        attempt = PracticeAttempt.objects.create(
            user=user,
            module_type=module_clean,
            practice_type=module_clean,
            skill=skill,
            score=score_val,
            max_score=max_score_val,
            accuracy_rate=accuracy_rate,
            band_score=band_score,
            correct_answers=correct_answers,
            total_questions=total_questions,
            time_spent_seconds=time_spent_seconds,
            weakness_tags=weakness_tags,
            metadata=metadata
        )

        try:
            profile, _ = StudentProfile.objects.get_or_create(user=user)
            today = timezone.now().date()
            if profile.last_active_date:
                days_diff = (today - profile.last_active_date).days
                if days_diff == 1:
                    profile.streak_count += 1
                elif days_diff > 1:
                    profile.streak_count = 1
            else:
                profile.streak_count = 1

            profile.last_active_date = today
            profile.save()
        except Exception:
            pass

        # Publish learning event via EventBus for downstream engines
        try:
            from django_app.engines.event_analytics_engine import EventBus
            EventBus.publish(
                event_type='practice_completed',
                user=user,
                module_type=module_clean,
                content_id=str(metadata.get('content_id', '')),
                payload={
                    'attempt_id': str(attempt.id),
                    'score': score_val,
                    'max_score': max_score_val,
                    'accuracy_rate': accuracy_rate,
                    'band_score': band_score,
                    'skill': skill,
                    'time_spent_seconds': time_spent_seconds,
                    'weakness_tags': weakness_tags,
                }
            )
        except Exception:
            pass  # EventBus is optional; never break practice logging

        return attempt


class AchievementModel(models.Model):
    """
    Gamification achievements & milestones.
    """
    id = models.CharField(max_length=100, primary_key=True)
    title = models.CharField(max_length=200)
    description = models.TextField()
    badge_icon = models.CharField(max_length=50, default='trophy')
    category = models.CharField(max_length=50, default='streak')
    required_points = models.IntegerField(default=100)


class UserAchievementModel(models.Model):
    """
    Tracks unlocked achievements per user.
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='achievements')
    achievement = models.ForeignKey(AchievementModel, on_delete=models.CASCADE)
    unlocked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'achievement')


class CurriculumStage(models.Model):
    """
    Curriculum progression stage (e.g. Foundation Band 4.0-5.5, Intermediate Band 5.5-6.5, Advanced Band 6.5-7.5, Mastery Band 7.5-9.0).
    """
    id = models.CharField(max_length=50, primary_key=True) # e.g., 'stage_1', 'foundation'
    stage_level = models.IntegerField(default=1, db_index=True)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    target_band_min = models.FloatField(default=4.0)
    target_band_max = models.FloatField(default=5.5)
    icon_name = models.CharField(max_length=50, default='school')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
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
    prerequisite_node_ids = models.JSONField(default=list) # List of prerequisite topic node IDs
    learning_objectives = models.JSONField(default=list)
    estimated_minutes = models.IntegerField(default=30)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['stage__stage_level', 'order_index']

    def __str__(self):
        return f"{self.id} - {self.title} ({self.skill_category})"


class VocabularyKnowledgeNode(models.Model):
    """
    Node in the Vocabulary Knowledge Graph, linking WordBank items to Curriculum topics and skill prompts.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    word_item = models.OneToOneField(WordBankItem, on_delete=models.CASCADE, related_name='knowledge_node')
    topic_node = models.ForeignKey(CurriculumTopicNode, on_delete=models.SET_NULL, null=True, blank=True, related_name='vocab_nodes')
    cefr_level = models.CharField(max_length=10, default='B2', db_index=True)
    frequency_score = models.FloatField(default=0.5, help_text="IELTS exam frequency score 0.0-1.0")
    semantic_category = models.CharField(max_length=100, default='Academic', db_index=True)
    collocation_weight = models.FloatField(default=1.0)
    mastery_threshold = models.FloatField(default=80.0)

    # Connections to skill prompts (Requirement 3)
    reading_lessons = models.ManyToManyField(ReadingLessonModel, blank=True, related_name='connected_vocab_nodes')
    listening_lessons = models.ManyToManyField(PodcastLessonModel, blank=True, related_name='connected_vocab_nodes')
    sentence_builder_prompts = models.ManyToManyField(SentenceBuilderPromptModel, blank=True, related_name='connected_vocab_nodes')
    writing_prompts = models.JSONField(default=list, blank=True, help_text="List of tagged Writing Task 1/2 prompts")
    speaking_prompts = models.JSONField(default=list, blank=True, help_text="List of tagged Speaking Part 1/2/3 prompts")

    created_at = models.DateTimeField(auto_now_add=True)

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
        unique_together = ('source_node', 'target_node', 'relation_type')

    def __str__(self):
        return f"{self.source_node.word_item.word} --[{self.relation_type}]--> {self.target_node.word_item.word}"


# Import new engine models for Django model discovery and migrations
from django_app.engines.content_engine import WritingPromptModel, SpeakingPromptModel  # noqa: E402, F401
from django_app.engines.event_analytics_engine import LearningEvent, AnalyticsDailySummary  # noqa: E402, F401




