# Easy English plugin v0.1

Source for a remote ChatGPT plugin backed by the existing Django database.
Intended endpoint: https://mcp.easy-english.uz/mcp.

**Status:** tool actions, backend OAuth account linking, skill, and manifest are
implemented. DNS/TLS, dependency installation, live MCP discovery, and ChatGPT
installation must be completed before use.
This directory is not yet an installable archive: mcp.json.template becomes the
package's mcp.json only after authenticated discovery is verified. No server or
plugin has been published by generating these files.

## Tools

From a backend-backed Grammar Masterclass lesson, **Practice Exercises** creates an
authenticated session for that one lesson and opens ChatGPT with a short prompt.
Connect the Easy English plugin to the same learner account, select it with
`@Easy English` in ChatGPT on the web, and send the prompt. If the prompt is missing,
use **Copy ChatGPT prompt** below the lesson button and paste it into the conversation.
Say **finish** to save the report, and approve the write if ChatGPT asks.

- find_practice_content: searches vocabulary/grammar titles and returns backend IDs.
- start_practice: creates a session and returns backend lesson content and a tutor prompt.
- get_practice_session: reads only the connected learner's session.
- submit_practice_report: saves one final report including usage, mistakes, and status.

Reports reuse the REST validators, atomic persistence, and duplicate protection.
Apply Django migrations for both practice sessions and OAuth grants.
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
The MCP resource server requires the issuer and JWKS URLs in plugin/.env.example.

## OAuth account linking

The Easy English API serves OAuth discovery at
`/.well-known/oauth-authorization-server` and the authorization, token, and JWKS
endpoints under `/api/v1/chatgpt-practice/oauth/`. Route both paths through the
existing HTTPS API gateway. Route the separate MCP hostname to port 8002.

The root `run_local.sh` sets the issuer and JWKS URLs, generates an RSA signing
key, and shares a per-run gateway secret with Go and Django. If you deploy the
processes separately, set a persistent RSA private key file on Django, share
the same OAuth gateway secret between Go and Django, and set the issuer,
JWKS URL, and MCP URL on Django and MCP.

When adding the server in ChatGPT, use OAuth with the advertised ChatGPT
Client ID Metadata Document (CIMD). Start the connection, copy the one-time
code, and choose **Link ChatGPT** under **Practice Exercises** in the
signed-in mobile app. Approve the code and choose **Continue** in the
authorization page to complete linking.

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
