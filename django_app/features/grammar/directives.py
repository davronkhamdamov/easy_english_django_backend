"""Parse standalone, empty grammar blocks while preserving the original Markdown."""
import re
from dataclasses import dataclass

ID_PATTERN = r'[A-Za-z0-9_-]{1,64}'
OPENING = re.compile(r'^ {0,3}:::grammar(?=[^\w-]|$)')
ATTRIBUTES = re.compile(r'\{[ \t]*((?:[a-z_]+="[^"\n]*"(?:[ \t]+[a-z_]+="[^"\n]*")*)?)[ \t]*\}[ \t]*\Z')
ATTRIBUTE = re.compile(r'([a-z_]+)="([^"]*)"')
CLOSING = re.compile(r'^ {0,3}:::[ \t]*$')
FENCE = re.compile(r'^ {0,3}(`{3,}(?!`)(?=[^`]*$)|~{3,})(.*)$')
RAW_BLOCK = re.compile(r'^ {0,3}<(pre|script|style|textarea)(?=[\s>]|$)', re.IGNORECASE)
MAX_REFERENCES = 50
MAX_ARTICLE_LENGTH = 200_000


@dataclass(frozen=True)
class GrammarReference:
    id: str
    start: int
    end: int
    line: int
    mode: str = 'compact'


def parse_grammar_directives(markdown):
    references, issues = [], []
    lines = markdown.split('\n')
    fence = None
    html_end = None
    offset = 0
    for index, raw in enumerate(lines):
        start = offset
        offset += len(raw) + 1
        line = raw.removesuffix('\r')
        if fence:
            marker, length = fence
            if re.fullmatch(rf' {{0,3}}{marker}{{{length},}}[ \t]*', line):
                fence = None
            continue
        if not html_end:
            raw_block = RAW_BLOCK.match(line)
            if raw_block:
                html_end = f'</{raw_block[1].lower()}>'
            elif re.match(r'^ {0,3}<!--', line):
                html_end = '-->'
        if html_end:
            if html_end in line.lower():
                html_end = None
            continue
        match = FENCE.match(line)
        if match:
            marker = match[1]
            fence = (marker[0], len(marker))
            continue
        opening = OPENING.match(line)
        if not opening:
            continue

        row = index + 1
        if len(markdown) > MAX_ARTICLE_LENGTH:
            return [], [{'line': row, 'code': 'too_long', 'detail': 'Articles with grammar blocks may contain up to 200,000 characters.'}]
        if len(references) + len(issues) >= MAX_REFERENCES:
            issues.append({'line': row, 'code': 'too_many', 'detail': 'Use at most 50 grammar blocks per article.'})
            break
        match = ATTRIBUTES.fullmatch(line[opening.end():])
        pairs = ATTRIBUTE.findall(match[1]) if match else []
        attributes = dict(pairs)
        if (
            not match or len(pairs) != len(attributes) or attributes.keys() - {'id', 'mode'}
            or not re.fullmatch(ID_PATTERN, attributes.get('id', ''))
            or attributes.get('mode', 'compact') != 'compact'
        ):
            issues.append({'line': row, 'code': 'invalid_attributes', 'detail': 'Use a grammar ID and optional mode="compact".'})
            continue
        if row >= len(lines) or not CLOSING.fullmatch(lines[row].removesuffix('\r')):
            issues.append({'line': row, 'code': 'invalid_block', 'detail': 'Close the empty grammar block with ::: on the next line.'})
            continue
        references.append(GrammarReference(attributes['id'], start, offset + len(lines[row]), row))

    return references, issues
