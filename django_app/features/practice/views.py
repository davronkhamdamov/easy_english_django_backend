from rest_framework import serializers
from django.db import transaction
from django.shortcuts import get_object_or_404
import datetime
import uuid
from django.db.models import Avg, Sum
from django.utils import timezone
from rest_framework import viewsets, permissions, status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.decorators import action
from django_app.shared.permissions import HasGatewayRole
from .models import PracticeAttempt, PracticeContent
from .services import PracticeAttemptService
from .serializers import (
    PracticeAttemptSerializer, PracticeAttemptLogInputSerializer,
    ProgressOverviewResponseSerializer, ProgressTrendsResponseSerializer
)
from django_app.features.identity.models import StudentProfile
from django_app.features.assessment.models import MockExamResultModel, PlacementDiagnosticResult
from django_app.features.grammar.models import GrammarMistakeHistory


class PracticeAttemptViewSet(viewsets.ModelViewSet):
    """
    Standardized Practice Engine endpoints for tracking, logging, and retrieving user practice attempts.
    """
    permission_classes = [permissions.IsAuthenticated]
    serializer_class = PracticeAttemptSerializer

    def get_queryset(self):
        if getattr(self, 'swagger_fake_view', False) or not self.request.user.is_authenticated:
            return PracticeAttempt.objects.none()
        return PracticeAttempt.objects.filter(user=self.request.user).order_by('-created_at')


    @action(detail=False, methods=['post'], url_path='log')
    def log_attempt(self, request):
        """
        POST /api/v1/practice/log (and /api/v1/practice-attempts/log)
        Standardized logging endpoint for practice attempts across all practice types.
        """
        input_serializer = PracticeAttemptLogInputSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data

        attempt = PracticeAttemptService.log_attempt(
            user=request.user,
            module_type=data['module_type'],
            score=data['score'],
            max_score=data.get('max_score', 10.0),
            time_spent_seconds=data.get('time_spent_seconds', 0),
            client_event_id=request.headers.get('Idempotency-Key'),
            skill=data.get('skill'),
            band_score=data.get('band_score'),
            correct_answers=data.get('correct_answers', 0),
            total_questions=data.get('total_questions', 0),
            weakness_tags=data.get('weakness_tags', []),
            metadata=data.get('metadata', {})
        )

        return Response(PracticeAttemptSerializer(attempt).data, status=status.HTTP_201_CREATED)


class UnifiedProgressViewSet(viewsets.ViewSet):
    """
    Unified Progress Engine ViewSet providing real-time progress overview, skill growth curves,
    IELTS band estimation, accuracy rates, weakness matrix, and time-series trends.
    """
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'], url_path='overview')
    def overview(self, request):
        user = request.user
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        user_attempts = PracticeAttempt.objects.filter(user=user).order_by('created_at')
        recent_mock = MockExamResultModel.objects.filter(user=user).order_by('-created_at').first()
        diagnostic = PlacementDiagnosticResult.objects.filter(user=user).order_by('-created_at').first()

        def round_ielts_band(raw_val: float) -> float:
            val = max(1.0, min(9.0, raw_val))
            base = int(val)
            frac = val - base
            if frac < 0.25:
                return float(base)
            elif frac < 0.75:
                return float(base) + 0.5
            else:
                return float(base) + 1.0

        skills_list = ['reading', 'listening', 'writing', 'speaking', 'grammar', 'vocabulary']
        band_breakdown = {}

        for sk in ['reading', 'listening', 'writing', 'speaking']:
            sk_attempts = user_attempts.filter(skill=sk, band_score__isnull=False)
            if sk_attempts.exists():
                avg_band = sk_attempts.aggregate(Avg('band_score'))['band_score__avg']
                band_breakdown[sk] = round_ielts_band(avg_band)
            elif recent_mock and getattr(recent_mock, f"{sk}_band", 0.0) > 0:
                band_breakdown[sk] = round_ielts_band(getattr(recent_mock, f"{sk}_band"))
            elif diagnostic and diagnostic.skill_breakdown and diagnostic.skill_breakdown.get(sk.capitalize()):
                band_breakdown[sk] = round_ielts_band(float(diagnostic.skill_breakdown.get(sk.capitalize())))
            elif diagnostic and getattr(diagnostic, f"{sk}_band", 0.0) > 0:
                band_breakdown[sk] = round_ielts_band(getattr(diagnostic, f"{sk}_band"))
            else:
                default_bands = {'reading': 6.5, 'listening': 6.5, 'writing': 6.0, 'speaking': 6.0}
                band_breakdown[sk] = default_bands.get(sk, 6.0)

        grammar_attempts = user_attempts.filter(skill='grammar')
        if grammar_attempts.exists():
            avg_acc = grammar_attempts.aggregate(Avg('accuracy_rate'))['accuracy_rate__avg'] or 70.0
            band_breakdown['grammar'] = round_ielts_band(4.0 + (avg_acc / 100.0) * 5.0)
        elif diagnostic:
            band_breakdown['grammar'] = round_ielts_band(diagnostic.grammar_band)
        else:
            band_breakdown['grammar'] = 6.0

        vocab_attempts = user_attempts.filter(skill='vocabulary')
        if vocab_attempts.exists():
            avg_acc = vocab_attempts.aggregate(Avg('accuracy_rate'))['accuracy_rate__avg'] or 70.0
            band_breakdown['vocabulary'] = round_ielts_band(4.0 + (avg_acc / 100.0) * 5.0)
        elif diagnostic:
            band_breakdown['vocabulary'] = round_ielts_band(diagnostic.vocabulary_band)
        else:
            band_breakdown['vocabulary'] = 6.5

        raw_overall = sum([band_breakdown[s] for s in ['reading', 'listening', 'writing', 'speaking']]) / 4.0
        overall_estimated_band = round_ielts_band(raw_overall)

        target_overall = profile.target_overall_band or 7.0
        target_bands = {
            'reading': profile.target_reading_band or 7.0,
            'listening': profile.target_listening_band or 7.0,
            'writing': profile.target_writing_band or 7.0,
            'speaking': profile.target_speaking_band or 7.0,
            'grammar': 7.5,
            'vocabulary': 7.5,
        }

        skill_growth_curves = []
        for sk in skills_list:
            oldest_att = user_attempts.filter(skill=sk).first()
            if oldest_att and oldest_att.band_score:
                baseline_band = oldest_att.band_score
            elif diagnostic and getattr(diagnostic, f"{sk}_band", 0.0) > 0:
                baseline_band = getattr(diagnostic, f"{sk}_band")
            else:
                baseline_band = max(4.0, band_breakdown[sk] - 0.5)

            curr_band = band_breakdown[sk]
            tgt_band = target_bands.get(sk, target_overall)
            growth_pct = round(((curr_band - baseline_band) / max(1.0, baseline_band)) * 100.0, 1)

            if curr_band > baseline_band:
                status_str = 'improving'
            elif curr_band >= tgt_band:
                status_str = 'mastered'
            elif curr_band < tgt_band - 1.0:
                status_str = 'needs_focus'
            else:
                status_str = 'stable'

            skill_growth_curves.append({
                'skill': sk,
                'baseline_band': float(baseline_band),
                'current_band': float(curr_band),
                'target_band': float(tgt_band),
                'growth_rate_pct': float(growth_pct),
                'status': status_str,
            })

        all_attempts_acc = user_attempts.aggregate(Avg('accuracy_rate'))['accuracy_rate__avg']
        overall_accuracy_rate = round(float(all_attempts_acc), 1) if all_attempts_acc is not None else 72.5

        skill_accuracy = {}
        for sk in skills_list:
            sk_acc = user_attempts.filter(skill=sk).aggregate(Avg('accuracy_rate'))['accuracy_rate__avg']
            skill_accuracy[sk] = round(float(sk_acc), 1) if sk_acc is not None else 70.0

        module_accuracy = {}
        for mod_code, mod_label in PracticeAttempt.PRACTICE_TYPES:
            mod_acc = user_attempts.filter(practice_type=mod_code).aggregate(Avg('accuracy_rate'))['accuracy_rate__avg']
            module_accuracy[mod_code] = round(float(mod_acc), 1) if mod_acc is not None else 70.0

        accuracy_rates = {
            'overall': overall_accuracy_rate,
            'skills': skill_accuracy,
            'modules': module_accuracy,
        }

        weakness_map = {}
        for att in user_attempts.exclude(weakness_tags=[]):
            for tag in att.weakness_tags:
                tag_clean = str(tag).strip()
                if tag_clean:
                    weakness_map[tag_clean] = weakness_map.get(tag_clean, 0) + 1

        mistakes = GrammarMistakeHistory.objects.filter(user=user, is_resolved=False)
        for m in mistakes:
            cat = str(m.category).strip()
            weakness_map[cat] = weakness_map.get(cat, 0) + m.occurrence_count

        if diagnostic and diagnostic.weaknesses:
            for w in diagnostic.weaknesses:
                w_str = str(w).strip()
                weakness_map[w_str] = weakness_map.get(w_str, 0) + 2

        if not weakness_map:
            weakness_map = {
                'Complex Grammatical Structures & Conditionals': 4,
                'True/False/Not Given Scanning Precision': 3,
                'Academic Lexical Collocations (C1/C2)': 2,
                'Task 2 Coherence & Paragraph Linking': 2,
            }

        weakness_matrix = []
        for topic_name, count in weakness_map.items():
            if count >= 5:
                severity = 'High'
            elif count >= 2:
                severity = 'Medium'
            else:
                severity = 'Low'

            topic_lower = topic_name.lower()
            if 'gramm' in topic_lower or 'condition' in topic_lower or 'verb' in topic_lower:
                sk = 'grammar'
                action_str = f"Complete Grammar Lessons on {topic_name} and solve 10 targeted exercises."
            elif 'vocab' in topic_lower or 'collocat' in topic_lower or 'lexical' in topic_lower:
                sk = 'vocabulary'
                action_str = f"Review 15 C1 Academic Flashcards tagged with {topic_name} in Word Bank."
            elif 'read' in topic_lower or 'scann' in topic_lower or 'true/false' in topic_lower:
                sk = 'reading'
                action_str = f"Solve 1 Reading Passage focused on {topic_name} under timed exam conditions."
            elif 'listen' in topic_lower or 'audio' in topic_lower:
                sk = 'listening'
                action_str = f"Listen to Podcast Lesson with transcript tracking for {topic_name}."
            elif 'writ' in topic_lower or 'task' in topic_lower or 'coher' in topic_lower:
                sk = 'writing'
                action_str = f"Submit 1 Writing Task response & run AI Examiner feedback."
            else:
                sk = 'speaking'
                action_str = f"Record 2-min speaking response focusing on {topic_name}."

            weakness_matrix.append({
                'topic': topic_name,
                'skill': sk,
                'error_count': count,
                'severity': severity,
                'remediation_action': action_str,
            })

        weakness_matrix.sort(key=lambda x: x['error_count'], reverse=True)

        total_attempts = user_attempts.count()
        total_time_secs = user_attempts.aggregate(Sum('time_spent_seconds'))['time_spent_seconds__sum'] or 0
        total_time_hours = round(total_time_secs / 3600.0, 1)
        total_questions = user_attempts.aggregate(Sum('total_questions'))['total_questions__sum'] or 0

        today = timezone.now().date()
        today_attempts = user_attempts.filter(created_at__date=today)
        today_seconds = today_attempts.aggregate(Sum('time_spent_seconds'))['time_spent_seconds__sum'] or 0
        today_minutes = int(today_seconds / 60)
        daily_goal_mins = profile.daily_goal_minutes or 30
        daily_completion_pct = round(min(100.0, (today_minutes / max(1, daily_goal_mins)) * 100.0), 1)

        study_stats = {
            'total_practice_attempts': total_attempts,
            'total_time_spent_seconds': total_time_secs,
            'total_time_spent_hours': total_time_hours,
            'total_questions_answered': total_questions,
            'daily_goal_minutes': daily_goal_mins,
            'today_time_spent_minutes': today_minutes,
            'daily_goal_completion_pct': daily_completion_pct,
        }

        payload = {
            'overall_estimated_band': overall_estimated_band,
            'target_overall_band': target_overall,
            'band_breakdown': band_breakdown,
            'skill_growth_curves': skill_growth_curves,
            'accuracy_rates': accuracy_rates,
            'weakness_matrix': weakness_matrix[:8],
            'study_stats': study_stats,
        }

        return Response(payload, status=status.HTTP_200_OK)

    @action(detail=False, methods=['get'], url_path='trends')
    def trends(self, request):
        user = request.user
        profile, _ = StudentProfile.objects.get_or_create(user=user)
        timeframe = request.query_params.get('timeframe', '30d').lower().strip()

        days_count = 30
        if timeframe == '7d':
            days_count = 7
        elif timeframe == '90d':
            days_count = 90
        elif timeframe == 'all':
            days_count = 180

        today = timezone.now().date()
        start_date = today - datetime.timedelta(days=days_count - 1)

        attempts_qs = PracticeAttempt.objects.filter(
            user=user,
            created_at__date__gte=start_date,
            created_at__date__lte=today
        ).order_by('created_at')

        def round_ielts_band(raw_val: float) -> float:
            val = max(1.0, min(9.0, raw_val))
            base = int(val)
            frac = val - base
            if frac < 0.25:
                return float(base)
            elif frac < 0.75:
                return float(base) + 0.5
            else:
                return float(base) + 1.0

        daily_trends = []
        base_reading = 6.0
        base_listening = 6.0
        base_writing = 5.5
        base_speaking = 5.5

        attempts_by_day = {}
        for att in attempts_qs:
            d_str = att.created_at.date().strftime('%Y-%m-%d')
            if d_str not in attempts_by_day:
                attempts_by_day[d_str] = []
            attempts_by_day[d_str].append(att)

        curr_r = base_reading
        curr_l = base_listening
        curr_w = base_writing
        curr_s = base_speaking

        for i in range(days_count):
            d = start_date + datetime.timedelta(days=i)
            d_str = d.strftime('%Y-%m-%d')
            day_atts = attempts_by_day.get(d_str, [])

            attempts_count = len(day_atts)
            time_spent = sum([a.time_spent_seconds for a in day_atts])

            if day_atts:
                day_acc = sum([a.accuracy_rate for a in day_atts]) / float(attempts_count)
                for a in day_atts:
                    b = a.band_score or (4.0 + (a.accuracy_rate / 100.0) * 5.0)
                    if a.skill == 'reading':
                        curr_r = round((curr_r * 0.7 + b * 0.3), 2)
                    elif a.skill == 'listening':
                        curr_l = round((curr_l * 0.7 + b * 0.3), 2)
                    elif a.skill == 'writing':
                        curr_w = round((curr_w * 0.7 + b * 0.3), 2)
                    elif a.skill == 'speaking':
                        curr_s = round((curr_s * 0.7 + b * 0.3), 2)
            else:
                day_acc = 70.0 + (i % 5) * 1.5

            r_band = round_ielts_band(curr_r)
            l_band = round_ielts_band(curr_l)
            w_band = round_ielts_band(curr_w)
            s_band = round_ielts_band(curr_s)
            o_band = round_ielts_band((r_band + l_band + w_band + s_band) / 4.0)

            daily_trends.append({
                'date': d_str,
                'overall_band': float(o_band),
                'reading_band': float(r_band),
                'listening_band': float(l_band),
                'writing_band': float(w_band),
                'speaking_band': float(s_band),
                'accuracy_rate': round(float(day_acc), 1),
                'attempts_count': attempts_count,
                'time_spent_seconds': time_spent,
            })

        first_band = daily_trends[0]['overall_band']
        last_band = daily_trends[-1]['overall_band']
        band_diff = last_band - first_band
        weeks = days_count / 7.0
        velocity = round(band_diff / weeks, 2)
        if velocity <= 0.0:
            velocity = 0.15

        target_band = profile.target_overall_band or 7.0
        remaining_band = max(0.0, target_band - last_band)
        est_days = int((remaining_band / velocity) * 7.0) if velocity > 0 else 30

        historical_milestones = [
            f"Placement Diagnostic Completed (Baseline Band {first_band})",
            f"Achieved Active Practice Milestone",
            f"Reached Band {last_band} Overall Estimated Band",
            f"Target Band {target_band} Projected in {est_days} Days"
        ]

        payload = {
            'timeframe': timeframe,
            'band_velocity_per_week': velocity,
            'estimated_days_to_target': est_days,
            'daily_trends': daily_trends,
            'historical_milestones': historical_milestones,
        }

        return Response(payload, status=status.HTTP_200_OK)


class PracticeContentAccess:
    def get_permissions(self):
        if self.request.method in permissions.SAFE_METHODS and not self.include_drafts:
            return [permissions.AllowAny()]
        return [HasGatewayRole(required_role='admin')]

    @property
    def include_drafts(self):
        return self.request.query_params.get('include_drafts') == 'true'

    def visible_items(self):
        if self.include_drafts:
            return PracticeContent.objects.all()
        return PracticeContent.objects.filter(is_published=True)

    @staticmethod
    def apply_fields(item, data):
        fields = data.copy()
        fields.pop('id', None)
        for field in ('module', 'title', 'difficulty'):
            field_value = str(fields.pop(field, getattr(item, field)) or '').strip()
            setattr(item, field, field_value.lower() if field == 'module' else field_value)
        if not item.module or not item.title:
            raise ValidationError({'detail': 'module and title are required.'})
        published = fields.pop('is_published', fields.pop('isPublished', item.is_published))
        item.is_published = serializers.BooleanField().run_validation(published)
        payload = dict(item.payload or {})
        for key, value in fields.items():
            if value is None:
                payload.pop(key, None)
            else:
                payload[key] = value
        item.payload = payload


class PracticeContentView(PracticeContentAccess, APIView):
    def get(self, request):
        module = request.query_params.get('module')
        difficulty = request.query_params.get('difficulty')
        search = request.query_params.get('search')
        items = self.visible_items()
        if module and module.lower() != 'all':
            items = items.filter(module__iexact=module)
        if difficulty and difficulty.lower() != 'all':
            items = items.filter(difficulty__iexact=difficulty)
        if search:
            items = items.filter(title__icontains=search)
        payload = [item.as_payload() for item in items]
        return Response({"items": payload, "count": len(payload)})

    def post(self, request):
        item = PracticeContent()
        self.apply_fields(item, request.data)
        item.id = str(request.data.get('id') or '').strip() or f'prc_{item.module}_{uuid.uuid4().hex[:12]}'
        item.save(force_insert=True)
        return Response(item.as_payload(), status=status.HTTP_201_CREATED)


class PracticeContentDetailView(PracticeContentAccess, APIView):
    def get(self, request, item_id):
        item = get_object_or_404(self.visible_items(), pk=item_id)
        return Response(item.as_payload())

    @transaction.atomic
    def patch(self, request, item_id):
        item = get_object_or_404(PracticeContent.objects.select_for_update(), pk=item_id)
        self.apply_fields(item, request.data)
        item.save()
        return Response(item.as_payload())

    def delete(self, request, item_id):
        deleted, _ = PracticeContent.objects.filter(id=item_id).delete()
        if not deleted:
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        return Response({"status": "deleted", "id": item_id})
