import os
from dataclasses import dataclass
from urllib.parse import urlsplit


def https_url(value, name):
    parsed = urlsplit(value)
    if (parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment):
        raise ValueError(f'{name} must be an absolute HTTPS URL without credentials, query, or fragment.')
    return value


@dataclass(frozen=True)
class MCPConfig:
    public_url: str
    issuer: str
    jwks_url: str
    user_claim: str = 'easy_english_user_id'
    host: str = '127.0.0.1'
    port: int = 8002
    jwks_fetch_url: str | None = None

    @classmethod
    def from_env(cls):
        public = https_url(os.environ.get('EASY_ENGLISH_MCP_URL', 'https://mcp.easy-english.uz/mcp'), 'MCP URL')
        if urlsplit(public).path != '/mcp':
            raise ValueError('MCP URL must end with /mcp.')
        issuer = https_url(os.environ.get('EASY_ENGLISH_OAUTH_ISSUER', ''), 'OAuth issuer')
        jwks = https_url(os.environ.get('EASY_ENGLISH_OAUTH_JWKS_URL', ''), 'OAuth JWKS URL')
        fetch_url = os.environ.get('EASY_ENGLISH_OAUTH_JWKS_FETCH_URL') or None
        if fetch_url:
            parsed = urlsplit(fetch_url)
            if (parsed.scheme != 'http' or parsed.hostname not in ('127.0.0.1', '::1')
                    or parsed.username or parsed.password or parsed.query or parsed.fragment
                    or not parsed.path):
                raise ValueError('OAuth JWKS fetch override must be a loopback HTTP URL.')
        return cls(public, issuer, jwks,
                   os.environ.get('EASY_ENGLISH_USER_ID_CLAIM', 'easy_english_user_id'),
                   os.environ.get('EASY_ENGLISH_MCP_HOST', '127.0.0.1'),
                   int(os.environ.get('EASY_ENGLISH_MCP_PORT', '8002')),
                   fetch_url)
