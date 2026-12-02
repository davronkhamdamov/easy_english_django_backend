"""Verify the remote connection before producing a private plugin archive."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import zipfile

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

ROOT = Path(__file__).resolve().parent
EXPECTED = {'find_practice_content', 'start_practice', 'get_practice_session', 'submit_practice_report'}


async def verify(url, token):
    async with httpx.AsyncClient(headers={'Authorization': 'Bearer ' + token}, timeout=30) as client:
        async with streamable_http_client(url, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                listed = await session.list_tools()
                if {tool.name for tool in listed.tools} != EXPECTED:
                    raise ValueError('Remote tool inventory does not match this plugin.')
                result = await session.call_tool('find_practice_content', {'query': '', 'kind': 'grammar'})
                if result.isError:
                    raise ValueError('Read-only tool verification failed.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    token = os.environ.get('EASY_ENGLISH_MCP_TEST_TOKEN')
    if not token:
        parser.error('Set EASY_ENGLISH_MCP_TEST_TOKEN securely in the environment.')
    config = json.loads((ROOT / 'mcp.json.template').read_text())
    manifest = json.loads((ROOT / 'easy-english/plugin.json').read_text())
    assert manifest['name'] == 'easy-english'
    assert len(manifest['extensions']['com.openai']['interface']['shortDescription']) <= 30
    import yaml
    skill = ROOT / 'easy-english/skills/english-practice/SKILL.md'
    frontmatter = yaml.safe_load(skill.read_text().split('---', 2)[1])
    assert frontmatter['name'] == 'english-practice' and frontmatter['description']
    asyncio.run(verify(config['mcpServers']['easy-english']['url'], token))
    files = ['plugin.json', 'assets/icon.svg', 'skills/english-practice/SKILL.md']
    # An explicit allowlist excludes credentials, environment files, caches, and dependencies.
    with zipfile.ZipFile(args.output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            path = ROOT / 'easy-english' / relative
            if path.is_symlink():
                raise ValueError('Symlinks are not allowed in the package.')
            archive.write(path, relative)
        archive.writestr('mcp.json', json.dumps(config, indent=2) + '\n')
    with zipfile.ZipFile(args.output) as archive:
        assert set(archive.namelist()) == set(files + ['mcp.json'])
        assert archive.testzip() is None
    print(f'Verified and packaged: {args.output}')


if __name__ == '__main__':
    main()
