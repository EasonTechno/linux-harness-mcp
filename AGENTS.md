# AGENTS.md — Linux Harness MCP Server

A Model Context Protocol (MCP) server that exposes this host as a **Linux harness** over public-trusted HTTPS. Purpose: give AI agents that have no Linux runtime of their own a remote shell, Python, and filesystem on this machine.

## What an agent sees

Connect any Streamable-HTTP MCP client to the endpoint below. The certificate is publicly trusted (Let's Encrypt) — no custom CA, no `verify=False`.

```
Endpoint: https://eas-ai-harness.duckdns.org/mcp
Auth:     Bearer token (see "Getting the token" below)
```

A ready-to-edit client config is at [`mcp-client.json`](./mcp-client.json).

## Tools (10)

| Tool | What it does | Key params |
|------|--------------|------------|
| `shell_exec` | Run a shell command via `/bin/bash -c` | `command`, `cwd?`, `env?`, `timeout?` (120–600s) |
| `python_exec` | Run Python with system `python3` (script file, real argv) | `code`, `cwd?`, `env?`, `args?`, `timeout?` |
| `file_read` | Read a file; auto text/binary (base64) | `path`, `max_bytes?`, `offset?` |
| `file_write` | Write text or base64 binary; creates parents | `path`, `content`, `append?`, `encoding?` |
| `list_dir` | List directory entries (type/size/symlink target) | `path`, `detail?` |
| `make_dir` | Create a directory | `path`, `parents?`, `mode?` |
| `delete_path` | Delete file or directory | `path`, `recursive?` (required for non-empty dir) |
| `move_path` | Move/rename (cross-device, overwrite opt-in) | `src`, `dst`, `overwrite?` |
| `stat_path` | Stat: type, size, mode, mtime, symlink target, uid/gid | `path` |
| `glob_search` | Glob match paths under a root | `pattern`, `root?`, `include_hidden?`, `limit?` |

### Safety bounds (enforced server-side)

- Shell/python: hard timeout, clamped to **120–600 s**; on timeout the process group is killed.
- Output: truncated to **1 MiB** per stream (stdout, stderr); `truncated=true` in result when hit.
- `file_read`: capped at 5 MiB default (tunable via `max_bytes`).
- Filesystem is **NOT sandboxed** — absolute paths allowed. The security boundary is the transport (TLS + bearer token), not the tools.

### Result shape

All tools return a JSON object as `TextContent`. On failure the result has `isError=true` and the text describes the error (e.g. `not found: /x`). Examples:

- `shell_exec` → `{"exit_code":0,"stdout":"...","stderr":"...","timed_out":false,"duration_ms":12,"command":"...","pid":123}`
- `file_read` → `{"path":"...","size":11,"content":"...","encoding":"utf-8"|"base64","truncated":false}`
- `file_write` → `{"path":"...","bytes_written":11,"size":11,"appended":false}`

## Getting the token

The bearer token is generated at install time and stored root-only on the server host:

```bash
# on the server host:
sudo cat /etc/linux-harness/env       # see HARNESS_TOKEN=...
sudo cat /root/.linux-harness-token   # token only
```

Put the token value (without `HARNESS_TOKEN=`) into the `Authorization: Bearer <token>` header, or into `mcp-client.json` replacing `PASTE_TOKEN_HERE`.

## Health check (no token needed)

```
GET https://eas-ai-harness.duckdns.org/health
-> {"status":"ok","service":"linux-harness","version":"0.1.0","mcp_endpoint":"/mcp","transport":"streamable-http","auth":"bearer","origin_check":false}
```

## Architecture

```
agent (any MCP client)
  │  HTTPS (TLS 1.2/1.3, Let's Encrypt)
  ▼
nginx :443  ── proxy_pass ──►  127.0.0.1:8765  (uvicorn + FastMCP Streamable HTTP)
                                  │
                                  ▼  tools execute here
                              shell / python3 / filesystem  (as root)
```

- Public ingress is **only** nginx :443. The harness uvicorn binds `127.0.0.1` only — not directly reachable from the internet.
- `80` redirects to `443`.
- TLS terminated by nginx; certificate auto-renewed by acme.sh (Let's Encrypt, DNS-01 via DuckDNS) and reloaded automatically.
- MCP transport: Streamable HTTP, stateless, JSON responses, endpoint `/mcp`.
- Auth: pure-ASGI bearer-token middleware on `/mcp` only (streaming-safe). `/health` is open.

## Operating the server

```bash
# status
systemctl status linux-harness nginx

# restart after config/code change
systemctl restart linux-harness   # the MCP server
systemctl reload nginx            # the TLS reverse proxy

# logs
journalctl -u linux-harness -f
journalctl -u nginx -f

# current tunnel/cert
openssl x509 -in /etc/nginx/ssl/eas-ai-harness.crt -noout -dates
/opt/acme/acme.sh --list

# rotate token: edit /etc/linux-harness/env, change HARNESS_TOKEN, restart linux-harness
```

## Source layout

```
src/linux_harness/
  __init__.py    # version
  tools.py       # transport-agnostic core ops (shell/python/file) with timeouts + truncation
  server.py      # FastMCP + Streamable HTTP + ASGI auth/origin middleware + /health + CLI
tests/
  test_harness_e2e.py   # starts server, drives real MCP client SDK over HTTP
pyproject.toml   # deps: mcp>=1.28, uvicorn, starlette, pydantic; console script linux-harness
mcp-client.json  # ready-to-edit MCP client config
README.md        # user-facing install/run doc
```

## Install (on a fresh host)

```bash
pip install -e .                                    # installs linux-harness console script
# /etc/linux-harness/env: HARNESS_HOST=127.0.0.1 HARNESS_PORT=8765 HARNESS_TOKEN=<random>
linux-harness                                      # or via the systemd unit
```

For public HTTPS exposure, front it with nginx + Let's Encrypt as documented above. For localhost-only use (no TLS), bind `127.0.0.1` and skip nginx.

## Security posture — read before relying on this

- The service runs **as root** and grants full shell, Python, and filesystem over the network. **Anyone with the bearer token has root on this host.** Treat the token like a root password.
- TLS is public-trusted (Let's Encrypt) — agent clients need no custom CA.
- No sandboxing on tools by design (this is a Linux harness, not a jail). If you need confinement, run the service in a VM/container/namespace and accept reduced capability.
- `HARNESS_ALLOWED_ORIGINS` is unset: correct for non-browser agent clients (they send no `Origin`). Set it only if browser-based clients connect.
- Rate limiting / IP allowlisting is not configured at nginx. Add `limit_req` / `allow deny` in nginx if exposure grows.

## Tested

- `pytest tests/ -q` → 6 passed (health; list+call all tools; tool error → MCP `isError`; no-token → 401; valid token accepted; disallowed Origin → 403).
- Live end-to-end over `https://eas-ai-harness.duckdns.org/mcp` with the official MCP Python client (default cert verification, bearer token): `shell_exec`, `python_exec`, `file_write`, `file_read` all succeed.
