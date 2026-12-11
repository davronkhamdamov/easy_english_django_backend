import hashlib
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient

from . import oauth
from .models import ChatGPTOAuthGrant

try:
    import jwt
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
except ImportError:
    jwt = None

ISSUER = 'https://api.easy-english.test/'
RESOURCE = 'https://mcp.easy-english.test/mcp'
PREFIX = oauth.API_PREFIX + '/'
VERIFIER = 'a' * 43


@override_settings(CSRF_TRUSTED_ORIGINS=[ISSUER.rstrip('/')])
@override_settings(GATEWAY_SECRET='test-identity-gateway-secret')
class OAuthFlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='learner', email='learner@example.test')
        self.client = Client(enforce_csrf_checks=True)
        temp = self.enterContext(TemporaryDirectory())
        self.key_path = Path(temp) / 'oauth.pem'
        self.enterContext(patch.dict(os.environ, {
            'EASY_ENGLISH_OAUTH_ISSUER': ISSUER,
            'EASY_ENGLISH_OAUTH_JWKS_URL': ISSUER.rstrip('/') + PREFIX + 'jwks/',
            'EASY_ENGLISH_OAUTH_JWKS_FETCH_URL': 'http://127.0.0.1:8001' + PREFIX + 'jwks/',
            'EASY_ENGLISH_MCP_URL': RESOURCE,
            'EASY_ENGLISH_OAUTH_SIGNING_KEY_FILE': str(self.key_path),
            'EASY_ENGLISH_OAUTH_GATEWAY_SECRET': 'private-test-gateway-secret',
        }))
        self.enterContext(patch.object(oauth, 'chatgpt_client_allowed', return_value=True))

    def authorize(self, **overrides):
        return self.client.get(PREFIX + 'authorize/', {
            'response_type': 'code', 'client_id': oauth.CLIENT_ID,
            'redirect_uri': oauth.REDIRECT_URI, 'resource': RESOURCE,
            'code_challenge_method': 'S256',
            'code_challenge': oauth.urlsafe(hashlib.sha256(VERIFIER.encode()).digest()),
            'state': 'chatgpt-state', 'scope': 'practice:read practice:write offline_access',
            **overrides,
        })

    def approve(self, code, secret='private-test-gateway-secret'):
        return self.client.post(
            PREFIX + 'approve/', {'code': code}, content_type='application/json',
            HTTP_X_USER_ID=str(self.user.pk), HTTP_X_EASY_ENGLISH_OAUTH_GATEWAY=secret,
            HTTP_X_GATEWAY_SECRET='test-identity-gateway-secret',
        )

    def continue_link(self, page, decision='continue'):
        return self.client.post(PREFIX + 'authorize/', {
            'handle': page.context['handle'], 'approval': page.context['approval'],
            'decision': decision,
        }, HTTP_ORIGIN=ISSUER.rstrip('/'), HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value)

    def test_metadata_and_untrusted_approval(self):
        metadata = self.client.get('/.well-known/oauth-authorization-server').json()
        self.assertEqual(metadata['issuer'], ISSUER)
        self.assertEqual(metadata['token_endpoint'], ISSUER.rstrip('/') + PREFIX + 'token/')
        self.assertEqual(metadata['code_challenge_methods_supported'], ['S256'])
        self.assertEqual(self.authorize(redirect_uri='https://example.test/callback').status_code, 400)
        self.assertEqual(self.authorize(resource='https://example.test/mcp').status_code, 400)
        read_only = self.authorize(scope='practice:read')
        self.assertEqual(parse_qs(urlsplit(read_only['Location']).query)['error'], ['invalid_scope'])

        page = self.authorize()
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, f'easyenglish://link/chatgpt?code={page.context["approval"]}')
        self.assertContains(page, 'Profile → Link ChatGPT')
        self.assertEqual(page.headers['Referrer-Policy'], 'same-origin')
        self.assertEqual(self.client.post(PREFIX + 'authorize/', {'handle': page.context['handle']}).status_code, 403)
        self.assertEqual(self.client.post(
            PREFIX + 'authorize/', {'handle': page.context['handle']},
            HTTP_ORIGIN='null', HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value,
        ).status_code, 403)
        self.assertEqual(self.approve(page.context['approval'], secret='forged').status_code, 401)
        self.assertIsNone(ChatGPTOAuthGrant.objects.get().user_id)
        self.assertContains(self.continue_link(page), 'Approval is still pending')
        redirect = self.continue_link(page, decision='cancel')
        self.assertEqual(parse_qs(urlsplit(redirect['Location']).query), {
            'iss': [ISSUER], 'state': ['chatgpt-state'], 'error': ['access_denied'],
        })

    @unittest.skipIf(jwt is None, 'Install requirements-mcp.txt to exercise RS256 signing.')
    def test_link_exchange_and_rotate(self):
        status_client = APIClient()
        status_url = PREFIX + 'status/'
        self.assertIn(status_client.get(status_url).status_code, (401, 403))
        status_client.force_authenticate(self.user)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        page = self.authorize()
        self.assertEqual(self.approve(page.context['approval']).status_code, 200)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})
        self.assertEqual(self.approve(page.context['approval']).status_code, 400)
        redirect = self.continue_link(page)
        self.assertTrue(redirect['Location'].startswith(oauth.REDIRECT_URI + '?'))
        callback = parse_qs(urlsplit(redirect['Location']).query)
        self.assertEqual(callback['iss'], [ISSUER])
        self.assertEqual(callback['state'], ['chatgpt-state'])
        self.assertEqual(self.continue_link(page).status_code, 400)

        exchange = {
            'grant_type': 'authorization_code', 'client_id': oauth.CLIENT_ID,
            'code': callback['code'][0], 'code_verifier': VERIFIER,
            'resource': RESOURCE, 'redirect_uri': oauth.REDIRECT_URI,
        }
        self.assertEqual(self.client.post(PREFIX + 'token/', {**exchange, 'code_verifier': 'b' * 43}).status_code, 400)
        self.assertEqual(self.client.post(
            PREFIX + 'token/', {**exchange, 'resource': 'https://example.test/mcp'},
        ).json()['error'], 'invalid_target')
        response = self.client.post(PREFIX + 'token/', {
            name: value for name, value in exchange.items() if name != 'resource'
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(status_client.get(status_url).json(), {'linked': True})
        other = get_user_model().objects.create_user(username='other-learner', email='other@example.test')
        status_client.force_authenticate(other)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(self.client.post(PREFIX + 'token/', exchange).status_code, 400)
        tokens = response.json()
        jwks = self.client.get(PREFIX + 'jwks/').json()
        self.assertNotIn('d', jwks['keys'][0])
        claims = jwt.decode(tokens['access_token'], jwt.PyJWK.from_dict(jwks['keys'][0]).key,
                            algorithms=['RS256'], audience=RESOURCE, issuer=ISSUER)
        self.assertEqual(claims['easy_english_user_id'], str(self.user.pk))
        self.assertIn('practice:write', claims['scope'].split())
        from .mcp.auth import OAuthTokenVerifier

        verifier = OAuthTokenVerifier(oauth.config())
        self.assertEqual(verifier.jwks.uri, 'http://127.0.0.1:8001' + PREFIX + 'jwks/')
        with patch.object(verifier.jwks, 'fetch_data', return_value=jwks):
            self.assertEqual(verifier.verify_sync(tokens['access_token']).user_id, str(self.user.pk))

        refresh = {
            'grant_type': 'refresh_token', 'client_id': oauth.CLIENT_ID,
            'resource': RESOURCE, 'refresh_token': tokens['refresh_token'],
        }
        refreshed = self.client.post(PREFIX + 'token/', refresh)
        self.assertEqual(refreshed.status_code, 200)
        self.assertNotEqual(refreshed.json()['refresh_token'], tokens['refresh_token'])
        self.assertEqual(self.client.post(PREFIX + 'token/', refresh).status_code, 400)
