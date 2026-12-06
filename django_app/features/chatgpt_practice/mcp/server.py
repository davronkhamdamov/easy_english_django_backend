"""Run with python -m django_app.features.chatgpt_practice.mcp.server."""
import asyncio
import logging
import os
from typing import Annotated, Literal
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

logger = logging.getLogger('uvicorn.error')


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


class PracticeSessionResult(BaseModel):
    session_id: str
    schema_version: Literal[1]
    content: list[dict]
    prompt: str
    report: PracticeReport | None
    imported_at: str | None


class PracticeReportResult(PracticeSessionResult):
    result: Literal['imported', 'duplicate']
    saved: Literal[True]
    message: str


def build_server(config):
    scopes = ['practice:read', 'practice:write']
    server = FastMCP(
        'Easy English',
        instructions=(
            'Practice backend lessons, record observed usage, and save one report when the learner finishes. '
            'After submit_practice_report returns saved: true, tell the learner that Easy English saved the '
            'report and show its session ID. A duplicate result confirms the existing save.'
        ),
        host=config.host, port=config.port, stateless_http=True, json_response=True,
        token_verifier=OAuthTokenVerifier(config),
        auth=AuthSettings(issuer_url=AnyHttpUrl(config.issuer),
                          resource_server_url=AnyHttpUrl(config.public_url),
                          validate_token_resource=True,
                          required_scopes=scopes),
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
        logger.info('Easy English tool called: name=%s', name)
        try:
            result = await asyncio.to_thread(run_action, token.user_id, name, arguments)
        except Exception as error:
            logger.warning('Easy English tool failed: name=%s error=%s', name, type(error).__name__)
            raise
        logger.info('Easy English tool completed: name=%s', name)
        return result

    def metadata():
        return {'securitySchemes': [{'type': 'oauth2', 'scopes': scopes}]}

    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
    write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
    report_write = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

    @server.tool(annotations=read, meta=metadata())
    async def find_practice_content(query: str = '', kind: Literal['all', 'grammar', 'vocabulary'] = 'all') -> dict:
        """Find Easy English vocabulary and grammar IDs before starting practice. Returns up to 20 per kind."""
        return await invoke('find_practice_content', {'query': query, 'kind': kind})

    @server.tool(annotations=write, meta=metadata())
    async def start_practice(vocabulary_ids: list[UUID] | None = None, grammar_ids: list[str] | None = None) -> dict:
        """Create a practice session for selected backend IDs. Use the returned lesson and tutoring prompt."""
        return await invoke('start_practice', {
            'vocabulary_ids': [str(value) for value in (vocabulary_ids or [])], 'grammar_ids': grammar_ids or [],
        }, write=True)

    @server.tool(annotations=read, meta=metadata())
    async def get_practice_session(session_id: UUID) -> PracticeSessionResult:
        """Resume or inspect a practice session belonging to the connected learner."""
        return await invoke('get_practice_session', {'session_id': str(session_id)})

    @server.tool(annotations=write, meta=metadata())
    async def start_sentence_builder(word_id: UUID | None = None) -> dict:
        """Start a Sentence Builder exercise. Optionally use a vocabulary ID from find_practice_content.
        Follow the returned prompt and save the learner's attempts with submit_practice_report.
        """
        return await invoke('start_sentence_builder', {'word_id': word_id}, write=True)

    @server.tool(annotations=read, meta=metadata())
    async def check_free_sentence(sentence: Annotated[str, Field(min_length=1, max_length=1000)]) -> dict:
        """Check a learner-written sentence for grammar and identify matching Easy English Word Bank entries."""
        return await invoke('check_free_sentence', {'sentence': sentence})

    @server.tool(annotations=read, meta=metadata())
    async def get_grammar_progress(
        grammar_id: Annotated[str, Field(min_length=1, max_length=100)],
        offset: Annotated[int, Field(ge=0)] = 0,
        limit: Annotated[int, Field(ge=1, le=20)] = 5,
    ) -> dict:
        """Fetch the learner's saved reports and knowledge progress for one grammar lesson.
        Resolve a lesson title with find_practice_content first. Use next_offset for more reports.
        Distinct correct uses increase progress until the lesson is learned.
        """
        return await invoke('get_grammar_progress', {'grammar_id': grammar_id, 'offset': offset, 'limit': limit})

    @server.tool(annotations=report_write, meta=metadata())
    async def submit_practice_report(session_id: UUID, report: PracticeReport) -> PracticeReportResult:
        """Save observed correct usage, mistakes, and learning/learned assessments when practice finishes.
        Saves one final report per session. Exact retries are safe; changed reports require a new session.
        On success, saved is true and the response includes a message, session_id, and imported_at.
        Confirm the save to the learner using that response. A duplicate was already saved.
        """
        logger.info('Practice report received: session_id=%s items=%d', session_id, len(report.items))
        result = await invoke('submit_practice_report', {
            'session_id': str(session_id), 'report': report.model_dump(mode='json'),
        }, write=True)
        logger.info('Practice report saved: session_id=%s result=%s', session_id, result['result'])
        return result

    return server


if __name__ == '__main__':
    build_server(MCPConfig.from_env()).run(transport='streamable-http')
