import re

from django.db.models import Exists, OuterRef
from django.db.models.functions import Lower

from django_app.features.vocabulary.models import WordBankItem
from django_app.shared.ai.client import AIEngineClient
from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository
from .models import SentenceBuilderPromptModel


def select_sentence_word(word_id=None, after_word_id=None):
    if graph_backend_enabled():
        return _select_sentence_word_graph(word_id=word_id, after_word_id=after_word_id)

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
    if graph_backend_enabled():
        prompt_rows = GraphRepository(SentenceBuilderPromptModel).filter(
            word_item=word, order_by='pk', limit=1
        )
        prompt = prompt_rows[0] if prompt_rows else None
        return {
            'word_id': str(word.pk),
            'target_word': word.word,
            'prompt_instructions': (
                prompt.prompt_instructions if prompt else
                f'Write a complete academic sentence using "{word.word}" naturally.'
            ),
            'grammar_focus': prompt.grammar_focus if prompt else '',
        }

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
    if graph_backend_enabled():
        return _check_free_sentence_graph(evaluation, phrases)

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


def _graph_public_words():
    words = GraphRepository(WordBankItem).filter(owner__isnull=True, order_by='pk')
    return [word for word in words if word.word]


def _select_sentence_word_graph(word_id=None, after_word_id=None):
    words = _graph_public_words()
    if word_id is not None:
        return next((word for word in words if str(word.pk) == str(word_id)), None)

    prompt_word_ids = {
        str(prompt.word_item_id)
        for prompt in GraphRepository(SentenceBuilderPromptModel).filter(order_by='pk')
    }
    curated = [word for word in words if str(word.pk) in prompt_word_ids]
    if curated:
        words = curated
    if after_word_id is not None:
        after = str(after_word_id)
        for word in words:
            if str(word.pk) > after:
                return word
    return words[0] if words else None


def _check_free_sentence_graph(evaluation, phrases):
    by_lower_word = {}
    for word in GraphRepository(WordBankItem).filter(owner__isnull=True):
        by_lower_word[word.word.lower()] = word
    matches = [
        word for lower_word, word in by_lower_word.items()
        if lower_word in phrases
    ]
    matches.sort(key=lambda word: phrases[word.word.lower()])
    return {
        'evaluation': evaluation,
        'word_bank_matches': [
            {'word_id': str(word.pk), 'word': word.word, 'cefr_level': word.cefr_level}
            for word in matches
        ],
    }
