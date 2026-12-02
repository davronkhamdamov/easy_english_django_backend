# Easy English plugin v0.1

Source for a remote ChatGPT plugin backed by the existing Django database.
Intended endpoint: https://mcp.easy-english.uz/mcp.

**Status:** tool actions, OAuth resource-server adapter, skill, and manifest are
implemented. DNS/TLS, an OAuth authorization server, dependency installation,
live MCP discovery, and ChatGPT installation must be completed before use.
This directory is not yet an installable archive: mcp.json.template becomes the
package's mcp.json only after authenticated discovery is verified. No server or
plugin has been published by generating these files.

## Tools

- find_practice_content: searches vocabulary/grammar titles and returns backend IDs.
- start_practice: creates a session and returns backend lesson content and a tutor prompt.
- get_practice_session: reads only the connected learner's session.
- submit_practice_report: saves one final report including usage, mistakes, and status.

Reports reuse the REST validators, atomic persistence, and duplicate protection.
No new database migration is required beyond 0014_chatgpt_practice.
Saving is at the end of practice, not continuous turn-by-turn logging.

## Server setup

From the Django repository:

    venv/bin/python -m pip install -r requirements-mcp.txt
    venv/bin/python manage.py migrate
    # Set environment values from plugin/.env.example and existing DB configuration.
    venv/bin/python -m django_app.features.chatgpt_practice.mcp.server

Use a separate process supervised by your existing deployment platform. Route the
mcp.easy-english.uz hostname to this process with HTTPS termination. Preserve Host,
Authorization, Accept, and MCP headers; do not buffer MCP responses. Forward both
/mcp and /.well-known/* to this service so OAuth resource discovery works.
The existing Go proxy does not need to forward this separate hostname.
The default loopback bind assumes a reverse proxy on the same host; in containers
set EASY_ENGLISH_MCP_HOST=0.0.0.0 and expose it only to that reverse proxy.

Use the same database as the REST backend. Do not enable USE_SQLITE in production.
The service fails startup without configured OAuth URLs. No anonymous write mode
or shared user token is provided.

## OAuth account linking (required)

This code is the OAuth **resource server**, not a login/authorization server.
Configure an OAuth provider that supports authorization code + PKCE S256, discovery,
refresh tokens, and the client registration method accepted by the ChatGPT
connection (provided client registration, CIMD, or DCR as supported by the provider).

Configure access tokens with:
- RS256 signature and public keys at the configured JWKS URL;
- issuer exactly matching EASY_ENGLISH_OAUTH_ISSUER;
- audience https://mcp.easy-english.uz/mcp;
- exp, iat, sub claims;
- space-separated scope containing practice:read and practice:write;
- easy_english_user_id claim containing the existing Django User UUID.

The identity mapping must be assigned by trusted server-side account linking after
authenticating the existing Easy English account. Never let a user edit this claim
or map by an unverified email. Unknown/inactive accounts are rejected.
Existing Go gateway tokens and Google/Firebase login tokens are not accepted as
MCP access tokens. Do not configure their audience as a shortcut.

ChatGPT connection setup supplies its actual redirect URI/client registration
requirements; use those exact values in your provider. No fake callback URL or
client ID is embedded in the plugin. Configure the client options in the template
once the provider's supported registration mode is known.

## Verification and packaging

    venv/bin/python manage.py test django_app.features.chatgpt_practice
    venv/bin/python plugin/verify_and_package.py --output /tmp/easy-english-plugin.zip

The packaging command requires EASY_ENGLISH_MCP_TEST_TOKEN in its environment:
a short-lived OAuth access token for a test account with practice:read.
Do not put this token in chat, command-line arguments, or versioned files.
It performs MCP initialization, lists all tools, and makes a read-only content lookup.
It does not save results. On success it validates the manifest and skill, then writes
one private plugin ZIP with the verified mcp.json. Tokens never enter the ZIP.

This is a private development package, not a public directory submission.
Public distribution still needs publisher verification, privacy/support metadata,
review, and publication. Account and surface availability must be checked in ChatGPT.
