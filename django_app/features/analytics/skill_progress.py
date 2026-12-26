import uuid

from django.db.models import Count, Max, Q
from rest_framework import serializers

from django_app.features.assessment.models import MockExamResultModel
from django_app.features.chatgpt_practice.models import ChatGPTPracticeSession
from django_app.features.grammar.models import GrammarTopicModel, UserGrammarTopicProgress
from django_app.features.practice.models import PracticeAttempt
from django_app.features.vocabulary.models import VocabularyContextAnswer
from django_app.features.vocabulary.models import VocabularyMastery
from django_app.shared.graph_repository import GraphRepository

from . import store
from .store import RECORDED_BAND_SOURCE


GRAMMAR_LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')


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
    store.log_recorded_band_attempt(user, skill, band, event_id)


def _vocabulary_progress_graph(user):
    sessions = GraphRepository(ChatGPTPracticeSession).filter(
        user=user, imported_at__isnull=False, report__isnull=False,
    )
    words_used = set()
    for session in sessions:
        report = session.report
        if not report:
            continue
        for item in report.get('items', []):
            if item.get('kind') != 'vocabulary':
                continue
            usages = item.get('usages') or []
            if any(usage.get('is_correct') for usage in usages):
                label = item.get('label', '')
                words_used.add(' '.join(str(label).casefold().split()))
    mastery = GraphRepository(VocabularyMastery).filter(user=user, mastery_level__gte=3)
    learned_words = len({row.word_item_id for row in mastery})
    correct_context_answers = GraphRepository(VocabularyContextAnswer).count(user=user)
    return {
        'learned_words': learned_words,
        'correct_context_answers': correct_context_answers,
        'words_used_correctly': len(words_used),
    }


def vocabulary_progress_for(user):
    if store.using_graph():
        return _vocabulary_progress_graph(user)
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


def _band_in_range(value):
    return value is not None and 1 <= value <= 9


def _skill_progress_graph(user):
    best = {
        'reading': None,
        'listening': None,
        'writing': None,
        'speaking': None,
    }
    reading_correct = None
    listening_correct = None
    for mock in GraphRepository(MockExamResultModel).filter(user=user):
        reading_band = mock.reading_band
        if (
            mock.exam_type == 'academic'
            and mock.total_reading_questions == 40
            and (mock.reading_raw_score or 0) >= 3
            and _band_in_range(reading_band)
        ):
            if best['reading'] is None or reading_band > best['reading']:
                best['reading'] = reading_band
        listening_band = mock.listening_band
        if (
            mock.total_listening_questions == 40
            and (mock.listening_raw_score or 0) >= 3
            and _band_in_range(listening_band)
        ):
            if best['listening'] is None or listening_band > best['listening']:
                best['listening'] = listening_band
        writing_band = mock.writing_band
        if mock.exam_type == 'academic' and _band_in_range(writing_band):
            if best['writing'] is None or writing_band > best['writing']:
                best['writing'] = writing_band
        speaking_band = mock.speaking_band
        if _band_in_range(speaking_band):
            if best['speaking'] is None or speaking_band > best['speaking']:
                best['speaking'] = speaking_band
        if mock.exam_type == 'academic' and (mock.total_reading_questions or 0) > 0:
            if reading_correct is None or (mock.reading_raw_score or 0) > reading_correct:
                reading_correct = mock.reading_raw_score
        if (mock.total_listening_questions or 0) > 0:
            if listening_correct is None or (mock.listening_raw_score or 0) > listening_correct:
                listening_correct = mock.listening_raw_score

    correct = {'reading': reading_correct, 'listening': listening_correct}
    bands = best
    skills = {
        skill: {
            'band': band,
            'foundation': band is not None or (correct.get(skill) or 0) >= 3,
        }
        for skill, band in bands.items()
    }

    recorded_bands = {}
    for attempt in GraphRepository(PracticeAttempt).filter(user=user):
        metadata = attempt.metadata
        if not isinstance(metadata, dict) or metadata.get('source') != RECORDED_BAND_SOURCE:
            continue
        if attempt.skill not in ('writing', 'speaking'):
            continue
        band_score = attempt.band_score
        if not _band_in_range(band_score):
            continue
        if attempt.skill not in recorded_bands or band_score > recorded_bands[attempt.skill]:
            recorded_bands[attempt.skill] = band_score
    for skill, band in recorded_bands.items():
        if bands[skill] is None or band > bands[skill]:
            skills[skill] = {'band': band, 'foundation': True, 'recorded': True}

    topics = GraphRepository(GrammarTopicModel).filter(
        type='grammar', cefr_level__in=GRAMMAR_LEVELS,
    )
    progress = GraphRepository(UserGrammarTopicProgress).filter(
        user=user, status__in=('mastered', 'completed'),
    )
    grammar = {}
    topic_levels = {}
    for topic in topics:
        topic_levels[topic.id] = topic.cefr_level
        row = grammar.setdefault(topic.cefr_level, {'completed': 0, 'total': 0})
        row['total'] += 1
    completed_topics = {
        entry.topic_id for entry in progress if entry.topic_id in topic_levels
    }
    for topic_id in completed_topics:
        grammar[topic_levels[topic_id]]['completed'] += 1

    return {
        'skills': skills,
        'grammar': grammar,
        'vocabulary': vocabulary_progress_for(user),
    }


def skill_progress_for(user):
    if store.using_graph():
        return _skill_progress_graph(user)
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
