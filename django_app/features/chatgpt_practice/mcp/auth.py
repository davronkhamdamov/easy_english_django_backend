import asyncio
import logging
from uuid import UUID

import jwt
from django.db import close_old_connections
from mcp.server.auth.provider import AccessToken

from .actions import resolve_user

logger = logging.getLogger(__name__)


class PracticeAccessToken(AccessToken):
    user_id: str


class OAuthTokenVerifier:
    def __init__(self, config):
        self.config = config
        # Configured issuer's JWKS only; never follow token-supplied jku/x5u URLs.
        self.jwks = jwt.PyJWKClient(config.jwks_fetch_url or config.jwks_url, timeout=5)

    def verify_sync(self, token):
        close_old_connections()
        try:
            key = self.jwks.get_signing_key_from_jwt(token).key
            claims = jwt.decode(
                token, key, algorithms=['RS256'], issuer=self.config.issuer,
                audience=self.config.public_url,
                options={'require': ['exp', 'iat', 'sub', 'iss', 'aud']},
            )
            user_id = str(UUID(claims[self.config.user_claim]))
            resolve_user(user_id)
            scope = claims.get('scope', '')
            if not isinstance(scope, str):
                return None
            return PracticeAccessToken(
                token=token, client_id=claims.get('client_id', claims.get('azp', '')),
                scopes=scope.split(), expires_at=claims['exp'], resource=self.config.public_url,
                user_id=user_id,
            )
        except (jwt.PyJWTError, ValueError, KeyError, TypeError) as error:
            logger.warning('ChatGPT MCP: bearer token rejected (%s)', type(error).__name__)
            return None
        finally:
            close_old_connections()

    async def verify_token(self, token):
        return await asyncio.to_thread(self.verify_sync, token)
