"""Graph-backend coverage for the ChatGPT OAuth authorization server."""
import hashlib
import os
import secrets
import unittest
import uuid
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import Client, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from django_app.features.chatgpt_practice import oauth
from django_app.features.chatgpt_practice import store
from django_app.features.chatgpt_practice.models import ChatGPTOAuthGrant
from django_app.features.identity.models import User
from django_app.shared.graph import (
    get_graph_client,
    graph_backend_enabled,
    graph_time,
    parse_graph_time,
    row_key,
)
from django_app.shared.graph_repository import GraphRepository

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
GATEWAY_SECRET = 'neo4j-chatgpt-identity-secret'
OAUTH_GATEWAY_SECRET = 'neo4j-chatgpt-approval-secret'
PREFIX_STATE = 'neo4j-chatgpt-'
SEQUENCE_TABLES = ['django_app_chatgptoauthgrant', 'django_app_studentprofile']


skipUnlessJwt = unittest.skipIf(jwt is None, 'Install requirements-mcp.txt to exercise RS256 signing.')


@unittest.skipUnless(os.getenv('TEST_NEO4J') == '1', 'set TEST_NEO4J=1 and NEO4J_* to run against Aura')
@skipUnlessJwt
@override_settings(
    CSRF_TRUSTED_ORIGINS=[ISSUER.rstrip('/')],
    GATEWAY_SECRET=GATEWAY_SECRET,
)
class GraphChatGPTOAuthTests(TestCase):
    def setUp(self):
        if not graph_backend_enabled():
            self.skipTest('NEO4J_URI is not configured')
        self.suffix = uuid.uuid4().hex[:12]
        self.user_id = uuid.uuid4()
        self.other_id = uuid.uuid4()
        self.inactive_id = uuid.uuid4()
        self.email = f'neo4j-chatgpt-oauth-{self.suffix}@example.invalid'
        self.other_email = f'neo4j-chatgpt-oauth-{self.suffix}-other@example.invalid'
        self.inactive_email = f'neo4j-chatgpt-oauth-{self.suffix}-inactive@example.invalid'
        self.username = f'neo4j_chatgpt_{self.suffix}'
        self.state = PREFIX_STATE + 'state-' + self.suffix
        self.challenge = oauth.urlsafe(hashlib.sha256(VERIFIER.encode()).digest())
        self.sequences = {}
        self.foreign_grants = []
        self.addCleanup(self._cleanup)
        self.sequences = self._snapshot_sequences()
        self.foreign_grants = self._snapshot_foreign_grants()

        self.user = GraphRepository(User).create(
            id=self.user_id, email=self.email, username=self.username,
            password='', first_name='', last_name='', is_active=True,
        )
        GraphRepository(User).create(
            id=self.other_id, email=self.other_email,
            username=f'neo4j_chatgpt_{self.suffix}_other',
            password='', first_name='', last_name='', is_active=True,
        )
        GraphRepository(User).create(
            id=self.inactive_id, email=self.inactive_email,
            username=f'neo4j_chatgpt_{self.suffix}_inactive',
            password='', first_name='', last_name='', is_active=False,
        )
        self.client = Client(enforce_csrf_checks=True)

        temp = self.enterContext(TemporaryDirectory())
        self.key_path = Path(temp) / 'oauth.pem'
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ))
        self.enterContext(patch.dict(os.environ, {
            'EASY_ENGLISH_OAUTH_ISSUER': ISSUER,
            'EASY_ENGLISH_OAUTH_JWKS_URL': ISSUER.rstrip('/') + PREFIX + 'jwks/',
            'EASY_ENGLISH_OAUTH_JWKS_FETCH_URL': 'http://127.0.0.1:8001' + PREFIX + 'jwks/',
            'EASY_ENGLISH_MCP_URL': RESOURCE,
            'EASY_ENGLISH_OAUTH_SIGNING_KEY_FILE': str(self.key_path),
            'EASY_ENGLISH_OAUTH_GATEWAY_SECRET': OAUTH_GATEWAY_SECRET,
        }))
        self.enterContext(patch.object(oauth, 'chatgpt_client_allowed', return_value=True))

    def _snapshot_sequences(self):
        rows = get_graph_client().query(
            'MATCH (s:Sequence) WHERE s.table IN $tables '
            'RETURN s.table AS table, s.value AS value',
            {'tables': SEQUENCE_TABLES},
        )
        return {row['table']: row['value'] for row in rows}

    def _snapshot_foreign_grants(self):
        # Only migration-snapshot rows carry _hash; tests must preserve them.
        rows = get_graph_client().query(
            'MATCH (g:Row:T_django_app_chatgptoauthgrant) '
            'WHERE (g.state IS NULL OR NOT (g.state STARTS WITH $prefix)) '
            'AND g._hash IS NOT NULL RETURN properties(g) AS props',
            {'prefix': PREFIX_STATE},
        )
        return [row['props'] for row in rows]

    def _foreign_expiries(self):
        rows = get_graph_client().query(
            'MATCH (g:Row:T_django_app_chatgptoauthgrant) '
            'WHERE g.state IS NULL OR NOT (g.state STARTS WITH $prefix) '
            'RETURN g.expires_at AS expires_at',
            {'prefix': PREFIX_STATE},
        )
        return [
            value for value in (
                parse_graph_time(row.get('expires_at')) for row in rows
            ) if value is not None
        ]

    def _restore_sequences(self, client):
        for table in SEQUENCE_TABLES:
            original = self.sequences.get(table)
            if original is not None:
                client.query(
                    'MERGE (s:Sequence {table: $table}) SET s.value = $value',
                    {'table': table, 'value': original},
                )
                continue
            rows = client.query(
                f'MATCH (n:Row:T_{table}) WHERE n.id IS NOT NULL '
                'RETURN max(toInteger(n.id)) AS max_id'
            )
            max_id = int(rows[0]['max_id'] or 0) if rows else 0
            if max_id:
                client.query(
                    'MERGE (s:Sequence {table: $table}) SET s.value = $value',
                    {'table': table, 'value': max_id},
                )
            else:
                client.query(
                    'MATCH (s:Sequence {table: $table}) DELETE s',
                    {'table': table},
                )

    def _cleanup(self):
        if not graph_backend_enabled():
            return
        client = get_graph_client()
        user_ids = [str(self.user_id), str(self.other_id), str(self.inactive_id)]
        statements = [
            (
                'MATCH (g:Row:T_django_app_chatgptoauthgrant) '
                'WHERE g.state STARTS WITH $prefix OR g.user_id IN $user_ids '
                'DETACH DELETE g',
                {'prefix': PREFIX_STATE, 'user_ids': user_ids},
            ),
            (
                'MATCH (p:Row:T_django_app_studentprofile) '
                'WHERE p.user_id IN $user_ids DETACH DELETE p',
                {'user_ids': user_ids},
            ),
            (
                'MATCH (u:Row:T_django_app_user) '
                'WHERE u._key IN $user_keys OR u.email STARTS WITH $email_prefix '
                'OR u.username STARTS WITH $username_prefix DETACH DELETE u',
                {
                    'user_keys': [
                        row_key('django_app_user', [str(self.user_id)]),
                        row_key('django_app_user', [str(self.other_id)]),
                        row_key('django_app_user', [str(self.inactive_id)]),
                    ],
                    'email_prefix': f'neo4j-chatgpt-oauth-{self.suffix}',
                    'username_prefix': f'neo4j_chatgpt_{self.suffix}',
                },
            ),
        ]
        errors = []
        for cypher, params in statements:
            try:
                client.query(cypher, params)
            except Exception as error:
                errors.append(error)
        for props in self.foreign_grants:
            try:
                key = props.get('_key')
                if not key:
                    continue
                client.query(
                    'MERGE (g:Row:T_django_app_chatgptoauthgrant {_key: $key}) '
                    'SET g = $props',
                    {'key': key, 'props': props},
                )
                user_id = props.get('user_id')
                if user_id:
                    client.query(
                        "MATCH (g:Row:T_django_app_chatgptoauthgrant {_key: $key}), "
                        "(u:Row:T_django_app_user {_key: $user_key}) "
                        "MERGE (g)-[r:FK {column: 'user_id'}]->(u) "
                        "SET r.name = 'django_app_chatgptoauthgrant_user_id_fk'",
                        {
                            'key': key,
                            'user_key': row_key('django_app_user', [str(user_id)]),
                        },
                    )
            except Exception as error:
                errors.append(error)
        try:
            self._restore_sequences(client)
        except Exception as error:
            errors.append(error)
        if errors:
            raise errors[0]

    def _authorize(self, **overrides):
        return self.client.get(PREFIX + 'authorize/', {
            'response_type': 'code', 'client_id': oauth.CLIENT_ID,
            'redirect_uri': oauth.REDIRECT_URI, 'resource': RESOURCE,
            'code_challenge_method': 'S256', 'code_challenge': self.challenge,
            'state': self.state, 'scope': 'practice:read practice:write offline_access',
            **overrides,
        })

    def _approve(self, code, secret=OAUTH_GATEWAY_SECRET):
        return self.client.post(
            PREFIX + 'approve/', {'code': code}, content_type='application/json',
            HTTP_X_USER_ID=str(self.user_id), HTTP_X_USER_EMAIL=self.email,
            HTTP_X_USER_ROLE='student',
            HTTP_X_EASY_ENGLISH_OAUTH_GATEWAY=secret,
            HTTP_X_GATEWAY_SECRET=GATEWAY_SECRET,
        )

    def _continue_link(self, page, decision='continue'):
        return self.client.post(PREFIX + 'authorize/', {
            'handle': page.context['handle'], 'approval': page.context['approval'],
            'decision': decision,
        }, HTTP_ORIGIN=ISSUER.rstrip('/'),
            HTTP_X_CSRFTOKEN=self.client.cookies['csrftoken'].value)

    def _grant_props(self, state=None):
        rows = get_graph_client().query(
            'MATCH (g:Row:T_django_app_chatgptoauthgrant) WHERE g.state = $state '
            'RETURN properties(g) AS props',
            {'state': state or self.state},
        )
        return [row['props'] for row in rows]

    def test_authorize_approve_token_refresh_and_status_use_graph(self):
        status_client = APIClient()
        status_url = PREFIX + 'status/'
        self.assertIn(status_client.get(status_url).status_code, (401, 403))
        status_client.force_authenticate(self.user)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})

        expired_state = self.state + '-authorize-expired'
        GraphRepository(ChatGPTOAuthGrant).create(
            browser_hash=oauth.digest(secrets.token_urlsafe(32)),
            client_id=oauth.CLIENT_ID, redirect_uri=oauth.REDIRECT_URI, resource=RESOURCE,
            challenge=self.challenge, scope='practice:read practice:write',
            state=expired_state, expires_at=timezone.now() - timedelta(seconds=1),
        )

        def scoped_purge(now):
            rows = get_graph_client().query(
                'MATCH (g:Row:T_django_app_chatgptoauthgrant) '
                'WHERE g.state STARTS WITH $prefix AND g.expires_at <= $now '
                'DETACH DELETE g RETURN count(g) AS deleted',
                {'prefix': PREFIX_STATE, 'now': graph_time(now)},
            )
            return int(rows[0]['deleted']) if rows else 0

        with patch.object(store, 'purge_expired_grants', side_effect=scoped_purge) as purge:
            page = self._authorize()
        purge.assert_called_once()
        self.assertEqual(page.status_code, 200)
        self.assertEqual(self._grant_props(expired_state), [])
        self.assertContains(page, f'easyenglish://link/chatgpt?code={page.context["approval"]}')
        grants = self._grant_props()
        self.assertEqual(len(grants), 1)
        self.assertNotIn('user_id', grants[0])
        self.assertIn('browser_hash', grants[0])
        self.assertNotIn('code_hash', grants[0])
        self.assertFalse(ChatGPTOAuthGrant.objects.exists())

        self.assertEqual(self._approve(page.context['approval'], secret='forged').status_code, 401)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})
        approved = self._approve(page.context['approval'])
        self.assertEqual(approved.status_code, 200, approved.data)
        self.assertEqual(approved.json(), {'result': 'approved'})
        self.assertEqual(self._approve(page.context['approval']).status_code, 400)

        grants = self._grant_props()
        self.assertEqual(grants[0]['user_id'], str(self.user_id))
        self.assertNotIn('approval_hash', grants[0])
        key = grants[0]['_key']
        edges = get_graph_client().query(
            "MATCH (g:Row {_key: $key})-[r:FK {column: 'user_id'}]->"
            '(u:Row:T_django_app_user {_key: $user_key}) RETURN count(r) AS count',
            {'key': key, 'user_key': row_key('django_app_user', [str(self.user_id)])},
        )
        self.assertEqual(edges[0]['count'], 1)
        self.assertEqual(status_client.get(status_url).json(), {'linked': False})
        self.assertFalse(ChatGPTOAuthGrant.objects.exists())

        redirect = self._continue_link(page)
        self.assertTrue(redirect['Location'].startswith(oauth.REDIRECT_URI + '?'))
        callback = parse_qs(urlsplit(redirect['Location']).query)
        self.assertEqual(callback['state'], [self.state])
        self.assertEqual(callback['iss'], [ISSUER])
        self.assertEqual(self._continue_link(page).status_code, 400)

        grants = self._grant_props()
        self.assertIn('code_hash', grants[0])
        self.assertNotIn('browser_hash', grants[0])

        exchange = {
            'grant_type': 'authorization_code', 'client_id': oauth.CLIENT_ID,
            'code': callback['code'][0], 'code_verifier': VERIFIER,
            'resource': RESOURCE, 'redirect_uri': oauth.REDIRECT_URI,
        }
        wrong_verifier = self.client.post(PREFIX + 'token/', {
            **exchange, 'code_verifier': 'b' * 43,
        })
        self.assertEqual(wrong_verifier.status_code, 400)
        self.assertEqual(wrong_verifier.json()['error'], 'invalid_grant')
        wrong_resource = self.client.post(PREFIX + 'token/', {
            **exchange, 'resource': 'https://example.test/mcp',
        })
        self.assertEqual(wrong_resource.status_code, 400)
        self.assertEqual(wrong_resource.json()['error'], 'invalid_target')
        response = self.client.post(PREFIX + 'token/', {
            name: value for name, value in exchange.items() if name != 'resource'
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIn('no-store', response.headers['Cache-Control'])
        tokens = response.json()
        self.assertEqual(tokens['token_type'], 'Bearer')
        self.assertEqual(tokens['expires_in'], oauth.ACCESS_SECONDS)
        self.assertIn('practice:write', tokens['scope'].split())
        self.assertEqual(status_client.get(status_url).json(), {'linked': True})

        other_client = APIClient()
        other = GraphRepository(User).get_by_pk(self.other_id)
        other_client.force_authenticate(other)
        self.assertEqual(other_client.get(status_url).json(), {'linked': False})

        jwks = self.client.get(PREFIX + 'jwks/').json()
        self.assertNotIn('d', jwks['keys'][0])
        claims = jwt.decode(
            tokens['access_token'], jwt.PyJWK.from_dict(jwks['keys'][0]).key,
            algorithms=['RS256'], audience=RESOURCE, issuer=ISSUER,
        )
        self.assertEqual(claims['easy_english_user_id'], str(self.user_id))
        self.assertIn('practice:write', claims['scope'].split())

        from django_app.features.chatgpt_practice.mcp.auth import OAuthTokenVerifier

        verifier = OAuthTokenVerifier(oauth.config())
        self.assertEqual(verifier.jwks.uri, 'http://127.0.0.1:8001' + PREFIX + 'jwks/')
        with patch.object(verifier.jwks, 'fetch_data', return_value=jwks):
            verified = verifier.verify_sync(tokens['access_token'])
            self.assertEqual(verified.user_id, str(self.user_id))
        self.assertEqual(self.client.post(PREFIX + 'token/', exchange).status_code, 400)

        grants = self._grant_props()
        self.assertIn('refresh_hash', grants[0])
        self.assertNotIn('code_hash', grants[0])
        self.assertEqual(grants[0]['user_id'], str(self.user_id))

        refresh = {
            'grant_type': 'refresh_token', 'client_id': oauth.CLIENT_ID,
            'resource': RESOURCE, 'refresh_token': tokens['refresh_token'],
        }
        wrong_scope = self.client.post(PREFIX + 'token/', {
            **refresh, 'scope': 'practice:read',
        })
        self.assertEqual(wrong_scope.status_code, 400)
        self.assertEqual(wrong_scope.json()['error'], 'invalid_scope')
        refreshed = self.client.post(PREFIX + 'token/', refresh)
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        self.assertNotEqual(refreshed.json()['refresh_token'], tokens['refresh_token'])
        self.assertEqual(self.client.post(PREFIX + 'token/', refresh).status_code, 400)
        grants = self._grant_props()
        self.assertEqual(
            grants[0]['refresh_hash'], oauth.digest(refreshed.json()['refresh_token']),
        )
        self.assertNotIn('code_hash', grants[0])
        self.assertFalse(ChatGPTOAuthGrant.objects.exists())

    def test_expired_and_inactive_grants_are_rejected_and_purged(self):
        now = timezone.now()
        foreign_expiries = self._foreign_expiries()
        # Keep the purge cutoff before any existing grant so the real purge
        # behavior is exercised without touching imported rows.
        cutoff = min([now, *foreign_expiries]) - timedelta(seconds=1)
        expired_code = secrets.token_urlsafe(32)
        inactive_code = secrets.token_urlsafe(32)
        live_refresh = secrets.token_urlsafe(32)
        GraphRepository(ChatGPTOAuthGrant).create(
            code_hash=oauth.digest(expired_code), client_id=oauth.CLIENT_ID,
            redirect_uri=oauth.REDIRECT_URI, resource=RESOURCE, challenge=self.challenge,
            scope='practice:read practice:write', state=self.state + '-expired',
            expires_at=now - timedelta(seconds=1),
        )
        GraphRepository(ChatGPTOAuthGrant).create(
            code_hash=oauth.digest(inactive_code), user_id=self.inactive_id,
            client_id=oauth.CLIENT_ID, redirect_uri=oauth.REDIRECT_URI, resource=RESOURCE,
            challenge=self.challenge, scope='practice:read practice:write',
            state=self.state + '-inactive', expires_at=now + timedelta(minutes=5),
        )
        GraphRepository(ChatGPTOAuthGrant).create(
            refresh_hash=oauth.digest(secrets.token_urlsafe(32)), client_id=oauth.CLIENT_ID,
            redirect_uri=oauth.REDIRECT_URI, resource=RESOURCE, challenge=self.challenge,
            scope='practice:read practice:write', state=self.state + '-purge-expired',
            expires_at=cutoff - timedelta(seconds=1),
        )
        GraphRepository(ChatGPTOAuthGrant).create(
            refresh_hash=oauth.digest(live_refresh), client_id=oauth.CLIENT_ID,
            redirect_uri=oauth.REDIRECT_URI, resource=RESOURCE, challenge=self.challenge,
            scope='practice:read practice:write', state=self.state + '-live',
            expires_at=cutoff + timedelta(minutes=5),
        )

        def exchange(code):
            return self.client.post(PREFIX + 'token/', {
                'grant_type': 'authorization_code', 'client_id': oauth.CLIENT_ID,
                'code': code, 'code_verifier': VERIFIER,
                'resource': RESOURCE, 'redirect_uri': oauth.REDIRECT_URI,
            })

        expired = exchange(expired_code)
        self.assertEqual(expired.status_code, 400)
        self.assertEqual(expired.json()['error'], 'invalid_grant')
        inactive = exchange(inactive_code)
        self.assertEqual(inactive.status_code, 400)
        self.assertEqual(inactive.json()['error'], 'invalid_grant')

        store.purge_expired_grants(cutoff)
        self.assertEqual(self._grant_props(self.state + '-purge-expired'), [])
        self.assertEqual(len(self._grant_props(self.state + '-inactive')), 1)
        self.assertEqual(len(self._grant_props(self.state + '-live')), 1)
        self.assertFalse(ChatGPTOAuthGrant.objects.exists())
