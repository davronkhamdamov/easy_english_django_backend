import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import HttpResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from django_app.shared.graph import graph_backend_enabled
from django_app.shared.graph_repository import GraphRepository


@csrf_exempt
@require_http_methods(['DELETE'])
def delete_gateway_account(request, gateway_id):
    secret = request.headers.get('X-Gateway-Secret', '')
    if not settings.GATEWAY_SECRET or not constant_time_compare(secret, settings.GATEWAY_SECRET):
        return HttpResponse(status=403)

    try:
        user_id = uuid.UUID(gateway_id)
    except ValueError:
        user_id = uuid.uuid5(uuid.NAMESPACE_DNS, gateway_id)

    user_model = get_user_model()
    if graph_backend_enabled():
        repository = GraphRepository(user_model)
        matched = {user.pk: user for user in repository.filter(id=user_id)}
        matched.update({user.pk: user for user in repository.filter(username=gateway_id)})
        for user in matched.values():
            repository.delete(user)
    else:
        user_model.objects.filter(Q(pk=user_id) | Q(username=gateway_id)).delete()
    return HttpResponse(status=204)
