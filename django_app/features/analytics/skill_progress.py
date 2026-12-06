import uuid

from django.db.models import Count, Max, Q
from rest_framework import serializers

from django_app.features.assessment.models import MockExamResultModel
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.practice.models import PracticeAttempt
from django_app.features.practice.services import PracticeAttemptService
from django_app.features.vocabulary.models import VocabularyContextAnswer
from django_app.features.vocabulary.models import VocabularyMastery


GRAMMAR_LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
RECORDED_BAND_SOURCE = 'learner_recorded_band'


class RecordedSkillBandSerializer(serializers.Serializer):
    skill = serializers.ChoiceField(choices=('writing', 'speaking'))
    band = serializers.DecimalField(max_digits=2, decimal_places=1, min_value=1, max_value=9)

    def validate_band(self, value):
        if value * 2 != int(value * 2):
            raise serializers.ValidationError('Enter a whole or half band.')
        return value


def record_skill_band(user, skill, band):
    # Re-recording the same band does not add another practice activity.
    event_id = uuid.uuid5(uuid.NAMESPACE_URL, f'easy-english/recorded-band/{skill}/{band}')
    PracticeAttemptService.log_attempt(
        user=user,
        module_type=skill,
        score=band,
        max_score=9,
        band_score=float(band),
        metadata={'source': RECORDED_BAND_SOURCE},
        client_event_id=event_id,
    )


def vocabulary_progress_for(user):
    reports = ChatGPTPracticeSession.objects.filter(
        user=user, imported_at__isnull=False, report__isnull=False,
    ).values_list('report', flat=True)
    words_used = {
        ' '.join(item['label'].casefold().split())
        for report in reports.iterator()
        for item in report['items']
        if item['kind'] == 'vocabulary' and any(usage['is_correct'] for usage in item['usages'])
    }
    learned_words = VocabularyMastery.objects.filter(
        user=user, mastery_level__gte=3,
    ).values('word_item_id').distinct().count()
    return {
        'learned_words': learned_words,
        'correct_context_answers': VocabularyContextAnswer.objects.filter(user=user).count(),
        'words_used_correctly': len(words_used),
    }


def skill_progress_for(user):
    mocks = MockExamResultModel.objects.filter(user=user)
    results = mocks.aggregate(
        reading=Max('reading_band', filter=Q(
            exam_type='academic', total_reading_questions=40, reading_raw_score__gte=3,
            reading_band__range=(1, 9),
        )),
        listening=Max('listening_band', filter=Q(
            total_listening_questions=40, listening_raw_score__gte=3, listening_band__range=(1, 9),
        )),
        writing=Max('writing_band', filter=Q(exam_type='academic', writing_band__range=(1, 9))),
        speaking=Max('speaking_band', filter=Q(speaking_band__range=(1, 9))),
        reading_correct=Max('reading_raw_score', filter=Q(
            exam_type='academic', total_reading_questions__gt=0,
        )),
        listening_correct=Max('listening_raw_score', filter=Q(total_listening_questions__gt=0)),
    )
    bands = {skill: results[skill] for skill in ('reading', 'listening', 'writing', 'speaking')}
    skills = {
        skill: {'band': band, 'foundation': band is not None or (results.get(f'{skill}_correct') or 0) >= 3}
        for skill, band in bands.items()
    }
    recorded_bands = PracticeAttempt.objects.filter(
        user=user, metadata__source=RECORDED_BAND_SOURCE,
        skill__in=('writing', 'speaking'), band_score__range=(1, 9),
    ).order_by().values('skill').annotate(band=Max('band_score'))
    for result in recorded_bands:
        skill, band = result['skill'], result['band']
        if bands[skill] is None or band > bands[skill]:
            skills[skill] = {'band': band, 'foundation': True, 'recorded': True}

    counts = GrammarTopicModel.objects.filter(
        type='grammar', cefr_level__in=GRAMMAR_LEVELS,
    ).order_by().values('cefr_level').annotate(
        total=Count('pk', distinct=True),
        completed=Count('pk', filter=Q(
            usergrammartopicprogress__user=user,
            usergrammartopicprogress__status__in=('mastered', 'completed'),
        ), distinct=True),
    )
    grammar = {row['cefr_level']: {'completed': row['completed'], 'total': row['total']} for row in counts}
    return {'skills': skills, 'grammar': grammar, 'vocabulary': vocabulary_progress_for(user)}
