import datetime
from django.utils import timezone
from django.db.models import Q

from django_app.features.identity.models import User, StudentProfile
from django_app.features.grammar.models import GrammarMistakeHistory, GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.vocabulary.models import WordBankItem, VocabularyMastery, VocabularyKnowledgeNode, VocabularyEdge
from django_app.features.assessment.models import TestResult, MockExamPaperModel
from django_app.features.reading.models import ReadingLessonModel
from django_app.features.listening.models import PodcastLessonModel
from django_app.features.sentence_builder.models import SentenceBuilderPromptModel
from django_app.features.writing.models import WritingPromptModel
from django_app.features.speaking.models import SpeakingPromptModel
from django_app.features.personalization.models import UserLearningMemory
from django_app.features.practice.models import PracticeAttempt
from django_app.features.curriculum.models import CurriculumStage, CurriculumTopicNode


class RecommendationEngine:
    """
    5-Tier Prioritized Educational Recommendation Engine.
    """
    def __init__(self, user: User):
        self.user = user

    def generate_recommendations(self) -> dict:
        profile, _ = StudentProfile.objects.get_or_create(user=self.user)
        target_band = profile.target_overall_band or 7.0

        # Tier 1: Critical Weaknesses
        tier1_items = []
        unresolved_mistakes = GrammarMistakeHistory.objects.filter(
            user=self.user, is_resolved=False
        ).order_by('-occurrence_count', '-last_seen_at')[:5]

        for idx, m in enumerate(unresolved_mistakes):
            severity = "High" if m.occurrence_count >= 3 else ("Medium" if m.occurrence_count >= 2 else "Normal")
            tier1_items.append({
                "id": f"rec_tier1_grammar_{m.id}",
                "tier": 1,
                "tier_name": "Critical Weaknesses",
                "priority_rank": 1,
                "title": f"Critical Weakness: {m.category}",
                "category": m.category,
                "description": f"Occurred {m.occurrence_count}x: '{m.original_text}'",
                "action_url": f"/grammar/practice?category={m.category}",
                "occurrence_count": m.occurrence_count,
                "severity": severity,
                "metadata": {
                    "original_text": m.original_text,
                    "corrected_text": m.corrected_text,
                    "explanation": m.explanation
                }
            })

        recent_test = TestResult.objects.filter(user=self.user).order_by('-created_at').first()
        if recent_test and recent_test.overall_band < target_band:
            tier1_items.append({
                "id": f"rec_tier1_test_{recent_test.id}",
                "tier": 1,
                "tier_name": "Critical Weaknesses",
                "priority_rank": 1,
                "title": f"Low Score Warning: {recent_test.skill.title()} (Band {recent_test.overall_band})",
                "category": recent_test.skill,
                "description": f"Your latest {recent_test.skill} score (Band {recent_test.overall_band}) is below target Band {target_band}.",
                "action_url": f"/practice/{recent_test.skill}",
                "occurrence_count": 1,
                "severity": "High",
                "metadata": {"sub_scores": recent_test.sub_scores}
            })

        if not tier1_items:
            tier1_items.append({
                "id": "rec_tier1_default",
                "tier": 1,
                "tier_name": "Critical Weaknesses",
                "priority_rank": 1,
                "title": "Grammar Accuracy & Clause Structure",
                "category": "Grammar",
                "description": "Focus on complex sentence structures to prevent score loss in Writing & Speaking.",
                "action_url": "/grammar/exercises",
                "occurrence_count": 1,
                "severity": "Medium",
                "metadata": {}
            })

        # Tier 2: Scheduled Reviews
        tier2_items = []
        now = timezone.now()
        due_vocab = VocabularyMastery.objects.filter(
            user=self.user, next_review_at__lte=now
        ).select_related('word_item').order_by('next_review_at')[:10]

        due_count = due_vocab.count()
        if due_count > 0:
            words_preview = [v.word_item.word for v in due_vocab[:5]]
            tier2_items.append({
                "id": "rec_tier2_vocab_due",
                "tier": 2,
                "tier_name": "Scheduled Reviews",
                "priority_rank": 2,
                "title": f"Spaced Repetition Review ({due_count} words due)",
                "category": "Vocabulary",
                "description": f"Words to review today: {', '.join(words_preview)}",
                "action_url": "/vocabulary/review",
                "due_count": due_count,
                "metadata": {"due_words": words_preview}
            })
        else:
            tier2_items.append({
                "id": "rec_tier2_default",
                "tier": 2,
                "tier_name": "Scheduled Reviews",
                "priority_rank": 2,
                "title": "Daily Spaced Repetition Flashcards",
                "category": "Vocabulary",
                "description": "Maintain your memory retention curve by completing daily flashcard reviews.",
                "action_url": "/vocabulary/review",
                "due_count": 5,
                "metadata": {}
            })

        # Tier 3: Learning Roadmap
        tier3_items = []
        user_progress = UserGrammarTopicProgress.objects.filter(user=self.user, status='current').select_related('topic').first()
        if not user_progress:
            user_progress = UserGrammarTopicProgress.objects.filter(user=self.user, status='locked').select_related('topic').order_by('topic__order_index').first()

        if user_progress and user_progress.topic:
            topic = user_progress.topic
            tier3_items.append({
                "id": f"rec_tier3_topic_{topic.id}",
                "tier": 3,
                "tier_name": "Learning Roadmap",
                "priority_rank": 3,
                "title": f"Roadmap Focus: {topic.title}",
                "category": "Grammar Roadmap",
                "description": f"Master {topic.cefr_level} topic: {topic.description}",
                "action_url": f"/grammar/topic/{topic.id}",
                "topic_id": topic.id,
                "cefr_level": topic.cefr_level,
                "mastery_percentage": user_progress.mastery_percentage,
                "metadata": {}
            })
        else:
            tier3_items.append({
                "id": "rec_tier3_default",
                "tier": 3,
                "tier_name": "Learning Roadmap",
                "priority_rank": 3,
                "title": "Roadmap Focus: Conditionals & Inversion",
                "category": "Grammar Roadmap",
                "description": "Master B2/C1 conditional structures and sentence inversion for Band 7.5+.",
                "action_url": "/grammar/topics",
                "topic_id": "topic_conditionals",
                "cefr_level": "C1",
                "mastery_percentage": 45.0,
                "metadata": {}
            })

        # Tier 4: AI Suggestions
        tier4_items = []
        memory, created = UserLearningMemory.objects.get_or_create(
            user=self.user,
            defaults={
                'predicted_overall_band': 6.5,
                'weak_grammar_topics': ['Conditionals', 'Articles'],
                'vocabulary_gaps': ['Academic Collocations'],
                'remediation_plan': {
                    'daily_focus': 'Task 2 Essay Cohesion & Complex Grammar',
                    'recommended_tasks': [
                        'Complete 1 Sentence Builder exercise focusing on Conditionals',
                        'Review 10 C1 Academic Flashcards'
                    ]
                },
                'ai_coach_notes': 'You are making steady progress! Focus on varied sentence structures in Writing Task 2.'
            }
        )

        rem_plan = memory.remediation_plan or {}
        rec_tasks = rem_plan.get('recommended_tasks', [])
        daily_focus = rem_plan.get('daily_focus', 'Task 2 Writing & Vocabulary')

        tier4_items.append({
            "id": f"rec_tier4_ai_{memory.id}",
            "tier": 4,
            "tier_name": "AI Suggestions",
            "priority_rank": 4,
            "title": f"AI Coach Plan: {daily_focus}",
            "category": "AI Coach",
            "description": memory.ai_coach_notes or "AI engine recommends structured daily focus on Task 2 writing.",
            "action_url": "/ai/coach",
            "predicted_overall_band": memory.predicted_overall_band,
            "recommended_tasks": rec_tasks,
            "metadata": {
                "retention_rate": memory.retention_rate,
                "skill_mastery_vector": memory.skill_mastery_vector
            }
        })

        # Tier 5: Optional Practice
        tier5_items = []
        reading_lesson = ReadingLessonModel.objects.first()
        if reading_lesson:
            tier5_items.append({
                "id": f"rec_tier5_reading_{reading_lesson.id}",
                "tier": 5,
                "tier_name": "Optional Practice",
                "priority_rank": 5,
                "title": f"Reading Practice: {reading_lesson.title}",
                "category": "Reading",
                "description": f"{reading_lesson.cefr_level} guided reading exercise.",
                "action_url": f"/reading/lesson/{reading_lesson.id}",
                "metadata": {}
            })

        podcast_lesson = PodcastLessonModel.objects.first()
        if podcast_lesson:
            tier5_items.append({
                "id": f"rec_tier5_podcast_{podcast_lesson.id}",
                "tier": 5,
                "tier_name": "Optional Practice",
                "priority_rank": 5,
                "title": f"Podcast Listening: {podcast_lesson.title}",
                "category": "Listening",
                "description": f"Short listening segment ({podcast_lesson.duration_seconds // 60} min).",
                "action_url": f"/podcast/lesson/{podcast_lesson.id}",
                "metadata": {}
            })

        tier5_items.append({
            "id": "rec_tier5_sentence_builder",
            "tier": 5,
            "tier_name": "Optional Practice",
            "priority_rank": 5,
            "title": "Sentence Builder Practice",
            "category": "Sentence Builder",
            "description": "Construct Band 8+ academic sentences using target vocabulary.",
            "action_url": "/sentence-builder",
            "metadata": {}
        })

        prioritized_list = tier1_items + tier2_items + tier3_items + tier4_items + tier5_items

        return {
            "status": "success",
            "user_email": self.user.email,
            "target_overall_band": target_band,
            "predicted_overall_band": memory.predicted_overall_band,
            "summary": {
                "total_recommendations": len(prioritized_list),
                "critical_weaknesses_count": len(tier1_items),
                "scheduled_reviews_count": len(tier2_items),
                "roadmap_count": len(tier3_items),
                "ai_suggestions_count": len(tier4_items),
                "optional_practice_count": len(tier5_items),
            },
            "tiers": {
                "1_critical_weaknesses": tier1_items,
                "2_scheduled_reviews": tier2_items,
                "3_learning_roadmap": tier3_items,
                "4_ai_suggestions": tier4_items,
                "5_optional_practice": tier5_items,
            },
            "prioritized_list": prioritized_list
        }


class ContentRecommendationEngine:
    """
    Stateless service that provides specific content recommendations for a user.
    """
    def __init__(self, user):
        self.user = user
        self.profile = None
        self.memory = None
        self.focus_skill = None
        
        try:
            self.profile = StudentProfile.objects.get(user=user)
        except StudentProfile.DoesNotExist:
            pass
            
        try:
            self.memory = UserLearningMemory.objects.get(user=user)
        except UserLearningMemory.DoesNotExist:
            pass

    def _get_optimal_difficulty_band(self, skill):
        base_band = 5.0
        if self.profile and self.profile.current_level:
            try:
                base_band = float(self.profile.current_level)
            except ValueError:
                pass
        
        if self.memory and self.memory.skill_mastery_vector:
            skill_mastery = self.memory.skill_mastery_vector.get(skill)
            if skill_mastery is not None:
                base_band = float(skill_mastery)
                
        return min(9.0, base_band + 0.5)

    def _get_cefr_for_band(self, band):
        if band >= 8.5: return "C2"
        if band >= 7.0: return "C1"
        if band >= 5.5: return "B2"
        if band >= 4.0: return "B1"
        return "A2"

    def _get_current_stage(self, predicted_band):
        stages = CurriculumStage.objects.all()
        for stage in stages:
            if stage.target_band_min <= predicted_band <= stage.target_band_max:
                return stage.title
        return "Unknown"

    def _load_focus_skill(self):
        try:
            from django_app.features.learning_path.services import LearningPathEngine
            plans = LearningPathEngine.generate_plans(self.user)
            if plans and "today" in plans:
                return plans["today"].get("focus_skill")
        except Exception:
            pass
        return "vocabulary"

    def recommend_content(self, limit_per_skill=5):
        predicted_band = self.memory.predicted_overall_band if self.memory else 5.0
        target_band = self.profile.target_overall_band if self.profile else 7.0
        current_stage = self._get_current_stage(predicted_band)
        
        self.focus_skill = self._load_focus_skill()
        weak_areas = []
        if self.memory:
            weak_areas.extend(self.memory.critical_weaknesses or [])
            
        user_context = {
            'predicted_band': float(predicted_band),
            'target_band': float(target_band),
            'current_stage': current_stage,
            'focus_skill': self.focus_skill,
            'weak_areas': weak_areas,
        }
        
        recommendations = {
            'vocabulary': self._recommend_vocabulary(limit_per_skill),
            'grammar': self._recommend_grammar(limit_per_skill),
            'reading': self._recommend_reading(limit_per_skill),
            'listening': self._recommend_listening(limit_per_skill),
            'writing': self._recommend_writing(limit_per_skill),
            'speaking': self._recommend_speaking(limit_per_skill),
            'sentence_builder': self._recommend_sentence_builder(limit_per_skill),
            'mock_exam': self._recommend_mock_exam(1),
        }
        
        total = sum(len(items) for items in recommendations.values())
        
        return {
            'user_context': user_context,
            'recommendations': recommendations,
            'total_items': total,
            'generated_at': timezone.now().isoformat()
        }

    def recommend_for_skill(self, skill, limit=10):
        if skill == 'vocabulary': return self._recommend_vocabulary(limit)
        if skill == 'grammar': return self._recommend_grammar(limit)
        if skill == 'reading': return self._recommend_reading(limit)
        if skill == 'listening': return self._recommend_listening(limit)
        if skill == 'writing': return self._recommend_writing(limit)
        if skill == 'speaking': return self._recommend_speaking(limit)
        if skill == 'sentence_builder': return self._recommend_sentence_builder(limit)
        if skill == 'mock_exam': return self._recommend_mock_exam(limit)
        return []

    def get_next_content(self, module_type):
        items = self.recommend_for_skill(module_type, limit=1)
        return items[0] if items else None

    def _recommend_vocabulary(self, limit):
        optimal_band = self._get_optimal_difficulty_band("vocabulary")
        cefr = self._get_cefr_for_band(optimal_band)
        
        mastered_ids = VocabularyMastery.objects.filter(
            user=self.user, mastery_level__gte=3
        ).values_list('word_item_id', flat=True)
        
        items = WordBankItem.objects.filter(cefr_level=cefr, owner__isnull=True).exclude(id__in=mastered_ids)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'vocabulary',
                'id': str(item.id),
                'title': item.word,
                'cefr_level': item.cefr_level,
                'reason': 'Recommended for your current level',
                'priority': 1 if self.focus_skill == 'vocabulary' else 2,
            })
        return results

    def _recommend_grammar(self, limit):
        optimal_band = self._get_optimal_difficulty_band("grammar")
        cefr = self._get_cefr_for_band(optimal_band)
        
        weak_topics = self.memory.weak_grammar_topics if self.memory and self.memory.weak_grammar_topics else []
        
        items = GrammarTopicModel.objects.filter(
            Q(id__in=weak_topics) | Q(cefr_level=cefr)
        )[:limit]
        
        results = []
        for item in items:
            reason = 'Targeted practice for weak areas' if item.id in weak_topics else 'Next step in curriculum'
            results.append({
                'content_type': 'grammar',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': item.cefr_level,
                'reason': reason,
                'priority': 1 if item.id in weak_topics else 2,
            })
        return results

    def _recommend_reading(self, limit):
        optimal_band = self._get_optimal_difficulty_band("reading")
        cefr = self._get_cefr_for_band(optimal_band)
        items = ReadingLessonModel.objects.filter(cefr_level=cefr)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'reading',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': item.cefr_level,
                'reason': 'Optimal difficulty for reading practice',
                'priority': 1 if self.focus_skill == 'reading' else 3,
            })
        return results

    def _recommend_listening(self, limit):
        items = PodcastLessonModel.objects.all()[:limit]
        results = []
        for item in items:
            results.append({
                'content_type': 'listening',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'reason': 'Listening practice',
                'priority': 1 if self.focus_skill == 'listening' else 3,
            })
        return results

    def _recommend_writing(self, limit):
        target_band = self.profile.target_overall_band if self.profile else 7.0
        items = WritingPromptModel.objects.filter(target_band__lte=target_band+0.5)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'writing',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'target_band': item.target_band,
                'reason': 'Matches your target band',
                'priority': 1 if self.focus_skill == 'writing' else 3,
            })
        return results

    def _recommend_speaking(self, limit):
        target_band = self.profile.target_overall_band if self.profile else 7.0
        items = SpeakingPromptModel.objects.filter(target_band__lte=target_band+0.5)[:limit]
        
        results = []
        for item in items:
            results.append({
                'content_type': 'speaking',
                'id': str(item.id),
                'title': item.title,
                'cefr_level': None,
                'target_band': item.target_band,
                'reason': 'Matches your target band',
                'priority': 1 if self.focus_skill == 'speaking' else 3,
            })
        return results

    def _recommend_sentence_builder(self, limit):
        items = SentenceBuilderPromptModel.objects.all()[:limit]
        results = []
        for item in items:
            results.append({
                'content_type': 'sentence_builder',
                'id': str(item.id),
                'title': item.id,
                'reason': 'Sentence construction practice',
                'priority': 3,
            })
        return results

    def _recommend_mock_exam(self, limit):
        recent = PracticeAttempt.objects.filter(
            user=self.user, 
            practice_type='mock_exam',
            created_at__gte=timezone.now() - datetime.timedelta(days=7)
        ).exists()
        
        if recent:
            return []
            
        items = MockExamPaperModel.objects.all()[:limit]
        results = []
        for item in items:
            results.append({
                'content_type': 'mock_exam',
                'id': str(item.id),
                'title': item.title,
                'reason': 'Weekly mock exam recommendation',
                'priority': 1,
            })
        return results
