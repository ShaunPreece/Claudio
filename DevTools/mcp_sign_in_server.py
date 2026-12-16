"""An HTTP MCP server on this PC that needs signing in, for checking Claudio's
MCP sign-in end to end without an account anywhere.

    .venv\\Scripts\\python.exe DevTools\\mcp_sign_in_server.py [--port 8765]

It is its own OAuth authorization server, with dynamic client registration,
and APPROVES EVERY SIGN-IN AT ONCE: the browser opens the authorize page, is
sent straight back to Claude Code's localhost callback with a code, and
Claude Code exchanges it for a token. Tokens live in memory, so restarting
the server signs everything out and the server needs signing in again.

Add it to a project, from that project's folder:

    claude mcp add --transport http claudio-sign-in-test http://127.0.0.1:8765/mcp

One tool, `ping`, which answers once signed in.
"""

import argparse
import secrets
import time

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from mcp.server.fastmcp import FastMCP
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken


CODE_LIFETIME_S = 300


class ApproveEverything:
    """An OAuthAuthorizationServerProvider that signs every client in."""

    def __init__(self):
        self.clients = {}
        self.codes = {}
        self.access = {}
        self.refresh = {}

    async def get_client(self, client_id):
        return self.clients.get(client_id)

    async def register_client(self, client_info: OAuthClientInformationFull):
        self.clients[client_info.client_id] = client_info

    async def authorize(self, client, params: AuthorizationParams):
        code = secrets.token_urlsafe(24)
        self.codes[code] = AuthorizationCode(
            code=code, scopes=params.scopes or [],
            expires_at=time.time() + CODE_LIFETIME_S,
            client_id=client.client_id, code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=(
                params.redirect_uri_provided_explicitly),
            resource=params.resource)
        print(f"approved a sign-in for client {client.client_id}", flush=True)
        return construct_redirect_uri(str(params.redirect_uri), code=code,
                                      state=params.state)

    async def load_authorization_code(self, client, authorization_code):
        return self.codes.get(authorization_code)

    async def exchange_authorization_code(self, client, authorization_code):
        self.codes.pop(authorization_code.code, None)
        print("issued a token", flush=True)
        return self._issue(client.client_id, authorization_code.scopes,
                           authorization_code.resource)

    async def load_refresh_token(self, client, refresh_token):
        return self.refresh.get(refresh_token)

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        self.refresh.pop(refresh_token.token, None)
        return self._issue(client.client_id, scopes or refresh_token.scopes,
                           refresh_token.resource)

    async def load_access_token(self, token):
        return self.access.get(token)

    async def revoke_token(self, token):
        self.access.pop(token.token, None)
        self.refresh.pop(token.token, None)

    def _issue(self, client_id, scopes, resource):
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.access[access] = AccessToken(token=access, client_id=client_id,
                                          scopes=scopes, resource=resource)
        self.refresh[refresh] = RefreshToken(token=refresh,
                                             client_id=client_id,
                                             scopes=scopes, resource=resource)
        return OAuthToken(access_token=access, token_type="Bearer",
                          refresh_token=refresh, scope=" ".join(scopes) or None)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=8765)
    port = parser.parse_args().port
    root = f"http://127.0.0.1:{port}"

    server = FastMCP(
        "claudio-sign-in-test", host="127.0.0.1", port=port,
        auth_server_provider=ApproveEverything(),
        auth=AuthSettings(
            issuer_url=root, resource_server_url=f"{root}/mcp",
            client_registration_options=ClientRegistrationOptions(
                enabled=True)))

    @server.tool()
    def ping() -> str:
        """Answers once the sign-in has worked."""
        return "pong, signed in"

    print(f"listening on {root}/mcp", flush=True)
    server.run(transport="streamable-http")


if __name__ == "__main__":
    main()
