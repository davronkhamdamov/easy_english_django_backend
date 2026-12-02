"""Run after installing requirements-mcp.txt; never substitutes mocked SDK modules."""
import asyncio
import importlib.util
import time
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from django.test import SimpleTestCase

AVAILABLE = all(importlib.util.find_spec(name) for name in ('mcp', 'jwt', 'cryptography', 'httpx'))


@unittest.skipUnless(AVAILABLE, 'Install requirements-mcp.txt for OAuth and MCP transport tests.')
class OAuthVerifierTests(SimpleTestCase):
    def setUp(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        from django_app.features.chatgpt_practice.mcp.auth import OAuthTokenVerifier
        from django_app.features.chatgpt_practice.mcp.config import MCPConfig
        self.jwt = jwt
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.config = MCPConfig('https://mcp.easy-english.uz/mcp', 'https://auth.example.test', 'https://auth.example.test/keys')
        self.verifier = OAuthTokenVerifier(self.config)
        self.claims = {
            'iss': self.config.issuer, 'aud': self.config.public_url, 'sub': 'provider-subject',
            'iat': int(time.time()), 'exp': int(time.time()) + 600,
            'scope': 'practice:read practice:write', 'client_id': 'test-client',
            'easy_english_user_id': str(uuid4()),
        }

    def verify(self, claims, key=None):
        token = self.jwt.encode(claims, key or self.key, algorithm='RS256', headers={'kid': 'test'})
        with patch.object(self.verifier.jwks, 'get_signing_key_from_jwt') as lookup:
            lookup.return_value.key = self.key.public_key()
            with patch('django_app.features.chatgpt_practice.mcp.auth.resolve_user') as resolve:
                result = self.verifier.verify_sync(token)
                return result, resolve

    def test_valid_token_maps_trusted_claim(self):
        result, resolve = self.verify(self.claims)
        self.assertEqual(result.user_id, self.claims['easy_english_user_id'])
        self.assertEqual(result.resource, self.config.public_url)
        resolve.assert_called_once_with(self.claims['easy_english_user_id'])

    def test_rejects_wrong_audience_issuer_expiry_and_subject_mapping(self):
        for field, value in [('aud', 'another-api'), ('iss', 'https://attacker.test'),
                             ('exp', int(time.time()) - 60), ('easy_english_user_id', 'invalid')]:
            with self.subTest(field=field):
                result, resolve = self.verify({**self.claims, field: value})
                self.assertIsNone(result)
                resolve.assert_not_called()

    def test_rejects_wrong_signature_and_missing_claim(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        wrong_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.assertIsNone(self.verify(self.claims, key=wrong_key)[0])
        claims = dict(self.claims)
        del claims['easy_english_user_id']
        self.assertIsNone(self.verify(claims)[0])

    def test_rejects_unknown_account(self):
        token = self.jwt.encode(self.claims, self.key, algorithm='RS256')
        with patch.object(self.verifier.jwks, 'get_signing_key_from_jwt') as lookup:
            lookup.return_value.key = self.key.public_key()
            with patch('django_app.features.chatgpt_practice.mcp.auth.resolve_user', side_effect=ValueError('unavailable')):
                self.assertIsNone(self.verifier.verify_sync(token))


@unittest.skipUnless(AVAILABLE, 'Install requirements-mcp.txt for OAuth and MCP transport tests.')
class MCPTransportTests(SimpleTestCase):
    def test_initialize_discover_call_and_auth_enforcement(self):
        asyncio.run(self.exercise_transport())

    async def exercise_transport(self):
        import httpx
        from django_app.features.chatgpt_practice.mcp.auth import OAuthTokenVerifier, PracticeAccessToken
        from django_app.features.chatgpt_practice.mcp.config import MCPConfig
        from django_app.features.chatgpt_practice.mcp.server import build_server
        config = MCPConfig('https://mcp.easy-english.uz/mcp', 'https://auth.example.test', 'https://auth.example.test/keys')
        server = build_server(config)
        app = server.streamable_http_app()
        token = PracticeAccessToken(token='test', client_id='client', scopes=['practice:read'],
                                    expires_at=int(time.time()) + 600, resource=config.public_url,
                                    user_id=str(uuid4()))
        headers = {'Accept': 'application/json, text/event-stream', 'Authorization': 'Bearer test'}
        with patch.object(OAuthTokenVerifier, 'verify_token', new=AsyncMock(return_value=token)):
            with patch('django_app.features.chatgpt_practice.mcp.server.run_action', return_value={'items': []}) as action:
                async with server.session_manager.run():
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                 base_url='https://mcp.easy-english.uz') as client:
                        rejected = await client.post('/mcp', json={'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})
                        self.assertEqual(rejected.status_code, 401)
                        init = await client.post('/mcp', headers=headers, json={
                            'jsonrpc': '2.0', 'id': 2, 'method': 'initialize',
                            'params': {'protocolVersion': '2025-11-25', 'capabilities': {},
                                       'clientInfo': {'name': 'test', 'version': '1.0'}},
                        })
                        self.assertEqual(init.status_code, 200, init.text)
                        headers['MCP-Protocol-Version'] = init.json()['result']['protocolVersion']
                        listed = await client.post('/mcp', headers=headers,
                                                   json={'jsonrpc': '2.0', 'id': 3, 'method': 'tools/list'})
                        tools = {tool['name']: tool for tool in listed.json()['result']['tools']}
                        self.assertEqual(set(tools), {'find_practice_content', 'start_practice',
                                                      'get_practice_session', 'submit_practice_report'})
                        self.assertTrue(tools['find_practice_content']['annotations']['readOnlyHint'])
                        self.assertFalse(tools['submit_practice_report']['annotations']['readOnlyHint'])
                        called = await client.post('/mcp', headers=headers, json={
                            'jsonrpc': '2.0', 'id': 4, 'method': 'tools/call',
                            'params': {'name': 'find_practice_content', 'arguments': {'query': 'past'}},
                        })
                        self.assertFalse(called.json()['result'].get('isError', False))
                        action.assert_called_once()
                        action.reset_mock()
                        denied = await client.post('/mcp', headers=headers, json={
                            'jsonrpc': '2.0', 'id': 5, 'method': 'tools/call',
                            'params': {'name': 'start_practice', 'arguments': {'grammar_ids': ['past']}},
                        })
                        self.assertTrue(denied.json()['result']['isError'])
                        action.assert_not_called()
