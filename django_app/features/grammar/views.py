from django_app.shared.permissions import GatewayAdminOrReadOnly, IsGatewayAdmin
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from django.utils import timezone
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_yasg.utils import swagger_auto_schema

from django_app.shared.graph_repository import GraphRepository
from django_app.shared.graph_views import GraphModelViewSet

from .breakdown_serializers import LessonGrammarPreviewSerializer, LessonGrammarSerializer
from .breakdown_services import lesson_grammar_payload
from .store import (
    category_has_topics,
    delete_topic_graph,
    get_or_create_mistake,
    get_or_create_topic_progress,
    get_topic_progress,
    list_topics_graph,
    save_topic_progress,
    topic_exists,
    unresolved_mistake_count,
    using_graph,
    weak_topic_progress,
)

from .models import GrammarLessonCategoryModel, GrammarTopicModel, UserGrammarTopicProgress, GrammarMistakeHistory
from .serializers import (
    GrammarLessonCategorySerializer,
    GrammarTopicSerializer, GrammarTopicSummarySerializer, GrammarLessonSerializer,
    GrammarMistakeHistorySerializer,
    GrammarExerciseSubmissionSerializer, GrammarMistakeLogSerializer,
    GrammarEvaluationRequestSerializer, GrammarEvaluationResponseSerializer, exercises_with_ids
)
from django_app.features.analytics.services import AnalyticsService


class GrammarLessonCategoryViewSet(GraphModelViewSet):
    queryset = GrammarLessonCategoryModel.objects.all()
    serializer_class = GrammarLessonCategorySerializer
    permission_classes = [GatewayAdminOrReadOnly]

    def paginate_queryset(self, queryset):
        if self.request.query_params.get('paginate') == 'false':
            return None
        return super().paginate_queryset(queryset)

    def perform_create(self, serializer):
        if self.graph_enabled():
            # The serializer assigns the slug primary key itself.
            serializer.save()
            return
        return super().perform_create(serializer)

    def destroy(self, request, *args, **kwargs):
        category = self.get_object()
        if category_has_topics(category.id):
            return Response({'detail': 'Move or delete lessons in this category first.'}, status=status.HTTP_409_CONFLICT)
        return super().destroy(request, *args, **kwargs)


class GrammarTopicViewSet(GraphModelViewSet):
    """
    Grammar Topics ViewSet supporting full CRUD for administrators,
    rich articles for DSRichMarkdown, and weak topic recommendations.
    """
    permission_classes = [GatewayAdminOrReadOnly]
    serializer_class = GrammarTopicSerializer
    queryset = GrammarTopicModel.objects.all()

    def get_serializer_class(self):
        if self.action == 'list' and self.request.query_params.get('summary') == 'true':
            return GrammarTopicSummarySerializer
        if self.action == 'retrieve' and self.request.query_params.get('view') == 'lesson':
            return GrammarLessonSerializer
        return super().get_serializer_class()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        if (self.action == 'list' and self.request.user.is_authenticated
                and self.request.query_params.get('summary') == 'true'):
            if self.graph_enabled():
                from .store import grammar_progress_by_topic_graph

                context['chatgpt_progress'] = grammar_progress_by_topic_graph(self.request.user)
            else:
                from django_app.features.chatgpt_practice.services import grammar_progress_by_topic

                context['chatgpt_progress'] = grammar_progress_by_topic(self.request.user)
        return context

    def get_queryset(self):
        if self.graph_enabled():
            if getattr(self, 'swagger_fake_view', False):
                return []
            return list_topics_graph(
                cefr_level=self.request.query_params.get('cefr_level'),
                category=self.request.query_params.get('category'),
                lesson_type=self.request.query_params.get('type'),
                search=self.request.query_params.get('search'),
                user=self.request.user,
                annotate_progress=(
                    self.action == 'list'
                    and getattr(self.request.user, 'is_authenticated', False)
                ),
            )
        from django.db.models import Q
        qs = GrammarTopicModel.objects.all().order_by('order_index', 'title')
        cefr = self.request.query_params.get('cefr_level')
        if cefr and cefr != 'All' and cefr != 'all':
            qs = qs.filter(cefr_level__iexact=cefr)
        cat = self.request.query_params.get('category')
        if cat and cat != 'All' and cat != 'all':
            qs = qs.filter(category__iexact=cat)
        lesson_type = self.request.query_params.get('type')
        if lesson_type and lesson_type.lower() not in ('all', '*'):
            qs = qs.filter(type__iexact=lesson_type)
        search = self.request.query_params.get('search')
        if search:
            qs = qs.filter(
                Q(title__icontains=search) |
                Q(description__icontains=search) |
                Q(category__icontains=search)
            )
        if self.action == 'list' and self.request.user.is_authenticated:
            progress = UserGrammarTopicProgress.objects.filter(
                user=self.request.user, topic_id=OuterRef('pk'),
            )
            qs = qs.annotate(
                mastery_percentage=Subquery(progress.values('mastery_percentage')[:1]),
                status=Subquery(progress.values('status')[:1]),
            )
        if self.action == 'list' and self.request.query_params.get('summary') == 'true':
            qs = qs.defer('markdown_content', 'rules_data', 'exercises_data')
        return qs

    def paginate_queryset(self, queryset):
        if self.request.query_params.get('paginate') == 'false':
            return None
        return super().paginate_queryset(queryset)

    def perform_create(self, serializer):
        if self.graph_enabled():
            # GrammarTopicSerializer assigns the auto ID and saves bindings.
            serializer.save()
            return
        return super().perform_create(serializer)

    def perform_update(self, serializer):
        if self.graph_enabled():
            serializer.save()
            return
        return super().perform_update(serializer)

    def perform_destroy(self, instance):
        if self.graph_enabled():
            delete_topic_graph(instance)
            return
        return super().perform_destroy(instance)

    @swagger_auto_schema(responses={200: LessonGrammarSerializer})
    @action(detail=True, methods=['get'], url_path='grammar-breakdowns')
    def grammar_breakdowns(self, request, **kwargs):
        lesson = self.get_object()
        return Response(lesson_grammar_payload(lesson.markdown_content, lesson.pk))

    @swagger_auto_schema(request_body=LessonGrammarPreviewSerializer, responses={200: LessonGrammarSerializer})
    @action(detail=False, methods=['post'], url_path='preview-grammar', permission_classes=[IsGatewayAdmin])
    def preview_grammar(self, request):
        serializer = LessonGrammarPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        lesson_id = data.get('lesson_id')
        if lesson_id:
            if self.graph_enabled():
                if not topic_exists(lesson_id):
                    raise Http404
            else:
                get_object_or_404(GrammarTopicModel, pk=lesson_id)
        return Response(lesson_grammar_payload(
            data['markdown_content'], lesson_id, preview=True, refresh=data['refresh'],
        ))

    @action(detail=False, methods=['get'])
    def recommendations(self, request):
        """
        Retrieves weak topic recommendations based on low mastery & mistake occurrences.
        """
        if self.graph_enabled():
            results = []
            for p in weak_topic_progress(request.user):
                data = GrammarTopicSummarySerializer(p.topic).data
                data['mastery_percentage'] = p.mastery_percentage
                data['status'] = p.status
                results.append(data)
            primary_focus = results[0]['title'] if results else 'Conditionals (2nd, 3rd & Mixed)'
            mistake_count = unresolved_mistake_count(request.user)
            return Response({
                'status': 'success',
                'weak_topics': results,
                'primary_focus_topic': primary_focus,
                'recommendation_reason': 'Identified low accuracy rating (<70%) and elevated mistake occurrence count.',
                'total_mistakes_tracked': mistake_count,
            })
        user_progress = UserGrammarTopicProgress.objects.filter(user=request.user)
        weak_topics = user_progress.filter(mastery_percentage__lt=70.0).select_related('topic')
        
        results = []
        for p in weak_topics:
            data = GrammarTopicSummarySerializer(p.topic).data
            data['mastery_percentage'] = p.mastery_percentage
            data['status'] = p.status
            results.append(data)

        primary_focus = results[0]['title'] if results else 'Conditionals (2nd, 3rd & Mixed)'
        mistake_count = GrammarMistakeHistory.objects.filter(user=request.user, is_resolved=False).count()

        return Response({
            'status': 'success',
            'weak_topics': results,
            'primary_focus_topic': primary_focus,
            'recommendation_reason': 'Identified low accuracy rating (<70%) and elevated mistake occurrence count.',
            'total_mistakes_tracked': mistake_count,
        })

    @action(detail=False, methods=['get'])
    def articles(self, request):
        """
        Retrieves rich grammar articles specifically formatted for DSRichMarkdown rendering.
        """
        topics = self.get_queryset()
        articles_data = []
        for t in topics:
            quiz_questions = []
            for ex in exercises_with_ids(t.exercises_data):
                options = ex.get('options', [])
                correct_ans = ex.get('correct_answer') or ex.get('answer', '')
                correct_index = 0
                for idx, opt in enumerate(options):
                    if str(opt).strip().lower() == str(correct_ans).strip().lower():
                        correct_index = idx
                        break
                quiz_questions.append({
                    'id': ex['id'],
                    'question': ex.get('question') or ex.get('prompt', ''),
                    'options': options,
                    'correct_index': correct_index,
                    'correct_answer': correct_ans,
                    'explanation': ex.get('explanation', ''),
                })

            articles_data.append({
                'id': t.id,
                'title': t.title,
                'category': t.category,
                'cefr_level': t.cefr_level,
                'markdown_content': t.markdown_content,
                'rules': t.rules_data or [],
                'quiz_questions': quiz_questions,
            })

        return Response({
            'status': 'success',
            'count': len(articles_data),
            'articles': articles_data,
        })


class GrammarEvaluationViewSet(viewsets.ViewSet):
    """
    Evaluates sentences submitted by students, checks for high-frequency IELTS grammatical errors,
    and produces rich markdown explanations formatted for DSRichMarkdown.
    """
    permission_classes = [permissions.IsAuthenticated]

    def create(self, request):
        serializer = GrammarEvaluationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        user_sentence = serializer.validated_data['user_sentence'].strip()
        target_word = serializer.validated_data.get('target_word', '').strip()

        eval_result = self._analyze_sentence(user_sentence, target_word)

        if not eval_result['is_correct']:
            get_or_create_mistake(
                user=request.user,
                category=eval_result['error_type'],
                original_text=user_sentence,
                defaults={
                    'corrected_text': eval_result['corrected_sentence'],
                    'explanation': eval_result['explanation'],
                    'occurrence_count': 1,
                    'is_resolved': False,
                }
            )

        return Response({
            'status': 'success',
            'data': eval_result,
            **eval_result
        })

    def _analyze_sentence(self, sentence: str, target_word: str):
        import re
        s_lower = sentence.lower()

        # 1. Subject-Verb Agreement: third-person singular "don't" -> "doesn't"
        m = re.search(r'\b(she|he|it)\s+(don[\'’]?t)\b', sentence, flags=re.IGNORECASE)
        if m:
            subj = m.group(1)
            corrected = re.sub(r'\b' + re.escape(subj) + r'\s+don[\'’]?t\b', f"{subj} doesn't", sentence, flags=re.IGNORECASE)
            return {
                'is_correct': False,
                'original_sentence': sentence,
                'corrected_sentence': corrected,
                'score': 65,
                'error_type': 'Subject-Verb Agreement',
                'explanation': (
                    "> [!IMPORTANT] Third-Person Singular Agreement\n"
                    "> With third-person singular subjects (`he`, `she`, `it`), use **doesn't** instead of **don't**.\n\n"
                    "| Subject Pronoun | Auxiliary Form | Status |\n"
                    "| :--- | :--- | :--- |\n"
                    "| `He / She / It` | `doesn't` | [badge:success:Required] |\n"
                    "| `I / You / We / They` | `don't` | [badge:neutral:Standard] |\n\n"
                    "> [!WARNING] High-Frequency Error\n"
                    f"> ❌ *{sentence}*\n"
                    f"> ✅ *{corrected}*"
                ),
                'rule_reference': 'Subject-Verb Agreement (Present Simple)',
                'suggested_exercises': ['gdrill_01', 'gdrill_02']
            }

        # 2. Phonetic Article: "an university", "an European", "an one"
        m = re.search(r'\b(an)\s+(university|european|one-way|uniform|unique)\b', sentence, flags=re.IGNORECASE)
        if m:
            art = m.group(1)
            word = m.group(2)
            a_prefix = "A" if art[0].isupper() else "a"
            corrected = re.sub(r'\b' + re.escape(art) + r'\s+' + re.escape(word) + r'\b', f"{a_prefix} {word}", sentence, flags=re.IGNORECASE)
            return {
                'is_correct': False,
                'original_sentence': sentence,
                'corrected_sentence': corrected,
                'score': 70,
                'error_type': 'Article Usage',
                'explanation': (
                    "> [!IMPORTANT] Phonetic Rule: Sound, Not Spelling!\n"
                    f"> The word `{word}` begins with the consonant sound ==/juː/== (or /w/), not a vowel sound. "
                    "Therefore, the indefinite article **a** must be used.\n\n"
                    "| Initial Sound | Indefinite Article | Example |\n"
                    "| :--- | :--- | :--- |\n"
                    f"| **Consonant Sound** | Use `a` | `a {word}` |\n"
                    "| **Vowel Sound** | Use `an` | `an hour`, `an honest review` |\n\n"
                    "> [!WARNING] High-Frequency Pitfall\n"
                    f"> ❌ *an {word}*\n"
                    f"> ✅ *a {word}*"
                ),
                'rule_reference': 'Indefinite Article Phonetics',
                'suggested_exercises': ['gdrill_03', 'gdrill_04']
            }

        # 3. Silent 'h' article: "a hour", "a honest", "a honor"
        m = re.search(r'\b(a)\s+(hour|honest|honor|honour|heir)\b', sentence, flags=re.IGNORECASE)
        if m:
            art = m.group(1)
            word = m.group(2)
            an_prefix = "An" if art[0].isupper() else "an"
            corrected = re.sub(r'\b' + re.escape(art) + r'\s+' + re.escape(word) + r'\b', f"{an_prefix} {word}", sentence, flags=re.IGNORECASE)
            return {
                'is_correct': False,
                'original_sentence': sentence,
                'corrected_sentence': corrected,
                'score': 70,
                'error_type': 'Article Usage',
                'explanation': (
                    "> [!IMPORTANT] Silent 'H' Vowel Sound\n"
                    f"> In `{word}`, the letter **h** is silent. The word begins with a vowel sound, requiring **an**.\n\n"
                    "> [!WARNING] High-Frequency Error\n"
                    f"> ❌ *a {word}*\n"
                    f"> ✅ *an {word}*"
                ),
                'rule_reference': 'Indefinite Article Phonetics',
                'suggested_exercises': ['gdrill_03', 'gdrill_04']
            }

        # 4. Double Conjunction: "Although ..., but ..."
        if re.search(r'\balthough\b', s_lower) and re.search(r',\s*but\b', s_lower):
            corrected = re.sub(r',\s*but\b', ',', sentence, flags=re.IGNORECASE)
            return {
                'is_correct': False,
                'original_sentence': sentence,
                'corrected_sentence': corrected,
                'score': 60,
                'error_type': 'Dependent Clauses',
                'explanation': (
                    "> [!WARNING] Double Connector Trap\n"
                    "> Do not use both a subordinating conjunction (`Although`) and a coordinating conjunction (`but`) to link the same clauses.\n\n"
                    "- ❌ *Although automation increases productivity, **but** it displaces workers.*\n"
                    "- ✅ *Although automation increases productivity, it displaces workers.*"
                ),
                'rule_reference': 'Subordinate vs Coordinate Clauses',
                'suggested_exercises': ['gdrill_09']
            }

        # 5. Conditional: "If ... will / would ..." in if-clause
        m_cond = re.search(r'\bif\s+([^,]+?)\s+(will|would)\s+([a-z]+)', s_lower)
        if m_cond:
            modal = m_cond.group(2)
            return {
                'is_correct': False,
                'original_sentence': sentence,
                'corrected_sentence': sentence.replace(f" {modal} ", " "),
                'score': 65,
                'error_type': 'Conditional Sentences',
                'explanation': (
                    "> [!WARNING] Modal Verbs in Conditional Clauses\n"
                    f"> Never place =={modal}== inside the conditional *if-clause*.\n\n"
                    "| Conditional Type | If-Clause | Main Result Clause |\n"
                    "| :--- | :--- | :--- |\n"
                    "| **1st Conditional** | `Present Simple` | `will + verb` |\n"
                    "| **2nd Conditional** | `Past Simple` | `would + verb` |\n"
                    "| **3rd Conditional** | `Past Perfect` | `would have + past participle` |"
                ),
                'rule_reference': 'Conditional Clauses Structure',
                'suggested_exercises': ['gdrill_05', 'gdrill_06']
            }

        # Default: Grammatically clean / no errors detected
        return {
            'is_correct': True,
            'original_sentence': sentence,
            'corrected_sentence': sentence,
            'score': 100,
            'error_type': 'None',
            'explanation': (
                "> [!TIP] Well Structured!\n"
                "> No high-frequency IELTS grammatical errors were detected in your input. "
                "The sentence demonstrates clear syntactic agreement and cohesive determiners."
            ),
            'rule_reference': 'Syntax & Grammar Standards',
            'suggested_exercises': []
        }


class GrammarExerciseViewSet(viewsets.ViewSet):
    """
    Logs exercise attempts, calculates score percentage, updates topic mastery, and logs mistake occurrences over time.
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['post'], url_path='submit')
    def submit_exercise(self, request):
        serializer = GrammarExerciseSubmissionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if using_graph():
            return self._submit_exercise_graph(request, serializer.validated_data)
        with transaction.atomic():
            return self._submit_exercise_orm(request, serializer.validated_data)

    def _submit_exercise_orm(self, request, validated_data):
        topic_id = validated_data['topic_id']
        answers = validated_data['answers']

        topic = GrammarTopicModel.objects.select_for_update().filter(id=topic_id).first()
        if not topic:
            return Response({'error': 'GrammarTopic not found.'}, status=status.HTTP_404_NOT_FOUND)

        exercises = [exercise for exercise in exercises_with_ids(topic.exercises_data)
                     if exercise.get('options') and str(exercise.get('correct_answer') or '').strip()]
        if not exercises or set(answers) != {exercise['id'] for exercise in exercises}:
            return Response({'detail': 'Answer all current exercises before submitting.'},
                            status=status.HTTP_400_BAD_REQUEST)

        activity, created = AnalyticsService.record_completed_activity(
            request.user, 'exercise_completed', 'grammar',
            validated_data.get('time_spent_seconds', 0),
            request.headers.get('Idempotency-Key'),
        )
        if not created:
            progress = UserGrammarTopicProgress.objects.filter(user=request.user, topic=topic).first()
            return Response({
                'status': 'success', 'topic_id': topic_id,
                'new_mastery_percentage': progress.mastery_percentage if progress else 0,
                'new_topic_status': progress.status if progress else 'current',
                'message': 'Exercise submission was already recorded.'
            })

        correct_count = 0
        total_questions = len(exercises)

        mistakes_logged = 0
        for ex in exercises:
            ex_id = ex.get('id')
            correct_ans = str(ex.get('correct_answer', '')).strip().lower()
            user_ans = str(answers.get(ex_id, '')).strip().lower()

            if user_ans and user_ans == correct_ans:
                correct_count += 1
            else:
                mistake_cat = topic.title.split('(')[0].strip()
                orig_sentence = str(ex.get('sentence_with_blank', f"Answer: {user_ans}")).replace('_____', f'"{user_ans}"')
                corr_sentence = str(ex.get('sentence_with_blank', f"Correct: {correct_ans}")).replace('_____', f'"{ex.get("correct_answer")}"')

                mistake, created = GrammarMistakeHistory.objects.get_or_create(
                    user=request.user,
                    category=mistake_cat,
                    original_text=orig_sentence,
                    defaults={
                        'corrected_text': corr_sentence,
                        'explanation': ex.get('explanation', ''),
                        'occurrence_count': 1,
                        'is_resolved': False,
                    }
                )
                if not created:
                    mistake.occurrence_count += 1
                    mistake.last_seen_at = timezone.now()
                    mistake.save()
                mistakes_logged += 1

        score_pct = (correct_count / total_questions) * 100.0

        progress, _ = UserGrammarTopicProgress.objects.get_or_create(
            user=request.user,
            topic=topic,
            defaults={'mastery_percentage': 0.0, 'status': 'current'}
        )

        new_mastery = (progress.mastery_percentage * 0.4) + (score_pct * 0.6)
        progress.mastery_percentage = min(100.0, round(new_mastery, 1))
        if progress.mastery_percentage >= 90.0:
            progress.status = 'completed'
        elif progress.mastery_percentage > 0.0:
            progress.status = 'current'
        progress.save()

        return Response({
            'status': 'success',
            'topic_id': topic_id,
            'score_percentage': round(score_pct, 1),
            'correct_count': correct_count,
            'total_questions': total_questions,
            'new_mastery_percentage': progress.mastery_percentage,
            'new_topic_status': progress.status,
            'mistakes_logged': mistakes_logged,
            'message': 'Exercise submission logged, topic mastery recalculated, and mistake records updated successfully.'
        })

    def _submit_exercise_graph(self, request, validated_data):
        topic_id = validated_data['topic_id']
        answers = validated_data['answers']

        try:
            topic = GraphRepository(GrammarTopicModel).get_by_pk(topic_id)
        except GrammarTopicModel.DoesNotExist:
            return Response({'error': 'GrammarTopic not found.'}, status=status.HTTP_404_NOT_FOUND)

        exercises = [exercise for exercise in exercises_with_ids(topic.exercises_data)
                     if exercise.get('options') and str(exercise.get('correct_answer') or '').strip()]
        if not exercises or set(answers) != {exercise['id'] for exercise in exercises}:
            return Response({'detail': 'Answer all current exercises before submitting.'},
                            status=status.HTTP_400_BAD_REQUEST)

        _, created = AnalyticsService.record_completed_activity(
            request.user, 'exercise_completed', 'grammar',
            validated_data.get('time_spent_seconds', 0),
            request.headers.get('Idempotency-Key'),
        )
        if not created:
            progress = get_topic_progress(request.user, topic)
            return Response({
                'status': 'success', 'topic_id': topic_id,
                'new_mastery_percentage': progress.mastery_percentage if progress else 0,
                'new_topic_status': progress.status if progress else 'current',
                'message': 'Exercise submission was already recorded.'
            })

        correct_count = 0
        total_questions = len(exercises)
        mistakes_logged = 0
        for ex in exercises:
            ex_id = ex.get('id')
            correct_ans = str(ex.get('correct_answer', '')).strip().lower()
            user_ans = str(answers.get(ex_id, '')).strip().lower()

            if user_ans and user_ans == correct_ans:
                correct_count += 1
            else:
                mistake_cat = topic.title.split('(')[0].strip()
                orig_sentence = str(ex.get('sentence_with_blank', f"Answer: {user_ans}")).replace('_____', f'"{user_ans}"')
                corr_sentence = str(ex.get('sentence_with_blank', f"Correct: {correct_ans}")).replace('_____', f'"{ex.get("correct_answer")}"')

                get_or_create_mistake(
                    user=request.user,
                    category=mistake_cat,
                    original_text=orig_sentence,
                    defaults={
                        'corrected_text': corr_sentence,
                        'explanation': ex.get('explanation', ''),
                        'occurrence_count': 1,
                        'is_resolved': False,
                    },
                )
                mistakes_logged += 1

        score_pct = (correct_count / total_questions) * 100.0
        progress, _ = get_or_create_topic_progress(
            request.user,
            topic,
            defaults={'mastery_percentage': 0.0, 'status': 'current'},
        )
        new_mastery = min(100.0, round((progress.mastery_percentage * 0.4) + (score_pct * 0.6), 1))
        new_status = progress.status
        if new_mastery >= 90.0:
            new_status = 'completed'
        elif new_mastery > 0.0:
            new_status = 'current'
        save_topic_progress(progress, mastery_percentage=new_mastery, status=new_status)

        return Response({
            'status': 'success',
            'topic_id': topic_id,
            'score_percentage': round(score_pct, 1),
            'correct_count': correct_count,
            'total_questions': total_questions,
            'new_mastery_percentage': progress.mastery_percentage,
            'new_topic_status': progress.status,
            'mistakes_logged': mistakes_logged,
            'message': 'Exercise submission logged, topic mastery recalculated, and mistake records updated successfully.'
        })


class GrammarMistakeViewSet(GraphModelViewSet):
    """
    Manages long-term mistake tracking, occurrence count accumulation, and resolving mistakes.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = GrammarMistakeHistorySerializer
    queryset = GrammarMistakeHistory.objects.all()
    graph_select_related = ('user',)

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            if self.graph_enabled():
                return []
            return GrammarMistakeHistory.objects.none()
        if self.graph_enabled():
            return self.get_graph_repository().filter(
                user=self.request.user,
                order_by='-occurrence_count',
                select_related=self.graph_select_related,
            )
        return GrammarMistakeHistory.objects.filter(user=self.request.user).order_by('-occurrence_count')

    def get_object(self):
        if not self.graph_enabled():
            return super().get_object()
        lookup_value = self.kwargs.get(self.lookup_url_kwarg or self.lookup_field)
        try:
            instance = self.get_graph_repository().get(
                user=self.request.user, id=lookup_value,
                select_related=self.graph_select_related,
            )
        except (GrammarMistakeHistory.DoesNotExist, ValueError, TypeError):
            raise Http404
        self.check_object_permissions(self.request, instance)
        return instance

    def perform_create(self, serializer):
        if self.graph_enabled():
            data = dict(serializer.validated_data)
            data['user'] = self.request.user
            serializer.instance = self.get_graph_repository().create(**data)
            serializer.instance._state.fields_cache['user'] = self.request.user
            return
        return super().perform_create(serializer)


    @action(detail=False, methods=['post'], url_path='log')
    def log_mistake(self, request):
        serializer = GrammarMistakeLogSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        data = serializer.validated_data
        mistake, created = get_or_create_mistake(
            user=request.user,
            category=data['topic_category'],
            original_text=data['original_sentence'],
            defaults={
                'corrected_text': data['corrected_sentence'],
                'explanation': data['explanation'],
                'occurrence_count': 1,
                'is_resolved': False,
            }
        )

        return Response({
            'status': 'success',
            'mistake': GrammarMistakeHistorySerializer(mistake).data,
            'message': 'Grammar mistake logged and occurrence count incremented successfully.'
        })
