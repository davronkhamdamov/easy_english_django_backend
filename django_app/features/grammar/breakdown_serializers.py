import json
import re

from rest_framework import serializers

from .directives import ID_PATTERN
from .models import GrammarBreakdown, GrammarBreakdownRevision
from .store import breakdown_exists


CEFR_LEVELS = ('A1', 'A2', 'B1', 'B2', 'C1', 'C2')
CODE_PATTERN = r'\A[a-z][a-z0-9_]{0,63}\Z'


def identifier(**kwargs):
    return serializers.RegexField(rf'\A{ID_PATTERN}\Z', **kwargs)


def code():
    return serializers.RegexField(CODE_PATTERN, allow_blank=True, default='')


def optional_text(limit):
    return serializers.CharField(max_length=limit, allow_blank=True, default='')


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = data.keys() - self.fields.keys()
            if unknown:
                raise serializers.ValidationError({key: 'Unsupported field.' for key in sorted(unknown)})
        return super().to_internal_value(data)


class AnnotationSerializer(StrictSerializer):
    id = identifier()
    role = code()
    highlight_category = code()
    short_explanation = optional_text(500)
    detailed_explanation = optional_text(4000)
    related_rule = optional_text(200)
    examples = serializers.ListField(
        child=serializers.CharField(max_length=500), max_length=10, default=list,
    )


class TokenSerializer(AnnotationSerializer):
    text = serializers.CharField(max_length=500, trim_whitespace=False)
    position = serializers.IntegerField(min_value=0, max_value=199)
    start = serializers.IntegerField(min_value=0, max_value=1000)
    end = serializers.IntegerField(min_value=1, max_value=1000)
    part_of_speech = code()
    morphology = serializers.DictField(child=serializers.CharField(max_length=64), default=dict)

    def validate_morphology(self, value):
        if len(value) > 16 or any(not re.fullmatch(CODE_PATTERN, key) for key in value):
            raise serializers.ValidationError('Use up to 16 features with lowercase identifiers.')
        return value


class ConstituentSerializer(AnnotationSerializer):
    token_ids = serializers.ListField(child=identifier(), min_length=1, max_length=200)


class TimelineEventSerializer(StrictSerializer):
    position = serializers.IntegerField(min_value=-100, max_value=100)
    label = serializers.CharField(max_length=80)
    description = optional_text(500)


class TimelineSerializer(StrictSerializer):
    events = TimelineEventSerializer(many=True, min_length=1, max_length=12)

    def validate_events(self, events):
        positions = [event['position'] for event in events]
        if positions != sorted(set(positions)):
            raise serializers.ValidationError('Positions must be unique and increasing.')
        return events


class TransformationSerializer(StrictSerializer):
    label = serializers.CharField(max_length=80)
    sentence = serializers.CharField(max_length=1000)


class KnowledgeCheckSerializer(StrictSerializer):
    question = serializers.CharField(max_length=500)
    options = serializers.ListField(
        child=serializers.CharField(max_length=500), min_length=2, max_length=8,
    )
    correct_index = serializers.IntegerField(min_value=0)
    explanation = serializers.CharField(max_length=2000)

    def validate(self, data):
        if data['correct_index'] >= len(data['options']):
            raise serializers.ValidationError({'correct_index': 'Select one of the available options.'})
        return data


class BreakdownContentSerializer(StrictSerializer):
    title = serializers.CharField(max_length=200)
    language = serializers.RegexField(
        r'\A[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8})*\Z', max_length=35, default='en',
    )
    cefr_level = serializers.ChoiceField(CEFR_LEVELS, allow_blank=True, default='')
    sentence = serializers.CharField(max_length=1000, trim_whitespace=False, allow_blank=True, default='')
    translation = optional_text(1000)
    topic = optional_text(120)
    tense = code()
    aspect = code()
    voice = code()
    sentence_type = code()
    short_explanation = optional_text(500)
    detailed_explanation = optional_text(8000)
    sentence_structure = optional_text(1000)
    tokens = TokenSerializer(many=True, max_length=200, required=False)
    constituents = ConstituentSerializer(many=True, max_length=100, required=False)
    timeline = TimelineSerializer(allow_null=True, default=None)
    transformations = TransformationSerializer(many=True, max_length=12, required=False)
    quiz = KnowledgeCheckSerializer(allow_null=True, required=False)

    def validate(self, data):
        tokens = data.setdefault('tokens', [])
        constituents = data.setdefault('constituents', [])
        if len(json.dumps(data, ensure_ascii=False)) > 200_000:
            raise serializers.ValidationError('Limit each breakdown to 200,000 characters of structured content.')
        sentence = data['sentence']
        positions, previous_end = {}, 0
        for index, token in enumerate(tokens):
            start, end = token['start'], token['end']
            if token['id'] in positions:
                raise serializers.ValidationError({'tokens': f'Token {index + 1} repeats an ID.'})
            if token['position'] != index:
                raise serializers.ValidationError({'tokens': 'Positions must start at zero and follow sentence order.'})
            if (
                start < previous_end or start >= end or end > len(sentence)
                or sentence[start:end] != token['text'] or not token['text'].strip()
                or sentence[previous_end:start].strip()
            ):
                raise serializers.ValidationError({'tokens': f'Token {index + 1} must align with the sentence and may only skip whitespace.'})
            positions[token['id']] = index
            previous_end = end
        if tokens and sentence[previous_end:].strip():
            raise serializers.ValidationError({'tokens': 'Include all visible characters, including punctuation.'})

        constituent_ids = set()
        for index, constituent in enumerate(constituents, 1):
            key = constituent['id']
            span = [positions.get(token_id, -1) for token_id in constituent['token_ids']]
            if key in constituent_ids or key in positions:
                raise serializers.ValidationError({'constituents': f'Constituent {index} repeats an ID.'})
            if span[0] < 0 or span != list(range(span[0], span[0] + len(span))):
                raise serializers.ValidationError({'constituents': f'Constituent {index} must reference consecutive tokens in order.'})
            constituent_ids.add(key)
        return data


def validate_publication(content):
    required = ('sentence', 'cefr_level', 'topic', 'sentence_structure', 'short_explanation',
                'detailed_explanation', 'tokens')
    errors = {field: 'Required to publish.' for field in required if not content[field] or
              (isinstance(content[field], str) and not content[field].strip())}
    for token in content['tokens']:
        if (token['role'] or token['highlight_category']) and not token['short_explanation']:
            errors.setdefault('tokens', []).append(f'Add a short explanation for token {token["id"]}.')
    for constituent in content['constituents']:
        if not constituent['role'] or not constituent['short_explanation']:
            errors.setdefault('constituents', []).append(f'Add a role and short explanation for {constituent["id"]}.')
    if errors:
        raise serializers.ValidationError(errors)


class RevisionExpectationSerializer(StrictSerializer):
    expected_version = serializers.IntegerField(required=False, min_value=1)


class BreakdownInputSerializer(BreakdownContentSerializer):
    id = identifier(required=False)
    expected_version = serializers.IntegerField(required=False, min_value=1)

    def validate_id(self, value):
        if self.instance and value != self.instance.pk:
            raise serializers.ValidationError('The ID cannot be changed.')
        if not self.instance and breakdown_exists(value):
            raise serializers.ValidationError('A breakdown with this ID already exists.')
        return value


class BreakdownSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = GrammarBreakdown
        fields = ('id', 'title', 'topic', 'tense', 'cefr_level', 'status', 'version',
                  'published_version', 'created_at', 'updated_at')
        read_only_fields = fields


class BreakdownDetailSerializer(BreakdownSummarySerializer):
    content = BreakdownContentSerializer(source='draft', read_only=True)

    class Meta(BreakdownSummarySerializer.Meta):
        fields = BreakdownSummarySerializer.Meta.fields + ('content',)


class PublishedBreakdownSerializer(serializers.ModelSerializer):
    id = serializers.CharField(source='breakdown_id', read_only=True)
    content = BreakdownContentSerializer(read_only=True)

    class Meta:
        model = GrammarBreakdownRevision
        fields = ('id', 'version', 'published_at', 'content')
        read_only_fields = fields


class LessonGrammarPreviewSerializer(StrictSerializer):
    markdown_content = serializers.CharField(trim_whitespace=False, allow_blank=True, max_length=200_000)
    lesson_id = serializers.CharField(required=False, max_length=100)

    refresh = serializers.BooleanField(default=False)


class GrammarReferenceSerializer(serializers.Serializer):
    id = serializers.CharField()
    start = serializers.IntegerField()
    end = serializers.IntegerField()
    line = serializers.IntegerField()
    mode = serializers.ChoiceField(('compact',))
    version = serializers.IntegerField(allow_null=True)


class GrammarReferenceIssueSerializer(serializers.Serializer):
    id = serializers.CharField(required=False)
    line = serializers.IntegerField()
    code = serializers.CharField()
    detail = serializers.CharField()


class LessonGrammarSerializer(serializers.Serializer):
    references = GrammarReferenceSerializer(many=True)
    breakdowns = serializers.DictField(child=PublishedBreakdownSerializer())
    issues = GrammarReferenceIssueSerializer(many=True)
