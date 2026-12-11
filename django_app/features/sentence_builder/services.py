import re

from django.db.models import Exists, OuterRef
from django.db.models.functions import Lower

from django_app.features.vocabulary.models import WordBankItem
from django_app.shared.ai.client import AIEngineClient
from .models import SentenceBuilderPromptModel


def select_sentence_word(word_id=None, after_word_id=None):
    words = WordBankItem.objects.filter(owner__isnull=True).exclude(word='').order_by('pk')
    if word_id is not None:
        return words.filter(pk=word_id).first()

    curated = words.filter(Exists(SentenceBuilderPromptModel.objects.filter(word_item=OuterRef('pk'))))
    if curated.exists():
        words = curated
    if after_word_id is not None:
        next_word = words.filter(pk__gt=after_word_id).first()
        if next_word is not None:
            return next_word
    return words.first()


def sentence_prompt(word):
    prompt = SentenceBuilderPromptModel.objects.filter(word_item=word).order_by('pk').first()
    return {
        'word_id': str(word.pk),
        'target_word': word.word,
        'prompt_instructions': (
            prompt.prompt_instructions if prompt else
            f'Write a complete academic sentence using "{word.word}" naturally.'
        ),
        'grammar_focus': prompt.grammar_focus if prompt else '',
    }


def check_free_sentence(sentence):
    evaluation = AIEngineClient().evaluate_free_sentence(sentence)
    phrases = {}
    for segment in re.split(r'[^\w\s’\'-]+', sentence.lower()):
        tokens = re.findall(r"[^\W_]+(?:['’-][^\W_]+)*", segment)
        for start in range(len(tokens)):
            for length in range(1, min(5, len(tokens) - start) + 1):
                phrase = ' '.join(tokens[start:start + length])
                phrases.setdefault(phrase, len(phrases))
    matches = (
        WordBankItem.objects.filter(owner__isnull=True).annotate(normalized_word=Lower('word'))
        .filter(normalized_word__in=phrases)
        .values('id', 'word', 'cefr_level', 'normalized_word')
    )
    return {
        'evaluation': evaluation,
        'word_bank_matches': [
            {'word_id': str(match['id']), 'word': match['word'], 'cefr_level': match['cefr_level']}
            for match in sorted(matches, key=lambda match: phrases[match['normalized_word']])
        ],
    }
