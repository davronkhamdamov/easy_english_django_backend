"""Run with python -m django_app.features.chatgpt_practice.mcp.server."""
import asyncio
import os
from typing import Literal
from uuid import UUID

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
import django
django.setup()

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field
from urllib.parse import urlsplit

from .actions import run_action
from .auth import OAuthTokenVerifier, PracticeAccessToken
from .config import MCPConfig


class Usage(BaseModel):
    model_config = ConfigDict(extra='forbid')
    original_text: str = Field(min_length=1, max_length=5000)
    is_correct: bool
    corrected_text: str = Field(default='', max_length=5000)
    explanation: str = Field(default='', max_length=5000)


class ReportItem(BaseModel):
    model_config = ConfigDict(extra='forbid')
    kind: Literal['grammar', 'vocabulary']
    content_id: str | None = Field(default=None, max_length=100)
    label: str = Field(min_length=1, max_length=200)
    status: Literal['learning', 'learned']
    usages: list[Usage] = Field(min_length=1, max_length=100)


class PracticeReport(BaseModel):
    model_config = ConfigDict(extra='forbid')
    schema_version: Literal[1]
    session_id: UUID
    items: list[ReportItem] = Field(max_length=500)


def build_server(config):
    server = FastMCP(
        'Easy English',
        instructions='Practice backend lessons, record observed usage, and save one report when the learner finishes.',
        host=config.host, port=config.port, stateless_http=True, json_response=True,
        token_verifier=OAuthTokenVerifier(config),
        auth=AuthSettings(issuer_url=AnyHttpUrl(config.issuer),
                          resource_server_url=AnyHttpUrl(config.public_url),
                          required_scopes=['practice:read']),
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[urlsplit(config.public_url).netloc, '127.0.0.1:*', 'localhost:*'],
            allowed_origins=['https://chatgpt.com'],
        ),
    )

    async def invoke(name, arguments, write=False):
        token = get_access_token()
        if not isinstance(token, PracticeAccessToken):
            raise ValueError('Connect your Easy English account before using this tool.')
        scope = 'practice:write' if write else 'practice:read'
        if scope not in token.scopes:
            raise ValueError(f'Reconnect your Easy English account with {scope} permission.')
        return await asyncio.to_thread(run_action, token.user_id, name, arguments)

    def metadata(write=False):
        scopes = ['practice:read', 'practice:write'] if write else ['practice:read']
        return {'securitySchemes': [{'type': 'oauth2', 'scopes': scopes}]}

    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
    report_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read, meta=metadata())
    async def find_practice_content(query: str = '', kind: Literal['all', 'grammar', 'vocabulary'] = 'all') -> dict:
        """Find Easy English vocabulary and grammar IDs before starting practice. Returns up to 20 per kind."""
        return await invoke('find_practice_content', {'query': query, 'kind': kind})

    @server.tool(annotations=write, meta=metadata(True))
    async def start_practice(vocabulary_ids: list[UUID] | None = None, grammar_ids: list[str] | None = None) -> dict:
        """Create a practice session for selected backend IDs. Use the returned lesson and tutoring prompt."""
        return await invoke('start_practice', {
            'vocabulary_ids': [str(value) for value in (vocabulary_ids or [])], 'grammar_ids': grammar_ids or [],
        }, write=True)

    @server.tool(annotations=read, meta=metadata())
    async def get_practice_session(session_id: UUID) -> dict:
        """Resume or inspect a practice session belonging to the connected learner."""
        return await invoke('get_practice_session', {'session_id': str(session_id)})

    @server.tool(annotations=report_write, meta=metadata(True))
    async def submit_practice_report(session_id: UUID, report: PracticeReport) -> dict:
        """Save observed correct usage, mistakes, and learning/learned assessments when practice finishes.
        Saves one final report per session. Exact retries are safe; changed reports require a new session.
        """
        return await invoke('submit_practice_report', {
            'session_id': str(session_id), 'report': report.model_dump(mode='json'),
        }, write=True)

    return server


if __name__ == '__main__':
    build_server(MCPConfig.from_env()).run(transport='streamable-http')
