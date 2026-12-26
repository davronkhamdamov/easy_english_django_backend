from rest_framework import serializers

from django_app.features.grammar.models import GrammarTopicModel
from django_app.features.vocabulary.models import WordBankItem
from . import store


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({key: 'Unknown field.' for key in sorted(unknown)})
        return super().to_internal_value(data)


class SessionCreateSerializer(StrictSerializer):
    vocabulary_ids = serializers.ListField(child=serializers.UUIDField(), default=list, max_length=100)
    grammar_ids = serializers.ListField(child=serializers.CharField(max_length=100), default=list, max_length=100)

    def validate(self, data):
        if not data['vocabulary_ids'] and not data['grammar_ids']:
            raise serializers.ValidationError('Select at least one vocabulary item or grammar topic.')
        if store.using_graph():
            for field in ('vocabulary_ids', 'grammar_ids'):
                ids = list(dict.fromkeys(data[field]))
                if field == 'vocabulary_ids':
                    exists = store.visible_vocabulary_count(self.context['user'], ids) == len(ids)
                else:
                    exists = store.grammar_topics_exist(ids)
                if not exists:
                    raise serializers.ValidationError({field: 'One or more content IDs do not exist.'})
                data[field] = ids
        else:
            for field, model in [('vocabulary_ids', WordBankItem), ('grammar_ids', GrammarTopicModel)]:
                ids = list(dict.fromkeys(data[field]))
                queryset = WordBankItem.visible_to(self.context['user']) if model is WordBankItem else model.objects.all()
                if queryset.filter(pk__in=ids).count() != len(ids):
                    raise serializers.ValidationError({field: 'One or more content IDs do not exist.'})
                data[field] = ids
        return data


class RestSessionCreateSerializer(SessionCreateSerializer):
    delivery = serializers.ChoiceField(choices=['manual', 'plugin'], default='manual')


class SentenceSessionCreateSerializer(StrictSerializer):
    word_id = serializers.UUIDField(required=False)
    selected_words = serializers.ListField(
        child=serializers.CharField(max_length=100), required=False, allow_empty=False, max_length=100,
    )

    def validate(self, data):
        if len(data) != 1:
            raise serializers.ValidationError('Send either word_id or selected_words.')
        if 'selected_words' in data:
            words = {}
            for value in data['selected_words']:
                label = ' '.join(value.split())
                words.setdefault(label.lower(), label)
            data['selected_words'] = list(words.values())
        return data


class UsageSerializer(StrictSerializer):
    original_text = serializers.CharField(max_length=5000)
    is_correct = serializers.BooleanField()
    corrected_text = serializers.CharField(max_length=5000, allow_blank=True, default='')
    explanation = serializers.CharField(max_length=5000, allow_blank=True, default='')

    def validate(self, data):
        if not data['is_correct'] and (not data['corrected_text'] or not data['explanation']):
            raise serializers.ValidationError('Incorrect usage requires corrected_text and explanation.')
        return data


class ReportItemSerializer(StrictSerializer):
    kind = serializers.ChoiceField(choices=['vocabulary', 'grammar'])
    content_id = serializers.CharField(max_length=100, allow_null=True, default=None)
    label = serializers.CharField(max_length=200)
    status = serializers.ChoiceField(choices=['learning', 'learned'])
    usages = UsageSerializer(many=True, allow_empty=False, max_length=100)

    def validate(self, data):
        content_id = data['content_id']
        if content_id is not None:
            model = WordBankItem if data['kind'] == 'vocabulary' else GrammarTopicModel
            if data['kind'] == 'vocabulary':
                content_id = str(serializers.UUIDField().run_validation(content_id))
            if store.using_graph():
                exists = (
                    store.vocabulary_exists(content_id)
                    if data['kind'] == 'vocabulary'
                    else store.grammar_topic_exists(content_id)
                )
            else:
                exists = model.objects.filter(pk=content_id).exists()
            if not exists:
                raise serializers.ValidationError({'content_id': 'Content ID does not exist for this kind.'})
            data['content_id'] = content_id
        return data


def item_key(item):
    if item['content_id'] is not None:
        return 'id:' + item['content_id']
    return 'label:' + ' '.join(item['label'].lower().split())


class ReportSerializer(StrictSerializer):
    schema_version = serializers.ChoiceField(choices=[1])
    session_id = serializers.UUIDField()
    items = ReportItemSerializer(many=True, max_length=500)

    def validate_items(self, items):
        keys = [(item['kind'], item_key(item)) for item in items]
        if len(keys) != len(set(keys)):
            raise serializers.ValidationError('Combine usages of each item into a single report item.')
        return items
