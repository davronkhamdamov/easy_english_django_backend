"""Backend-neutral persistence helpers for practice content.

Local environments without NEO4J_URI keep using the Django ORM. When the graph
backend is enabled, practice content reads and writes go through the shared
row-graph repository instead.
"""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import PracticeContent

CONTENT_ORDERING = ('module', 'title', 'id')


def using_graph() -> bool:
    return graph_backend_enabled()


def _content_columns(item: PracticeContent) -> dict:
    return {
        field.attname: getattr(item, field.attname)
        for field in PracticeContent._meta.concrete_fields
    }


def list_content(
    *,
    include_drafts: bool = False,
    module: str | None = None,
    difficulty: str | None = None,
    search: str | None = None,
):
    """Return content rows in the model's default (module, title, id) order."""
    module_filter = module if module and module.lower() != 'all' else None
    difficulty_filter = difficulty if difficulty and difficulty.lower() != 'all' else None

    if using_graph():
        lookups = {}
        if not include_drafts:
            lookups['is_published'] = True
        if module_filter:
            lookups['module__iexact'] = module_filter
        if difficulty_filter:
            lookups['difficulty__iexact'] = difficulty_filter
        if search:
            lookups['title__icontains'] = search
        return GraphRepository(PracticeContent).filter(
            order_by=CONTENT_ORDERING,
            **lookups,
        )

    items = PracticeContent.objects.all() if include_drafts else PracticeContent.objects.filter(is_published=True)
    if module_filter:
        items = items.filter(module__iexact=module_filter)
    if difficulty_filter:
        items = items.filter(difficulty__iexact=difficulty_filter)
    if search:
        items = items.filter(title__icontains=search)
    return items


def get_content(
    item_id: str,
    *,
    published_only: bool = False,
    for_update: bool = False,
) -> PracticeContent:
    """Return one content row, optionally requiring that it is published."""
    if using_graph():
        lookups = {'id': item_id}
        if published_only:
            lookups['is_published'] = True
        return GraphRepository(PracticeContent).get(**lookups)

    queryset = PracticeContent.objects.all()
    if published_only:
        queryset = queryset.filter(is_published=True)
    if for_update:
        queryset = queryset.select_for_update()
    return queryset.get(pk=item_id)


def save_content(item: PracticeContent) -> PracticeContent:
    """Persist a newly created content instance."""
    if using_graph():
        return GraphRepository(PracticeContent).create(**_content_columns(item))
    item.save(force_insert=True)
    return item


def update_content(item: PracticeContent) -> PracticeContent:
    """Persist changes to an existing content instance."""
    if using_graph():
        return GraphRepository(PracticeContent).update(item)
    item.save()
    return item


def delete_content(item_id: str) -> int:
    """Delete a content row by id; return the number of deleted rows."""
    if using_graph():
        repository = GraphRepository(PracticeContent)
        try:
            item = repository.get_by_pk(item_id)
        except PracticeContent.DoesNotExist:
            return 0
        return repository.delete(item)
    deleted, _ = PracticeContent.objects.filter(id=item_id).delete()
    return deleted
