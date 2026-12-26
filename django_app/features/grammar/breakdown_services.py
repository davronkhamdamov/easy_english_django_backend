from dataclasses import asdict

from django.db.models import F, Q
from rest_framework.exceptions import ValidationError

from django_app.shared.graph_repository import GraphRepository

from .breakdown_serializers import PublishedBreakdownSerializer
from .directives import parse_grammar_directives
from .models import GrammarBreakdown, GrammarBreakdownRevision, GrammarLessonBreakdown
from .store import using_graph


def published_revisions():
    if using_graph():
        revisions = []
        for item in GraphRepository(GrammarBreakdown).filter(
            status=GrammarBreakdown.Status.PUBLISHED
        ):
            if item.published_version is None:
                continue
            revision = GraphRepository(GrammarBreakdownRevision).first(
                breakdown_id=item.pk, version=item.published_version
            )
            if revision is not None:
                revisions.append(revision)
        return revisions
    return GrammarBreakdownRevision.objects.filter(
        breakdown__status=GrammarBreakdown.Status.PUBLISHED,
        version=F('breakdown__published_version'),
    )


def get_bindings(lesson_id, ids):
    if lesson_id is None:
        return {}
    if using_graph():
        links = GraphRepository(GrammarLessonBreakdown).filter(
            lesson_id=lesson_id,
            breakdown_id__in=ids,
            breakdown__status=GrammarBreakdown.Status.PUBLISHED,
            select_related=('revision',),
        )
        return {
            link.breakdown_id: link.revision
            for link in links
            if link.revision is not None
        }
    links = GrammarLessonBreakdown.objects.filter(
        lesson_id=lesson_id, breakdown_id__in=ids, breakdown__status=GrammarBreakdown.Status.PUBLISHED,
    ).select_related('revision')
    return {link.breakdown_id: link.revision for link in links}


def resolve_references(markdown, lesson_id=None, *, preview=False, refresh=False, lock=False):
    references, issues = parse_grammar_directives(markdown)
    ids = {reference.id for reference in references}
    if not ids:
        return references, issues, {}

    if using_graph():
        catalog = {
            item.pk: item
            for item in GraphRepository(GrammarBreakdown).filter(
                id__in=ids, order_by='id'
            )
        }
    else:
        catalog = GrammarBreakdown.objects.filter(pk__in=ids).only('status', 'published_version').order_by('pk')
        if lock:
            catalog = catalog.select_for_update()
        catalog = {item.pk: item for item in catalog}
    revisions = {} if refresh else get_bindings(lesson_id, ids)
    if preview:
        if using_graph():
            missing = {
                key: item.published_version
                for key, item in catalog.items()
                if key not in revisions
                and item.status == GrammarBreakdown.Status.PUBLISHED
                and item.published_version is not None
            }
            if missing:
                for item in GraphRepository(GrammarBreakdownRevision).filter(
                    breakdown_id__in=list(missing)
                ):
                    if missing.get(item.breakdown_id) == item.version:
                        revisions[item.breakdown_id] = item
        else:
            latest = Q()
            for key, item in catalog.items():
                if key not in revisions and item.status == GrammarBreakdown.Status.PUBLISHED:
                    latest |= Q(breakdown_id=key, version=item.published_version)
            if latest:
                revisions.update((item.breakdown_id, item) for item in GrammarBreakdownRevision.objects.filter(latest))

    resolved = {}
    for reference in references:
        key = reference.id
        item = catalog.get(key)
        revision = revisions.get(key)
        if item and item.status == GrammarBreakdown.Status.PUBLISHED and revision:
            resolved[key] = revision
            continue
        if item and item.status == GrammarBreakdown.Status.PUBLISHED:
            code = 'unbound'
        elif not preview:
            # Public responses do not reveal whether unpublished catalog entries exist.
            code = 'unavailable'
        elif item and item.status == GrammarBreakdown.Status.ARCHIVED:
            code = 'archived'
        elif item:
            code = 'unpublished'
        else:
            code = 'missing'
        issues.append({
            'line': reference.line, 'id': key, 'code': code,
            'detail': f'Grammar breakdown "{key}" is {code}.',
        })
    return references, sorted(issues, key=lambda issue: issue['line']), resolved


def bind_lesson_references(markdown, lesson_id=None, *, refresh=False):
    _, issues, revisions = resolve_references(markdown, lesson_id, preview=True, refresh=refresh, lock=True)
    if issues:
        raise ValidationError({'markdown_content': [
            f'Line {issue["line"]}: {issue["detail"]}' for issue in issues
        ]})
    return revisions


def save_bindings(lesson, revisions):
    if using_graph():
        repository = GraphRepository(GrammarLessonBreakdown)
        existing = {
            link.breakdown_id: link
            for link in repository.filter(lesson_id=lesson.pk)
        }
        for key, link in existing.items():
            if key not in revisions:
                repository.delete(link)
        for key, revision in revisions.items():
            link = existing.get(key)
            if link is None:
                repository.create(
                    lesson_id=lesson.pk, breakdown_id=key, revision=revision
                )
            elif link.revision_id != revision.pk:
                repository.update(link, revision=revision)
        return
    links = lesson.grammar_references
    links.exclude(breakdown_id__in=revisions).delete()
    for key, revision in revisions.items():
        links.update_or_create(breakdown_id=key, defaults={'revision': revision})


def lesson_grammar_payload(markdown, lesson_id=None, *, preview=False, refresh=False):
    references, issues, resolved = resolve_references(markdown, lesson_id, preview=preview, refresh=refresh)
    return {
        'references': [
            {**asdict(reference), 'version': resolved[reference.id].version if reference.id in resolved else None}
            for reference in references
        ],
        'breakdowns': {key: PublishedBreakdownSerializer(revision).data for key, revision in resolved.items()},
        'issues': issues,
    }
