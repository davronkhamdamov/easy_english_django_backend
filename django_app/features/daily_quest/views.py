from django_app.shared.permissions import IsGatewayAdmin
import calendar
from datetime import date as dt_date, datetime
from django.utils import timezone
from django.db.models import Count
from rest_framework import viewsets, permissions, status
from rest_framework.response import Response
from rest_framework.decorators import action
from drf_yasg.utils import swagger_auto_schema

from .services import DailyQuestService
from .serializers import DailyQuestResponseSerializer
from .models import DailyQuestRecord, DailyQuestSchedule, UserStreak
from django_app.features.practice.models import PracticeContent


class DailyQuestViewSet(viewsets.ViewSet):
    """
    Dedicated Daily Quest & Streak ViewSet.
    Manages daily study targets (strictly alternating 1 Reading or 1 Listening test per day)
    and synchronized user streak consistency, plus Admin Calendar & Day Scheduling.
    """
    permission_classes = [permissions.IsAuthenticated]

    @swagger_auto_schema(
        operation_summary="Get today's daily quest & streak info",
        responses={200: DailyQuestResponseSerializer()}
    )
    @action(detail=False, methods=['get'])
    def today(self, request):
        result = DailyQuestService.get_or_create_daily_quest(request.user)
        return Response(result, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_summary="Mark today's daily quest as completed and advance streak",
        responses={200: DailyQuestResponseSerializer()}
    )
    @action(detail=False, methods=['post'])
    def complete(self, request):
        result = DailyQuestService.complete_daily_quest(request.user)
        return Response(result, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_summary="Activate a streak freeze shield for today",
        responses={200: "Streak freeze status"}
    )
    @action(detail=False, methods=['post'])
    def freeze(self, request):
        success = DailyQuestService.activate_freeze(request.user)
        if success:
            streak = DailyQuestService.get_or_sync_streak(request.user)
            return Response({'status': 'frozen', 'streak': streak}, status=status.HTTP_200_OK)
        return Response({'status': 'failed', 'detail': 'No streak freezes available'}, status=status.HTTP_400_BAD_REQUEST)

    @swagger_auto_schema(
        operation_summary="Get calendar month view with scheduled daily quests and solver counts"
    )
    @action(detail=False, methods=['get'], permission_classes=[permissions.AllowAny])
    def calendar(self, request):
        today = timezone.now().date()
        try:
            year = int(request.query_params.get('year', today.year))
        except (ValueError, TypeError):
            year = today.year
        try:
            month = int(request.query_params.get('month', today.month))
        except (ValueError, TypeError):
            month = today.month

        num_days = calendar.monthrange(year, month)[1]
        start_date = dt_date(year, month, 1)
        end_date = dt_date(year, month, num_days)

        # Query schedules for this month
        schedules = {
            s.date: s
            for s in DailyQuestSchedule.objects.filter(date__gte=start_date, date__lte=end_date)
        }

        # Query solved counts per day
        solved_counts_qs = (
            DailyQuestRecord.objects.filter(
                date__gte=start_date,
                date__lte=end_date,
                is_completed=True
            )
            .values('date')
            .annotate(solved_count=Count('id'))
        )
        solved_map = {row['date']: row['solved_count'] for row in solved_counts_qs}

        days_list = []
        total_solvers = 0
        scheduled_days_count = 0

        for d_num in range(1, num_days + 1):
            curr_date = dt_date(year, month, d_num)
            sched = schedules.get(curr_date)
            solved_cnt = solved_map.get(curr_date, 0)
            total_solvers += solved_cnt

            if sched:
                scheduled_days_count += 1
                q_type = sched.quest_type
                title = sched.title
                subtitle = sched.subtitle or ('Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins')
                target_id = sched.target_id
                action_route = sched.action_route
                difficulty = sched.difficulty
                duration_mins = sched.duration_mins
                is_custom = True
                questions_count = len(sched.questions) if sched.questions else 0
                passage_text = sched.passage_text
                audio_url = sched.audio_url
                transcript = sched.transcript
                questions = sched.questions
            else:
                q_type = DailyQuestService.resolve_today_quest_type(curr_date)
                title = '1 Listening Test' if q_type == 'listening' else '1 Reading Test'
                subtitle = 'Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins'
                target_id = ''
                action_route = '/listening' if q_type == 'listening' else '/reading'
                difficulty = 'medium'
                duration_mins = 12 if q_type == 'listening' else 15
                is_custom = False
                questions_count = 0
                passage_text = ''
                audio_url = ''
                transcript = ''
                questions = []

            days_list.append({
                'date': curr_date.isoformat(),
                'day': d_num,
                'quest_type': q_type,
                'title': title,
                'subtitle': subtitle,
                'target_id': target_id,
                'action_route': action_route,
                'difficulty': difficulty,
                'duration_mins': duration_mins,
                'questions_count': questions_count,
                'is_custom_scheduled': is_custom,
                'solved_count': solved_cnt,
                'passage_text': passage_text,
                'audio_url': audio_url,
                'transcript': transcript,
                'questions': questions,
            })

        active_streaks = UserStreak.objects.filter(current_streak__gt=0).count()
        avg_solvers = round(total_solvers / num_days, 1) if num_days > 0 else 0

        return Response({
            'year': year,
            'month': month,
            'days': days_list,
            'stats': {
                'total_solvers_this_month': total_solvers,
                'scheduled_days_count': scheduled_days_count,
                'avg_solvers_per_day': avg_solvers,
                'active_streaks_count': active_streaks,
            }
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_summary="Get daily quest details and solver users for a specific date"
    )
    @action(detail=False, methods=['get'], permission_classes=[IsGatewayAdmin])
    def day(self, request):
        date_str = request.query_params.get('date')
        if date_str:
            try:
                target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            except ValueError:
                return Response({'error': 'Invalid date format, expected YYYY-MM-DD'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            target_date = timezone.now().date()

        sched = DailyQuestSchedule.objects.filter(date=target_date).first()
        solved_records = DailyQuestRecord.objects.filter(
            date=target_date,
            is_completed=True
        ).select_related('user').order_by('-completed_at')[:50]

        solvers = []
        for rec in solved_records:
            user = rec.user
            solvers.append({
                'id': str(user.id),
                'username': user.username,
                'email': user.email,
                'full_name': f"{user.first_name} {user.last_name}".strip() or user.username,
                'completed_at': rec.completed_at.isoformat() if rec.completed_at else None,
            })

        if sched:
            q_type = sched.quest_type
            title = sched.title
            subtitle = sched.subtitle or ('Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins')
            target_id = sched.target_id
            action_route = sched.action_route
            difficulty = sched.difficulty
            duration_mins = sched.duration_mins
            is_custom = True
            questions_count = len(sched.questions) if sched.questions else 0
            passage_text = sched.passage_text
            audio_url = sched.audio_url
            transcript = sched.transcript
            questions = sched.questions
        else:
            q_type = DailyQuestService.resolve_today_quest_type(target_date)
            title = '1 Listening Test' if q_type == 'listening' else '1 Reading Test'
            subtitle = 'Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins'
            target_id = ''
            action_route = '/listening' if q_type == 'listening' else '/reading'
            difficulty = 'medium'
            duration_mins = 12 if q_type == 'listening' else 15
            is_custom = False
            questions_count = 0
            passage_text = ''
            audio_url = ''
            transcript = ''
            questions = []

        return Response({
            'date': target_date.isoformat(),
            'quest_type': q_type,
            'title': title,
            'subtitle': subtitle,
            'target_id': target_id,
            'action_route': action_route,
            'difficulty': difficulty,
            'duration_mins': duration_mins,
            'questions_count': questions_count,
            'is_custom_scheduled': is_custom,
            'solved_count': len(solvers),
            'passage_text': passage_text,
            'audio_url': audio_url,
            'transcript': transcript,
            'questions': questions,
            'solvers': solvers,
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_summary="Schedule or update a daily quest for a specific date"
    )
    @action(detail=False, methods=['post'], permission_classes=[IsGatewayAdmin])
    def schedule(self, request):
        data = request.data or {}
        date_str = data.get('date')
        if not date_str:
            return Response({'error': 'date is required (YYYY-MM-DD)'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Invalid date format, expected YYYY-MM-DD'}, status=status.HTTP_400_BAD_REQUEST)

        quest_type = data.get('quest_type') or data.get('questType') or 'reading'
        if quest_type not in ('reading', 'listening'):
            quest_type = 'reading'

        title = data.get('title', '').strip() or ('1 Reading Test' if quest_type == 'reading' else '1 Listening Test')
        subtitle = data.get('subtitle', '').strip() or ('Academic Passage • ~15 mins' if quest_type == 'reading' else 'Section 1 Practice • ~12 mins')
        target_id = data.get('target_id') or data.get('targetId') or ''
        action_route = data.get('action_route') or data.get('actionRoute') or (f"/{quest_type}")
        difficulty = data.get('difficulty') or 'medium'
        duration_mins = int(data.get('duration_mins') or data.get('durationMins') or 15)
        passage_text = data.get('passage_text') or data.get('passageText') or ''
        audio_url = data.get('audio_url') or data.get('audioUrl') or ''
        transcript = data.get('transcript') or ''
        questions = data.get('questions') or []

        # If admin created a new question and requested to save to library, or if content store should be synced
        save_to_library = data.get('save_to_library', False)
        if save_to_library and not target_id:
            try:
                new_item = PracticeContent.objects.create(
                    id=f'quest_{target_date.isoformat()}_{quest_type}',
                    title=title,
                    module=quest_type,
                    difficulty=difficulty,
                    is_published=True,
                    payload={'question_prompt': subtitle, 'passage_text': passage_text,
                             'audio_url': audio_url, 'transcript': transcript,
                             'questions': questions, 'duration_mins': duration_mins},
                )
                target_id = new_item.id
            except Exception:
                pass

        sched, created = DailyQuestSchedule.objects.update_or_create(
            date=target_date,
            defaults={
                'quest_type': quest_type,
                'title': title,
                'subtitle': subtitle,
                'target_id': target_id,
                'action_route': action_route,
                'difficulty': difficulty,
                'duration_mins': duration_mins,
                'passage_text': passage_text,
                'audio_url': audio_url,
                'transcript': transcript,
                'questions': questions,
            }
        )

        # Update uncompleted daily quest records for this date
        DailyQuestRecord.objects.filter(
            date=target_date,
            is_completed=False
        ).update(
            quest_type=quest_type,
            title=title,
            subtitle=subtitle,
            target_id=target_id,
            action_route=action_route,
        )

        return Response({
            'status': 'scheduled',
            'created': created,
            'schedule': {
                'date': sched.date.isoformat(),
                'quest_type': sched.quest_type,
                'title': sched.title,
                'subtitle': sched.subtitle,
                'target_id': sched.target_id,
                'action_route': sched.action_route,
                'difficulty': sched.difficulty,
                'duration_mins': sched.duration_mins,
                'passage_text': sched.passage_text,
                'audio_url': sched.audio_url,
                'transcript': sched.transcript,
                'questions': sched.questions,
            }
        }, status=status.HTTP_200_OK)

    @swagger_auto_schema(
        operation_summary="Reset/remove scheduled daily quest for a date to default alternating quest"
    )
    @action(detail=False, methods=['delete'], url_path='schedule/(?P<date_str>[^/.]+)', permission_classes=[IsGatewayAdmin])
    def delete_schedule(self, request, date_str=None):
        if not date_str:
            return Response({'error': 'date is required'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            target_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Invalid date format, expected YYYY-MM-DD'}, status=status.HTTP_400_BAD_REQUEST)

        DailyQuestSchedule.objects.filter(date=target_date).delete()

        # Re-sync uncompleted records to default
        q_type = DailyQuestService.resolve_today_quest_type(target_date)
        DailyQuestRecord.objects.filter(
            date=target_date,
            is_completed=False
        ).update(
            quest_type=q_type,
            title='1 Listening Test' if q_type == 'listening' else '1 Reading Test',
            subtitle='Section 1 Practice • ~12 mins' if q_type == 'listening' else 'Academic Passage • ~15 mins',
            target_id='',
            action_route='/listening' if q_type == 'listening' else '/reading',
        )

        return Response({
            'status': 'reset_to_default',
            'date': target_date.isoformat(),
        }, status=status.HTTP_200_OK)
