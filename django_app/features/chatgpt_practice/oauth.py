"""OAuth authorization server for linking a signed-in Easy English learner."""
import base64
import hashlib
import json
import logging
import os
import re
import secrets
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from rest_framework import exceptions, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from django_app.shared.authentication.gateway import GatewayHeaderAuthentication
from .mcp.config import MCPConfig
from .models import ChatGPTOAuthGrant

CLIENT_ID = 'https://chatgpt.com/oauth/client.json'
REDIRECT_URI = 'https://chatgpt.com/connector_platform_oauth_redirect'
SCOPES = ('practice:read', 'practice:write', 'offline_access')
REQUIRED_SCOPES = frozenset(SCOPES[:2])
API_PREFIX = '/api/v1/chatgpt-practice/oauth'
ACCESS_SECONDS = 900
APPROVAL_SECONDS = 600
logger = logging.getLogger('django.server')


def config():
    if not os.environ.get('EASY_ENGLISH_OAUTH_SIGNING_KEY_FILE'):
        return None
    return MCPConfig.from_env()


def oauth_error(error, status_code=400):
    return JsonResponse({'error': error}, status=status_code)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def urlsafe(data):
    return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')


@lru_cache(maxsize=2)
def signing_key(filename):
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

    key = load_pem_private_key(Path(filename).read_bytes(), password=None)
    if not isinstance(key, RSAPrivateKey) or key.key_size < 2048:
        raise ValueError('OAuth signing requires an RSA key of at least 2048 bits.')
    return key


def key_data(key):
    numbers = key.public_key().public_numbers()
    modulus = numbers.n.to_bytes((numbers.n.bit_length() + 7) // 8, 'big')
    exponent = numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, 'big')
    return {
        'kty': 'RSA', 'use': 'sig', 'alg': 'RS256',
        'n': urlsafe(modulus), 'e': urlsafe(exponent), 'kid': urlsafe(hashlib.sha256(modulus).digest()),
    }


@require_GET
def metadata(request):
    cfg = config()
    if cfg is None:
        return oauth_error('temporarily_unavailable', 503)
    return JsonResponse({
        'issuer': cfg.issuer,
        'authorization_endpoint': cfg.issuer.rstrip('/') + API_PREFIX + '/authorize/',
        'token_endpoint': cfg.issuer.rstrip('/') + API_PREFIX + '/token/',
        'jwks_uri': cfg.jwks_url,
        'authorization_response_iss_parameter_supported': True,
        'client_id_metadata_document_supported': True,
        'response_types_supported': ['code'],
        'grant_types_supported': ['authorization_code', 'refresh_token'],
        'code_challenge_methods_supported': ['S256'],
        'token_endpoint_auth_methods_supported': ['none'],
        'scopes_supported': list(SCOPES),
    })


@require_GET
def jwks(request):
    if config() is None:
        return oauth_error('temporarily_unavailable', 503)
    key = signing_key(os.environ['EASY_ENGLISH_OAUTH_SIGNING_KEY_FILE'])
    return JsonResponse({'keys': [key_data(key)]})


def chatgpt_client_allowed():
    # Fetch only the pinned ChatGPT client document. Caller input never becomes a URL.
    if cache.get('chatgpt_oauth_client_verified'):
        return True
    try:
        with urlopen(CLIENT_ID, timeout=5) as response:
            if response.geturl() != CLIENT_ID:
                return False
            doc = json.loads(response.read(65537))
        methods = doc.get('token_endpoint_auth_methods_supported', [doc.get('token_endpoint_auth_method')])
        if (doc.get('client_id') == CLIENT_ID and REDIRECT_URI in doc.get('redirect_uris', [])
                and 'none' in methods):
            cache.set('chatgpt_oauth_client_verified', True, 300)
            return True
    except (URLError, ValueError, TypeError, AttributeError):
        pass
    return False


@never_cache
@csrf_protect
@require_http_methods(['GET', 'POST'])
def authorize(request):
    cfg = config()
    if cfg is None:
        return oauth_error('temporarily_unavailable', 503)
    if request.method == 'POST':
        return continue_authorization(request, cfg)

    query = request.GET
    scope = set(query.get('scope', 'practice:read practice:write').split())
    state = query.get('state', '')
    challenge = query.get('code_challenge', '')
    if (query.get('client_id') != CLIENT_ID or query.get('redirect_uri') != REDIRECT_URI
            or query.get('response_type') != 'code' or query.get('resource') != cfg.public_url
            or query.get('code_challenge_method') != 'S256' or not re.fullmatch(r'[A-Za-z0-9_-]{43}', challenge)
            or not state or len(state) > 512):
        return oauth_error('invalid_request')
    if not REQUIRED_SCOPES <= scope <= set(SCOPES):
        return HttpResponseRedirect(REDIRECT_URI + '?' + urlencode({
            'error': 'invalid_scope',
            'error_description': 'Easy English needs practice:read and practice:write to save exercise results.',
            'state': state,
            'iss': cfg.issuer,
        }))
    if not chatgpt_client_allowed():
        return oauth_error('temporarily_unavailable', 503)

    handle = secrets.token_urlsafe(32)
    approval = secrets.token_urlsafe(18)
    now = timezone.now()
    ChatGPTOAuthGrant.objects.filter(expires_at__lte=now).delete()
    ChatGPTOAuthGrant.objects.create(
        browser_hash=digest(handle), approval_hash=digest(approval), client_id=CLIENT_ID,
        redirect_uri=REDIRECT_URI, resource=cfg.public_url, challenge=challenge,
        scope=' '.join(s for s in SCOPES if s in scope), state=state,
        expires_at=now + timedelta(seconds=APPROVAL_SECONDS),
    )
    return approval_page(request, handle, approval, 'practice:write' in scope)


def approval_page(request, handle, approval, can_write, pending=False):
    response = render(request, 'chatgpt_practice/authorize.html', {
        'handle': handle, 'approval': approval, 'can_write': can_write, 'pending': pending,
    })
    # Keep the form's same-origin POST identifiable to Django's CSRF middleware.
    response['Referrer-Policy'] = 'same-origin'
    response['Content-Security-Policy'] = "default-src 'none'; style-src 'unsafe-inline'; form-action 'self' https://chatgpt.com; frame-ancestors 'none'"
    return response


@transaction.atomic
def continue_authorization(request, cfg):
    handle = request.POST.get('handle', '')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', handle):
        return oauth_error('invalid_request')
    grant = ChatGPTOAuthGrant.objects.select_for_update().filter(
        browser_hash=digest(handle), expires_at__gt=timezone.now(), resource=cfg.public_url,
    ).first()
    if grant is None:
        return oauth_error('invalid_request')
    response = {'state': grant.state, 'iss': cfg.issuer}
    if request.POST.get('decision') == 'cancel':
        response['error'] = 'access_denied'
        grant.delete()
    elif grant.user_id is None:
        approval = request.POST.get('approval', '')
        if not re.fullmatch(r'[A-Za-z0-9_-]{24}', approval) or digest(approval) != grant.approval_hash:
            return oauth_error('invalid_request')
        return approval_page(request, handle, approval, 'practice:write' in grant.scope.split(), pending=True)
    else:
        code = secrets.token_urlsafe(32)
        grant.browser_hash = None
        grant.code_hash = digest(code)
        grant.expires_at = timezone.now() + timedelta(minutes=2)
        grant.save(update_fields=['browser_hash', 'code_hash', 'expires_at'])
        response['code'] = code
        logger.info('ChatGPT OAuth: authorization code issued')
    return HttpResponseRedirect(grant.redirect_uri + '?' + urlencode(response))


class OAuthApprovalAuthentication(GatewayHeaderAuthentication):
    def authenticate(self, request):
        gateway_secret = os.environ.get('EASY_ENGLISH_OAUTH_GATEWAY_SECRET', '')
        supplied_secret = request.headers.get('X-Easy-English-OAuth-Gateway', '')
        if not gateway_secret or not secrets.compare_digest(digest(supplied_secret), digest(gateway_secret)):
            raise exceptions.AuthenticationFailed('Approval requires a signed-in Easy English app.')
        return super().authenticate(request)


class ConnectionStatusView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        linked = ChatGPTOAuthGrant.objects.filter(
            user=request.user,
            client_id=CLIENT_ID,
            refresh_hash__isnull=False,
            expires_at__gt=timezone.now(),
        ).exists()
        response = Response({'linked': linked})
        response['Cache-Control'] = 'no-store'
        return response


class ApproveView(APIView):
    authentication_classes = [OAuthApprovalAuthentication]
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        if config() is None or not request.user.is_active or request.user._state.adding:
            return Response(status=status.HTTP_403_FORBIDDEN)

        code = request.data.get('code') if isinstance(request.data, dict) else None
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9_-]{24}', code):
            return Response({'detail': 'Enter the link code shown in ChatGPT.'}, status=400)
        updated = ChatGPTOAuthGrant.objects.filter(
            approval_hash=digest(code), expires_at__gt=timezone.now(), user__isnull=True,
        ).update(user=request.user, approval_hash=None)
        if not updated:
            return Response({'detail': 'This link code expired or was already used.'}, status=400)
        return Response({'result': 'approved'})


@never_cache
@csrf_exempt
@require_POST
@transaction.atomic
def token(request):
    cfg = config()
    if cfg is None:
        return oauth_error('temporarily_unavailable', 503)
    data = request.POST
    if data.get('client_id') != CLIENT_ID or request.headers.get('Authorization') or data.get('client_secret'):
        logger.warning('ChatGPT OAuth: token exchange rejected (unexpected OAuth client or authentication method)')
        return oauth_error('invalid_client', 401)
    grant_type = data.get('grant_type')
    resource = data.get('resource')
    # The grant already binds the resource, even if the client omits it here.
    if resource is not None and resource != cfg.public_url:
        logger.warning('ChatGPT OAuth: token exchange rejected (resource mismatch)')
        return oauth_error('invalid_target')
    if grant_type == 'authorization_code':
        value = data.get('code', '')
        lookup = {'code_hash': digest(value)}
    elif grant_type == 'refresh_token':
        value = data.get('refresh_token', '')
        lookup = {'refresh_hash': digest(value)}
    else:
        return oauth_error('unsupported_grant_type')
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', value):
        logger.warning('ChatGPT OAuth: token exchange rejected (missing or malformed grant)')
        return oauth_error('invalid_grant')

    now = timezone.now()
    grant = ChatGPTOAuthGrant.objects.select_for_update().filter(
        client_id=CLIENT_ID, resource=cfg.public_url, expires_at__gt=now, **lookup,
    ).first()
    if grant is None or grant.user_id is None or not grant.user.is_active:
        logger.warning('ChatGPT OAuth: token exchange rejected (unknown, expired, or used grant)')
        return oauth_error('invalid_grant')
    if grant_type == 'authorization_code':
        verifier = data.get('code_verifier', '')
        if (data.get('redirect_uri') != grant.redirect_uri
                or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}', verifier)
                or not secrets.compare_digest(urlsafe(hashlib.sha256(verifier.encode()).digest()), grant.challenge)):
            logger.warning('ChatGPT OAuth: token exchange rejected (callback or PKCE mismatch)')
            return oauth_error('invalid_grant')
        grant.expires_at = now + timedelta(days=30)
    elif data.get('scope') and set(data['scope'].split()) != set(grant.scope.split()):
        return oauth_error('invalid_scope')

    access_token = issue_access_token(cfg, grant, now)
    refresh = secrets.token_urlsafe(32)
    grant.code_hash = None
    grant.refresh_hash = digest(refresh)
    grant.save(update_fields=['code_hash', 'refresh_hash', 'expires_at'])
    logger.info('ChatGPT OAuth: token exchange succeeded (%s)', grant_type)
    return JsonResponse({
        'access_token': access_token, 'token_type': 'Bearer', 'expires_in': ACCESS_SECONDS,
        'refresh_token': refresh, 'scope': grant.scope,
    })


def issue_access_token(cfg, grant, now):
    import jwt

    key = signing_key(os.environ['EASY_ENGLISH_OAUTH_SIGNING_KEY_FILE'])
    return jwt.encode({
        'iss': cfg.issuer, 'sub': str(grant.user_id), 'aud': grant.resource,
        'iat': now, 'exp': now + timedelta(seconds=ACCESS_SECONDS),
        'client_id': grant.client_id, 'scope': grant.scope, cfg.user_claim: str(grant.user_id),
    }, key, algorithm='RS256', headers={'kid': key_data(key)['kid']})
