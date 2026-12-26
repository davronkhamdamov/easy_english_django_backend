"""Backend selection for feedback persistence.

Local environments without NEO4J_URI keep using the Django ORM. Once NEO4J_URI
is configured (the VPS Aura deployment or a separate local Neo4j instance),
feedback reads and writes go through the graph repository.
"""

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository

from .models import FeedbackSubmission


def using_graph() -> bool:
    return graph_backend_enabled()


def find_or_create_submission(
    *,
    user,
    request_id,
    gateway_user_id: str,
    fields: dict,
) -> tuple[FeedbackSubmission, bool]:
    if using_graph():
        repository = GraphRepository(FeedbackSubmission)
        submission = repository.first(user=user, request_id=request_id)
        if submission is not None:
            return submission, False
        return (
            repository.create(
                user=user,
                request_id=request_id,
                gateway_user_id=gateway_user_id,
                **fields,
            ),
            True,
        )

    return FeedbackSubmission.objects.get_or_create(
        user=user,
        request_id=request_id,
        defaults={**fields, 'gateway_user_id': gateway_user_id},
    )


def list_submissions(*, category: str | None = None, status: str | None = None):
    if using_graph():
        lookups = {}
        if category:
            lookups['category'] = category
        if status:
            lookups['status'] = status
        return GraphRepository(FeedbackSubmission).filter(
            order_by=('-created_at', '-id'),
            **lookups,
        )

    queryset = FeedbackSubmission.objects.all()
    if category:
        queryset = queryset.filter(category=category)
    if status:
        queryset = queryset.filter(status=status)
    return queryset


def get_submission(pk):
    if using_graph():
        return GraphRepository(FeedbackSubmission).get_by_pk(pk)
    return FeedbackSubmission.objects.get(pk=pk)


def update_status(submission: FeedbackSubmission, new_status: str) -> None:
    if using_graph():
        GraphRepository(FeedbackSubmission).update(submission, status=new_status)
        return
    submission.status = new_status
    submission.save(update_fields=('status', 'updated_at'))
