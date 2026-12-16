"""
HTTP API server for GPT Actions / custom GPT integration.

Exposes GitHub operations as JSON REST endpoints that can be described via an
OpenAPI schema and wired up to a custom GPT or other HTTP-based integration.

Write routes pass through `barrot_agent.inbound.gate` first. Text from ChatGPT
is a FRONTIER_MODEL source: it may propose work, it may not approve it, and a
denied request never reaches the GitHub service.

Every data route is behind the trust boundary in `barrot_agent.gpt_api_auth`:
API-key authentication (fail closed when unset), a body size cap, JSON
validation and a per-client rate limit. `/health` and `/openapi.json` stay
public so a tunnel and the GPT builder can reach them. TLS is optional here and
required anywhere else: set GPT_API_TLS_CERT / GPT_API_TLS_KEY, or terminate TLS
in a tunnel or reverse proxy in front of the port.

Run with:
    export GPT_ACTIONS_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
    python -m scripts.run_gpt_api
    # or
    python scripts/run_gpt_api.py
"""

from __future__ import annotations

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from barrot_agent.config import AppConfig
from barrot_agent.github_service import make_service
from barrot_agent.gpt_api_auth import (
    MAX_BODY_BYTES,
    SlidingWindowLimiter,
    check_auth,
    parse_body,
    tls_context,
)
from barrot_agent.inbound.gate import Command, Severity, Source, Verdict, gate, render

INBOUND_ORIGIN = "chatgpt/gpt-actions"
INSECURE_OVERRIDE = "BARROT_ALLOW_INSECURE_GPT_API"
LOGGER = logging.getLogger("barrot.gpt_api")


def _inbound_check(*parts: str) -> Verdict:
    """Gate text arriving through GPT Actions.

    ChatGPT is a FRONTIER_MODEL source: it can propose work, it cannot approve
    it. The gate never executes anything, so the worst case here is a refusal.
    """
    text = "\n".join(part.strip() for part in parts if part and part.strip())
    return gate(Command(text=text, source=Source.FRONTIER_MODEL, received_from=INBOUND_ORIGIN))


def _inbound_refusal(verdict: Verdict) -> tuple[int, dict[str, Any]] | None:
    """Return the HTTP response that blocks a request, or None when allowed."""
    if verdict.allowed:
        return None
    error = (
        "write rejected by inbound authority gate"
        if verdict.severity is Severity.DENY
        else "write rejected by inbound authority gate: operator approval required"
    )
    return 403, {
        "error": error,
        "source": verdict.source.value,
        "severity": verdict.severity.value,
        "allowed": verdict.allowed,
        "executed": verdict.executed,
        "approval_needed": verdict.approval_needed,
        "codes": sorted({hit.code for hit in verdict.hits}),
        "reasons": verdict.reasons,
        "plan": verdict.plan,
        "detail": render(verdict),
    }


def handle_post(
    path: str,
    params: dict[str, str],
    body: dict[str, Any],
    svc: Any,
    default_owner: str = "",
    default_repo: str = "",
) -> tuple[int, dict[str, Any]]:
    """Route a POST without sockets, so the gate ordering is testable.

    Every write route passes the inbound gate *before* the GitHub call. A
    refusal returns 403 and the service is never touched.
    """

    # POST /issues  - create issue
    if path == "/issues":
        owner = body.get("owner") or params.get("owner", default_owner)
        repo = body.get("repo") or params.get("repo", default_repo)
        title = body.get("title", "")
        issue_body = body.get("body", "")
        labels = body.get("labels")
        if not owner or not repo or not title:
            return 400, {"error": "owner, repo and title are required"}
        refusal = _inbound_refusal(_inbound_check(str(title), str(issue_body)))
        if refusal is not None:
            return refusal
        try:
            return 201, svc.create_issue(owner, repo, title, issue_body, labels)
        except Exception as exc:  # noqa: BLE001
            return 502, {"error": str(exc)}

    # POST /issues/{number}/comments  - add comment
    if path.startswith("/issues/") and path.endswith("/comments"):
        parts = path.split("/")
        if len(parts) == 4 and parts[2].isdigit():
            owner = body.get("owner") or params.get("owner", default_owner)
            repo = body.get("repo") or params.get("repo", default_repo)
            comment_body = body.get("body", "")
            if not owner or not repo or not comment_body:
                return 400, {"error": "owner, repo and body are required"}
            refusal = _inbound_refusal(_inbound_check(str(comment_body)))
            if refusal is not None:
                return refusal
            try:
                return 201, svc.add_comment(owner, repo, int(parts[2]), comment_body)
            except Exception as exc:  # noqa: BLE001
                return 502, {"error": str(exc)}

    return 404, {"error": "not found"}


def _build_app(config: AppConfig, service: Any | None = None) -> type[BaseHTTPRequestHandler]:
    """Return a request handler class bound to the given configuration."""

    default_owner = config.github_default_owner or ""
    default_repo = config.github_default_repo or ""
    expected_key = config.gpt_actions_api_key or ""
    limiter = SlidingWindowLimiter(config.gpt_api_rate_limit)
    schema = _openapi_schema(auth_required=bool(expected_key))
    # Build once; tests may inject a fake service to prove rejected writes never reach GitHub.
    svc = service if service is not None else make_service(config.github_token or "")

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:  # noqa: D102
            pass  # access log is emitted by _audit instead

        def _send_json(
            self, status: int, payload: Any, headers: dict[str, str] | None = None
        ) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _audit(self, method: str, path: str, status: int, **extra: Any) -> None:
            """Log routing facts only: no bodies, no headers, no keys."""
            detail = " ".join(f"{k}={v}" for k, v in extra.items() if v)
            LOGGER.info(
                "%s %s -> %s client=%s%s",
                method,
                path,
                status,
                self.client_address[0],
                f" {detail}" if detail else "",
            )

        def _authorise(self) -> bool:
            result = check_auth(self.headers, expected_key)
            if result.ok:
                return True
            headers = (
                {"WWW-Authenticate": 'Bearer realm="barrot-gpt-api"'}
                if result.status == 401
                else None
            )
            self._audit("AUTH", self._path_prefix(), result.status, reason=result.reason)
            self._send_json(result.status, {"error": result.reason}, headers)
            return False

        def _rate_limited(self) -> bool:
            allowed, retry_after = limiter.allow(self.client_address[0])
            if allowed:
                return False
            headers = {"Retry-After": str(max(1, int(retry_after + 0.999)))}
            self._audit("RATE", self._path_prefix(), 429, retry_after=retry_after)
            self._send_json(
                429,
                {"error": "rate limit exceeded", "retry_after": retry_after},
                headers,
            )
            return True

        def _read_raw_body(self) -> tuple[bytes, tuple[int, dict[str, Any]] | None]:
            header = self.headers.get("Content-Length")
            if header is None:
                return b"", (411, {"error": "Content-Length is required"})
            try:
                length = int(header)
            except ValueError:
                return b"", (400, {"error": "invalid Content-Length"})
            if length < 0:
                return b"", (400, {"error": "invalid Content-Length"})
            if length > MAX_BODY_BYTES:
                self.close_connection = True
                return b"", (
                    413,
                    {"error": f"body exceeds {MAX_BODY_BYTES} bytes"},
                )
            return self.rfile.read(length), None

        def _params(self) -> dict[str, str]:
            parsed = urlparse(self.path)
            qs = parse_qs(parsed.query)
            return {k: v[0] for k, v in qs.items()}

        def _path_prefix(self) -> str:
            return urlparse(self.path).path

        # ------------------------------------------------------------------
        # Routes
        # ------------------------------------------------------------------

        def do_GET(self) -> None:  # noqa: N802
            path = self._path_prefix()
            params = self._params()

            # Public: needed by the tunnel health check and the GPT builder.
            if path == "/health":
                self._send_json(200, {"status": "ok"})
                return

            if path == "/openapi.json":
                self._send_json(200, schema)
                return

            if not self._authorise():
                return
            if self._rate_limited():
                return

            # GET /issues?owner=&repo=&state=&page=&per_page=
            if path == "/issues":
                owner = params.get("owner", default_owner)
                repo = params.get("repo", default_repo)
                if not owner or not repo:
                    self._send_json(400, {"error": "owner and repo are required"})
                    return
                try:
                    result = svc.list_issues(
                        owner=owner,
                        repo=repo,
                        state=params.get("state", "open"),
                        per_page=int(params.get("per_page", 30)),
                        page=int(params.get("page", 1)),
                    )
                    self._audit("GET", path, 200)
                    self._send_json(200, result)
                except Exception as exc:  # noqa: BLE001
                    self._audit("GET", path, 502)
                    self._send_json(502, {"error": str(exc)})
                return

            # GET /issues/{number}?owner=&repo=
            if path.startswith("/issues/"):
                parts = path.split("/")
                if len(parts) == 3 and parts[2].isdigit():
                    owner = params.get("owner", default_owner)
                    repo = params.get("repo", default_repo)
                    if not owner or not repo:
                        self._send_json(400, {"error": "owner and repo are required"})
                        return
                    try:
                        result = svc.get_issue(owner, repo, int(parts[2]))
                        self._audit("GET", path, 200)
                        self._send_json(200, result)
                    except Exception as exc:  # noqa: BLE001
                        self._audit("GET", path, 502)
                        self._send_json(502, {"error": str(exc)})
                    return

            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            path = self._path_prefix()
            if not self._authorise():
                return
            if self._rate_limited():
                return
            raw, error = self._read_raw_body()
            if error is not None:
                status, payload = error
                self._audit("POST", path, status)
                self._send_json(status, payload)
                return
            parsed = parse_body(raw, self.headers.get("Content-Type", ""))
            if parsed.status != 200 or parsed.body is None:
                self._audit("POST", path, parsed.status, reason=parsed.reason)
                self._send_json(parsed.status, {"error": parsed.reason})
                return
            status, payload = handle_post(
                path,
                self._params(),
                parsed.body,
                svc,
                default_owner,
                default_repo,
            )
            self._audit(
                "POST",
                path,
                status,
                source=payload.get("source"),
                severity=payload.get("severity"),
                codes=",".join(payload.get("codes", [])),
            )
            self._send_json(status, payload)

    return _Handler


# Minimal OpenAPI 3.1 schema for GPT Actions registration
_OPENAPI_SCHEMA: dict[str, Any] = {
    "openapi": "3.1.0",
    "info": {
        "title": "B-Agent GitHub API",
        "description": "GitHub issue operations exposed for custom GPT / GPT Actions integration.",
        "version": "1.0.0",
    },
    "paths": {
        "/issues": {
            "get": {
                "operationId": "listIssues",
                "summary": "List repository issues",
                "parameters": [
                    {"name": "owner", "in": "query", "schema": {"type": "string"}},
                    {"name": "repo", "in": "query", "schema": {"type": "string"}},
                    {
                        "name": "state",
                        "in": "query",
                        "schema": {"type": "string", "default": "open"},
                    },
                    {
                        "name": "per_page",
                        "in": "query",
                        "schema": {"type": "integer", "default": 30},
                    },
                    {"name": "page", "in": "query", "schema": {"type": "integer", "default": 1}},
                ],
                "responses": {"200": {"description": "List of issues"}},
            },
            "post": {
                "operationId": "createIssue",
                "summary": "Create a new issue",
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["owner", "repo", "title"],
                                "properties": {
                                    "owner": {"type": "string"},
                                    "repo": {"type": "string"},
                                    "title": {"type": "string"},
                                    "body": {"type": "string"},
                                    "labels": {"type": "array", "items": {"type": "string"}},
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "201": {"description": "Created issue"},
                    "403": {"description": "Inbound gate denied or requires operator approval"},
                },
            },
        },
        "/issues/{number}": {
            "get": {
                "operationId": "getIssue",
                "summary": "Get a single issue by number",
                "parameters": [
                    {
                        "name": "number",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    },
                    {"name": "owner", "in": "query", "schema": {"type": "string"}},
                    {"name": "repo", "in": "query", "schema": {"type": "string"}},
                ],
                "responses": {"200": {"description": "Issue details"}},
            }
        },
        "/issues/{number}/comments": {
            "post": {
                "operationId": "addComment",
                "summary": "Add a comment to an issue",
                "parameters": [
                    {
                        "name": "number",
                        "in": "path",
                        "required": True,
                        "schema": {"type": "integer"},
                    }
                ],
                "requestBody": {
                    "required": True,
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": ["owner", "repo", "body"],
                                "properties": {
                                    "owner": {"type": "string"},
                                    "repo": {"type": "string"},
                                    "body": {"type": "string"},
                                },
                            }
                        }
                    },
                },
                "responses": {
                    "201": {"description": "Created comment"},
                    "403": {"description": "Inbound gate denied or requires operator approval"},
                },
            }
        },
    },
}


def _openapi_schema(auth_required: bool) -> dict[str, Any]:
    """Return the schema as GPT Actions sees it.

    When an API key is configured the schema advertises bearer auth, so the GPT
    builder asks for the key instead of silently calling an unauthenticated
    route. A deep copy keeps the module-level base immutable.
    """
    schema = json.loads(json.dumps(_OPENAPI_SCHEMA))
    for operation in (
        schema["paths"]["/issues"]["post"],
        schema["paths"]["/issues/{number}/comments"]["post"],
    ):
        operation["responses"].update(
            {
                "401": {"description": "Missing or invalid API key"},
                "413": {"description": "Request body too large"},
                "415": {"description": "Content-Type must be application/json"},
                "429": {"description": "Rate limit exceeded"},
                "503": {"description": "Server has no API key configured; data routes disabled"},
            }
        )
    if auth_required:
        schema["components"] = {
            "securitySchemes": {
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "description": "API key from GPT_ACTIONS_API_KEY",
                }
            }
        }
        schema["security"] = [{"bearerAuth": []}]
    return schema


def run_server(config: AppConfig | None = None) -> None:
    """Start the GPT Actions HTTP server.

    Fails closed: with no API key the process refuses to start unless the
    explicit override is set. An unauthenticated write path is worse than a
    server that does not run.
    """
    cfg = config or AppConfig()
    override = os.getenv(INSECURE_OVERRIDE, "").lower() in {"1", "true", "yes"}
    if not cfg.gpt_actions_api_key and not override:
        raise SystemExit(
            "refusing to start: GPT_ACTIONS_API_KEY is not set. "
            "Set it, or set BARROT_ALLOW_INSECURE_GPT_API=1 for local-only testing."
        )
    host = cfg.gpt_api_host
    port = cfg.gpt_api_port
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=getattr(logging, str(cfg.log_level).upper(), logging.INFO),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
    handler = _build_app(cfg)
    server = HTTPServer((host, port), handler)
    context = tls_context(cfg.gpt_api_tls_cert, cfg.gpt_api_tls_key)
    scheme = "http"
    if context is not None:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        scheme = "https"
    else:
        print(
            "WARNING: serving plain HTTP. Put a TLS-terminating tunnel or reverse "
            "proxy in front of this port before registering it with GPT Actions."
        )
    print(f"B-Agent GPT Actions API listening on {scheme}://{host}:{port}")
    print(f"OpenAPI schema: {scheme}://{host}:{port}/openapi.json")
    server.serve_forever()


if __name__ == "__main__":
    run_server()
