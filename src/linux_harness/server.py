"""Linux Harness MCP server (Streamable HTTP transport).

Exposes shell, python, and file-management tools over MCP so agents without
a Linux runtime can use this host as a remote Linux harness.

Deployment
----------
The service binds ``127.0.0.1:8765`` and is fronted by nginx terminating TLS
with a Let's Encrypt certificate. Public ingress is nginx :443 only; the
harness is not directly reachable from the internet. For localhost-only use
(no TLS, no nginx), bind ``127.0.0.1`` and connect directly.

Configuration (env vars)
------------------------
HARNESS_HOST
    Bind address. Default ``127.0.0.1``. Keep ``127.0.0.1`` when fronted by
    nginx; set ``0.0.0.0`` only for direct exposure (not recommended without
    TLS).
HARNESS_PORT
    Port. Default ``8765``.
HARNESS_TOKEN
    Bearer token. When set, every ``/mcp`` request must carry
    ``Authorization: Bearer <HARNESS_TOKEN>``. Leave unset to disable auth
    (only safe behind localhost bind or a reverse proxy with auth).
HARNESS_ALLOWED_ORIGINS
    Optional comma-separated allowlist of ``Origin`` header values. When set,
    requests bearing an ``Origin`` header not in the list are rejected with
    403. Requests with no ``Origin`` (non-browser agent clients) are allowed.

The MCP endpoint is ``POST/GET /mcp`` (Streamable HTTP, stateless). A
``GET /health`` liveness endpoint is also served and is always open.
"""

from __future__ import annotations

import json
import os
from typing import Annotated

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from . import tools as T

# FastMCP is imported lazily-friendly: it needs the mcp package which is a
# declared dependency. Import at module load is fine once installed.
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings


DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def _config() -> dict[str, object]:
    host = os.environ.get("HARNESS_HOST", DEFAULT_HOST)
    port = int(os.environ.get("HARNESS_PORT", str(DEFAULT_PORT)))
    token = os.environ.get("HARNESS_TOKEN") or None
    auth_user = os.environ.get("HARNESS_AUTH_USER") or None
    auth_pass = os.environ.get("HARNESS_AUTH_PASS") or None
    raw_origins = os.environ.get("HARNESS_ALLOWED_ORIGINS") or ""
    origins = {o.strip() for o in raw_origins.split(",") if o.strip()} or None
    return {"host": host, "port": port, "token": token, "auth_user": auth_user, "auth_pass": auth_pass, "origins": origins}


def build_mcp() -> FastMCP:
    """Build the FastMCP server with all harness tools registered."""
    mcp = FastMCP(
        name="linux-harness",
        instructions=(
            "Linux harness: execute shell commands, run Python code, and "
            "manage files on this host. Every shell/python call has a timeout "
            "and output is truncated to 1 MiB per stream. Filesystem access is "
            "NOT sandboxed; absolute paths are allowed."
        ),
        host=str(_config()["host"]),
        port=int(_config()["port"]),  # type: ignore[arg-type]
        streamable_http_path="/mcp",
        stateless_http=False,
        json_response=False,
        log_level="INFO",
        # DNS rebinding protection disabled: the service binds 127.0.0.1 only
        # (no direct public ingress), nginx fronts it with a fixed domain and
        # terminates TLS, and bearer-token auth gates /mcp. The MCP SDK's
        # built-in Host/Origin check is redundant here and would reject the
        # nginx-proxied Host header. Use HARNESS_ALLOWED_ORIGINS for Origin
        # validation if browser clients connect.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )

    # --- Shell -----------------------------------------------------------
    @mcp.tool(
        name="shell_exec",
        description=(
            "Execute a shell command on the host via /bin/bash -c and return "
            "captured stdout/stderr, exit code, and timing. Has a hard timeout "
            "(default 120s, max 600s); on timeout the process group is killed "
            "and timed_out=true. Output is truncated to 1 MiB per stream."
        ),
    )
    def shell_exec(
        command: Annotated[str, "Shell command string to execute."],
        cwd: Annotated[str | None, "Working directory (absolute or ~-expanded)."] = None,
        env: Annotated[dict[str, str] | None, "Extra/override env vars merged onto the process env."] = None,
        timeout: Annotated[int, "Timeout in seconds (clamped to [120, 600])."] = 120,
    ) -> dict:
        """Run a shell command and return its captured output."""
        return T.shell_exec(command, cwd=cwd, env=env, timeout=timeout).to_dict()

    # --- Python ----------------------------------------------------------
    @mcp.tool(
        name="python_exec",
        description=(
            "Execute Python code on the host with the system python3. Code is "
            "written to a temp file and run as a script (so __file__, argv, and "
            "imports behave normally). Returns captured stdout/stderr, exit code, "
            "and timing. Same timeout/truncation rules as shell_exec."
        ),
    )
    def python_exec(
        code: Annotated[str, "Python source code to execute."],
        cwd: Annotated[str | None, "Working directory for the script."] = None,
        env: Annotated[dict[str, str] | None, "Extra/override env vars."] = None,
        args: Annotated[list[str] | None, "Extra sys.argv passed after the script path."] = None,
        timeout: Annotated[int, "Timeout in seconds (clamped to [120, 600])."] = 120,
    ) -> dict:
        """Run Python code and return its captured output."""
        return T.python_exec(code, cwd=cwd, env=env, timeout=timeout, args=args).to_dict()

    # --- File management -------------------------------------------------
    @mcp.tool(
        name="file_read",
        description=(
            "Read a file and return its contents. Auto-detects text vs binary: "
            "text returns as a utf-8 string (encoding='utf-8'); binary returns "
            "base64 (encoding='base64'). Use offset to skip leading bytes. "
            "Output capped at max_bytes (default 5 MiB)."
        ),
    )
    def file_read(
        path: Annotated[str, "File path (absolute or ~-expanded)."],
        max_bytes: Annotated[int, "Maximum bytes to read (default 5242880)."] = 5_242_880,
        offset: Annotated[int, "Byte offset to start reading from."] = 0,
    ) -> dict:
        """Read a file (text or binary)."""
        return T.file_read(path, max_bytes=max_bytes, offset=offset)

    @mcp.tool(
        name="file_write",
        description=(
            "Write content to a file, creating parent directories as needed. "
            "Supports append mode and base64 binary content (encoding='base64'). "
            "Default encoding is utf-8 text."
        ),
    )
    def file_write(
        path: Annotated[str, "Destination file path."],
        content: Annotated[str, "Content to write (text, or base64 if encoding='base64')."],
        append: Annotated[bool, "If true, append instead of overwriting."] = False,
        encoding: Annotated[str, "'utf-8' (text) or 'base64' (binary)."] = "utf-8",
    ) -> dict:
        """Write text or binary content to a file."""
        return T.file_write(path, content, append=append, encoding=encoding)

    @mcp.tool(
        name="list_dir",
        description=(
            "List a directory's entries with name, type (file/dir/symlink/other), "
            "size, and symlink target. Use detail=false for a fast name-only listing."
        ),
    )
    def list_dir(
        path: Annotated[str, "Directory path to list."],
        detail: Annotated[bool, "Include type/size/target metadata."] = True,
    ) -> dict:
        """List directory contents."""
        return T.list_dir(path, detail=detail)

    @mcp.tool(
        name="make_dir",
        description="Create a directory, with parents by default. Set mode for permissions.",
    )
    def make_dir(
        path: Annotated[str, "Directory path to create."],
        parents: Annotated[bool, "Create parent directories as needed."] = True,
        mode: Annotated[int | None, "Octal mode, e.g. 0o755. None = default."] = None,
    ) -> dict:
        """Create a directory."""
        return T.make_dir(path, parents=parents, mode=mode)

    @mcp.tool(
        name="delete_path",
        description=(
            "Delete a file or directory. For non-empty directories set recursive=true. "
            "Refuses to delete non-empty dirs without recursive=true."
        ),
    )
    def delete_path(
        path: Annotated[str, "Path to delete."],
        recursive: Annotated[bool, "Allow deleting non-empty directories."] = False,
    ) -> dict:
        """Delete a file or directory."""
        return T.delete_path(path, recursive=recursive)

    @mcp.tool(
        name="move_path",
        description="Move or rename a path. Cross-device moves supported. Set overwrite=true to replace an existing destination.",
    )
    def move_path(
        src: Annotated[str, "Source path."],
        dst: Annotated[str, "Destination path."],
        overwrite: Annotated[bool, "Overwrite destination if it exists."] = False,
    ) -> dict:
        """Move/rename a path."""
        return T.move_path(src, dst, overwrite=overwrite)

    @mcp.tool(
        name="stat_path",
        description=(
            "Stat a path: returns type, size, mode (octal), mtime, symlink target, "
            "uid/gid. Follows symlinks for the real target's type/size; reports the "
            "link's own mode and target separately."
        ),
    )
    def stat_path(
        path: Annotated[str, "Path to stat."],
    ) -> dict:
        """Get file/directory metadata."""
        return T.stat_path(path)

    @mcp.tool(
        name="glob_search",
        description=(
            "Glob-search a pattern under a root directory and return matched paths. "
            "Use ** for recursion, e.g. '**/*.py'. Excludes dotfiles unless "
            "include_hidden=true. Limited to 1000 matches."
        ),
    )
    def glob_search(
        pattern: Annotated[str, "Glob pattern, e.g. '*.py' or '**/*.txt'."],
        root: Annotated[str, "Root directory to search in."] = ".",
        include_hidden: Annotated[bool, "Include dotfiles/dotdirs."] = False,
        limit: Annotated[int, "Maximum matches to return."] = 1000,
    ) -> dict:
        """Glob-search for paths matching a pattern."""
        return T.glob_search(pattern, root=root, include_hidden=include_hidden, limit=limit)

    @mcp.tool(
        name="health_check",
        description=(
            "Return the harness service health and host summary: status, "
            "version, tool count, transport, auth mode, and host OS/kernel/arch. "
            "Use this to verify the harness is reachable and responsive through "
            "the MCP endpoint (no separate HTTP call needed)."
        ),
    )
    def health() -> dict:
        """Report harness health and host info."""
        import platform

        cfg = _config()
        return {
            "status": "ok",
            "service": "linux-harness",
            "version": __version__,
            "mcp_endpoint": "/mcp",
            "transport": "streamable-http",
            "host_bind": cfg["host"],
            "port": cfg["port"],
            "auth": "basic" if cfg["auth_user"] else ("bearer" if cfg["token"] else "disabled"),
            "origin_check": bool(cfg["origins"]),
            "host_os": platform.platform(),
            "host_kernel": platform.release(),
            "host_arch": platform.machine(),
            "python_version": platform.python_version(),
        }

    # --- OpenCode CLI -----------------------------------------------------

    @mcp.tool(
        name="opencode_run",
        description=(
            "Execute a complex task by invoking the opencode CLI with the "
            "given prompt. The prompt is passed through unchanged. Use this "
            "for tasks that benefit from opencode's full agent capabilities: "
            "multi-step reasoning, code generation, research, debugging. "
            "Returns JSON-formatted output from opencode. "
            "WARNING: this is a long-running tool (up to 600s). "
            "Permissions are auto-approved (--dangerously-skip-permissions)."
        ),
    )
    def opencode_run(
        prompt: Annotated[str, "The task prompt to send to opencode CLI."],
        timeout: Annotated[
            int, "Maximum execution time in seconds (clamped to [120, 600]). Default 600."
        ] = 600,
    ) -> dict:
        """Run opencode CLI with the given prompt (unchanged)."""
        return T.opencode_exec(prompt, ultrawork=False, timeout=timeout).to_dict()

    @mcp.tool(
        name="opencode_ultrawork",
        description=(
            "Execute a complex task with ULTRAWORK MODE enabled. Prepends "
            "a rigorous ultrawork preamble to the prompt before invoking "
            "opencode CLI. The preamble enforces: absolute certainty before "
            "coding, mandatory plan agent invocation, TDD workflow (RED->GREEN->"
            "SURFACE), manual QA mandate, and strict no-compromise execution. "
            "Use this for high-stakes tasks requiring maximum precision. "
            "WARNING: long-running (up to 600s), auto-approves permissions."
        ),
    )
    def opencode_ultrawork(
        prompt: Annotated[str, "The task prompt to send with ultrawork preamble prepended."],
        timeout: Annotated[
            int, "Maximum execution time in seconds (clamped to [120, 600]). Default 600."
        ] = 600,
    ) -> dict:
        """Run opencode CLI with ultrawork preamble prepended."""
        return T.opencode_exec(prompt, ultrawork=True, timeout=timeout).to_dict()

    return mcp


# --- Transport security middleware --------------------------------------------
#
# Pure ASGI middleware (NOT BaseHTTPMiddleware). BaseHTTPMiddleware consumes the
# response body stream, which breaks the MCP Streamable HTTP transport's
# streaming/SSE responses. These middlewares only inspect the request and either
# short-circuit with an error response or delegate untouched to the inner app,
# so streaming responses pass through verbatim.


def _headers_dict(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


async def _send_json(send: Send, status: int, payload: dict) -> None:
    body = json.dumps(payload).encode("utf-8")
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json"),
        (b"content-length", str(len(body)).encode("ascii")),
    ]})
    await send({"type": "http.response.body", "body": body})


class AuthMiddleware:
    """HTTP Basic or Bearer auth on /mcp. /health stays open. Pure ASGI, streaming-safe.

    Supports two auth modes (checked in order):
    1. Basic Auth via HARNESS_AUTH_USER + HARNESS_AUTH_PASS
    2. Bearer token via HARNESS_TOKEN (legacy/fallback)
    At least one must be configured; if both are set, Basic is checked first.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = scope.get("path", "")
            is_mcp = path == "/mcp" or path.startswith("/mcp/")
            cfg = _config()
            auth_user = cfg["auth_user"]
            auth_pass = cfg["auth_pass"]
            token = cfg["token"]
            if is_mcp and (auth_user or token):
                auth = _headers_dict(scope).get("authorization", "")
                if auth_user and auth.startswith("Basic "):
                    import base64

                    try:
                        decoded = base64.b64decode(auth[6:]).decode("utf-8")
                        user, _, password = decoded.partition(":")
                    except Exception:
                        await _send_json(send, 401, {"error": "invalid basic auth"})
                        return
                    if user != auth_user or password != auth_pass:
                        await _send_json(send, 401, {"error": "invalid credentials"})
                        return
                elif token and auth.startswith("Bearer "):
                    if auth[7:].strip() != token:
                        await _send_json(send, 401, {"error": "invalid token"})
                        return
                else:
                    await _send_json(send, 401, {"error": "authentication required"})
                    return
        await self.app(scope, receive, send)


class OriginMiddleware:
    """DNS-rebinding protection: validate Origin when present and allowlist set.

    Pure ASGI, streaming-safe. Requests with no Origin header (non-browser
    agent clients) are allowed through.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            origins = _config()["origins"]
            origin = _headers_dict(scope).get("origin")
            if origins and origin is not None and origin not in origins:
                await _send_json(send, 403, {"error": f"origin not allowed: {origin}"})
                return
        await self.app(scope, receive, send)


async def _health(request: Request) -> Response:
    cfg = _config()
    return JSONResponse(
        {
            "status": "ok",
            "service": "linux-harness",
            "version": __version__,
            "mcp_endpoint": "/mcp",
            "transport": "streamable-http",
            "host": cfg["host"],
            "port": cfg["port"],
            "auth": "basic" if cfg["auth_user"] else ("bearer" if cfg["token"] else "disabled"),
            "origin_check": bool(cfg["origins"]),
        }
    )


def build_app() -> Starlette:
    """Build the MCP Starlette app with auth + origin middleware and /health.

    Mutates the FastMCP-produced Starlette app directly instead of wrapping it
    via ``Mount``. A mounted sub-app's lifespan does not run, so the Streamable
    HTTP session-manager task group never starts and every request fails with
    "Task group is not initialized".
    """
    mcp = build_mcp()
    app = mcp.streamable_http_app()
    app.router.routes.insert(0, Route("/health", _health, methods=["GET"]))
    # Starlette.add_middleware prepends, so the last added runs outermost.
    # Origin must be checked before Auth: add Auth first, then Origin.
    app.add_middleware(AuthMiddleware)
    app.add_middleware(OriginMiddleware)
    return app


def _build_arg_parser():
    import argparse

    cfg = _config()
    p = argparse.ArgumentParser(
        prog="linux-harness",
        description="MCP server exposing this host as a Linux harness over Streamable HTTP.",
    )
    p.add_argument("--host", default=str(cfg["host"]), help=f"bind address (env HARNESS_HOST, default {cfg['host']})")
    p.add_argument("--port", type=int, default=int(cfg["port"]), help=f"port (env HARNESS_PORT, default {cfg['port']})")  # type: ignore[arg-type]
    p.add_argument("--token", default=cfg["token"], help="bearer token required on /mcp (env HARNESS_TOKEN)")
    p.add_argument(
        "--allowed-origins",
        default=",".join(cfg["origins"]) if cfg["origins"] else None,
        help="comma-separated Origin allowlist for DNS-rebinding protection (env HARNESS_ALLOWED_ORIGINS)",
    )
    return p


def main() -> None:
    """Entry point: run the harness MCP server over Streamable HTTP."""
    import uvicorn

    args = _build_arg_parser().parse_args()
    os.environ["HARNESS_HOST"] = args.host
    os.environ["HARNESS_PORT"] = str(args.port)
    if args.token:
        os.environ["HARNESS_TOKEN"] = args.token
    if args.allowed_origins:
        os.environ["HARNESS_ALLOWED_ORIGINS"] = args.allowed_origins

    cfg = _config()
    app = build_app()
    uvicorn.run(
        app,
        host=str(cfg["host"]),
        port=int(cfg["port"]),  # type: ignore[arg-type]
        log_level="info",
    )


if __name__ == "__main__":
    main()
