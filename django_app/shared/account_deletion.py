import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import HttpResponse
from django.utils.crypto import constant_time_compare
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods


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

    get_user_model().objects.filter(Q(pk=user_id) | Q(username=gateway_id)).delete()
    return HttpResponse(status=204)
