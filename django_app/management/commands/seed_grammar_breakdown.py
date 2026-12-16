from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from django_app.features.grammar.breakdown_serializers import BreakdownContentSerializer, validate_publication
from django_app.features.grammar.models import GrammarBreakdown, GrammarBreakdownRevision


class Command(BaseCommand):
    help = 'Add a published Present Perfect example to the grammar breakdown library.'

    @transaction.atomic
    def handle(self, *args, **options):
        key = 'grammar_present_perfect_example'
        sentence = 'I have finished my work.'
        spans = [
            ('subject', 'pronoun', 0, 1, 'I is the first-person singular subject.'),
            ('auxiliary', 'auxiliary_verb', 2, 6, 'Have combines with the past participle.'),
            ('main_verb', 'verb', 7, 15, 'Finished is the past participle of finish.'),
            ('possessive_determiner', 'determiner', 16, 18, 'My identifies whose work it is.'),
            ('head_noun', 'noun', 19, 23, 'Work is the head of the direct-object noun phrase.'),
            ('', 'punctuation', 23, 24, ''),
        ]
        tokens = [
            {
                'id': f'token_{index + 1}', 'text': sentence[start:end], 'position': index,
                'start': start, 'end': end, 'role': role, 'part_of_speech': part_of_speech,
                'short_explanation': explanation,
            }
            for index, (role, part_of_speech, start, end, explanation) in enumerate(spans)
        ]
        tokens[2].update(
            morphology={'verb_form': 'past_participle'},
            examples=['She has finished her homework.'],
            related_rule='Present perfect formation',
        )
        serializer = BreakdownContentSerializer(data={
            'title': 'Present perfect and a result now',
            'language': 'en',
            'cefr_level': 'B1',
            'sentence': sentence,
            'topic': 'Present Perfect',
            'tense': 'present_perfect',
            'aspect': 'perfect',
            'voice': 'active',
            'sentence_type': 'declarative',
            'short_explanation': 'The work is complete now. The speaker leaves the time of completion unspecified.',
            'detailed_explanation': 'Have and the past participle finished connect a completed action to the present. '
                                    'The result now is that the speaker has no more of this work to do.',
            'sentence_structure': 'Subject + have/has + past participle + direct object',
            'tokens': tokens,
            'constituents': [{
                'id': 'phrase_object', 'token_ids': ['token_4', 'token_5'], 'role': 'direct_object',
                'short_explanation': 'My work is the noun phrase that serves as the direct object of finished.',
                'examples': ['She has finished her homework.'],
            }],
            'timeline': {'events': [
                {'position': -45, 'label': 'Work completed'},
                {'position': 0, 'label': 'Result now', 'description': 'The work is ready.'},
            ]},
            'transformations': [
                {'label': 'Affirmative', 'sentence': sentence},
                {'label': 'Negative', 'sentence': "I haven't finished my work."},
                {'label': 'Question', 'sentence': 'Have I finished my work?'},
                {'label': 'Past simple comparison', 'sentence': 'I finished my work yesterday.'},
            ],
            'quiz': {
                'question': 'Which sentence correctly uses the present perfect?',
                'options': ['I have finish my work.', sentence, 'I has finished my work.'],
                'correct_index': 1,
                'explanation': 'Use have with I, followed by the past participle finished.',
            },
        })
        if not serializer.is_valid():
            raise CommandError(str(serializer.errors))
        content = dict(serializer.validated_data)
        validate_publication(content)
        item, created = GrammarBreakdown.objects.get_or_create(pk=key, defaults={
            'title': content['title'], 'topic': content['topic'], 'tense': content['tense'],
            'cefr_level': content['cefr_level'], 'draft': content,
            'status': GrammarBreakdown.Status.PUBLISHED, 'published_version': 1,
        })
        if created:
            GrammarBreakdownRevision.objects.create(breakdown=item, version=1, content=content)
            self.stdout.write(self.style.SUCCESS(f'Created {key}.'))
        else:
            self.stdout.write(f'{key} already exists.')
