#!/usr/bin/env python3
"""lhm — Linux Harness Manager.

Install, configure, and manage the linux-harness MCP server as a systemd
service.  Provides interactive setup, status checks, log viewing, and
configuration management.
"""

from __future__ import annotations

import argparse
import os
import secrets
import shutil
import subprocess
import sys
import time
from getpass import getpass
from pathlib import Path
from typing import Optional

from . import __version__

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SERVICE_NAME = "linux-harness"
SERVICE_FILE = f"/etc/systemd/system/{SERVICE_NAME}.service"
ENV_DIR = "/etc/linux-harness"
ENV_FILE = f"{ENV_DIR}/env"
HEALTH_TIMEOUT = 5  # seconds

NGROK_SERVICE_NAME = "ngrok-harness"
NGROK_SERVICE_FILE = f"/etc/systemd/system/{NGROK_SERVICE_NAME}.service"
NGROK_CONFIG_DIR = "/root/.config/ngrok"
NGROK_CONFIG_FILE = f"{NGROK_CONFIG_DIR}/ngrok.yml"
NGROK_API_URL = "http://127.0.0.1:4040"


SERVICE_TEMPLATE = """\
[Unit]
Description=Linux Harness MCP server (Streamable HTTP)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
Group=root
EnvironmentFile={env_file}
ExecStart={exec_start}
Restart=on-failure
RestartSec=3
TimeoutStopSec=10
KillSignal=SIGINT
StandardOutput=journal
StandardError=journal
SyslogIdentifier={service_name}
NoNewPrivileges=true
LimitNOFILE=1048576

[Install]
WantedBy=multi-user.target
"""


NGROK_SERVICE_TEMPLATE = """\
[Unit]
Description=ngrok HTTPS tunnel for linux-harness
After={harness_service}.service network-online.target
Wants=network-online.target
Requires={harness_service}.service

[Service]
Type=simple
Environment=HOME=/root
ExecStart={ngrok_bin} http {port} --pooling-enabled --log=stdout --log-format=logfmt
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal
SyslogIdentifier=ngrok

[Install]
WantedBy=multi-user.target
"""


# ---------------------------------------------------------------------------
# ANSI helpers (no external deps)
# ---------------------------------------------------------------------------

class _C:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    CYAN = "\033[36m"

    @staticmethod
    def supports_color() -> bool:
        return sys.stdout.isatty()


_NO_COLOR = not _C.supports_color()


def _c(code: str, text: str) -> str:
    if _NO_COLOR:
        return text
    return f"{code}{text}{_C.RESET}"


def info(msg: str) -> None:
    print(f"{_c(_C.CYAN, 'ℹ')}  {msg}")


def success(msg: str) -> None:
    print(f"{_c(_C.GREEN, '✓')}  {msg}")


def warn(msg: str) -> None:
    print(f"{_c(_C.YELLOW, '⚠')}  {msg}")


def error(msg: str) -> None:
    print(f"{_c(_C.RED, '✗')}  {msg}", file=sys.stderr)


# ---------------------------------------------------------------------------
# Prompt helpers
# ---------------------------------------------------------------------------

def prompt(
    msg: str,
    default: Optional[str] = None,
    validator=None,
    secret: bool = False,
) -> str:
    """Text input with optional default and validation."""
    suffix = f" {_c(_C.DIM, f'({default})')}" if default else ""
    label = f"{_c(_C.BOLD, '?')}  {msg}{suffix}: "
    while True:
        try:
            if secret:
                val = getpass(label).strip()
            else:
                val = input(label).strip()
        except EOFError:
            if default is not None:
                return default
            error("No input available and no default.")
            sys.exit(1)
        if not val and default is not None:
            val = default
        if not val:
            error("Value required.")
            continue
        if validator:
            err = validator(val)
            if err:
                error(err)
                continue
        return val


def confirm(msg: str, default: bool = True) -> bool:
    hint = "Y/n" if default else "y/N"
    while True:
        try:
            val = input(
                f"{_c(_C.BOLD, '?')}  {msg} {_c(_C.DIM, f'[{hint}]')}: "
            ).strip().lower()
        except EOFError:
            return default
        if not val:
            return default
        if val in ("y", "yes"):
            return True
        if val in ("n", "no"):
            return False
        error("Please enter y or n.")


def select(msg: str, choices: list[str], default: int = 0) -> int:
    """Numbered selection.  Returns the 0-based index."""
    print(f"{_c(_C.BOLD, '?')}  {msg}")
    for i, choice in enumerate(choices, 1):
        marker = _c(_C.CYAN, ">") if i == default + 1 else " "
        print(f"  {marker} {i}. {choice}")
    while True:
        raw = input(
            f"  {_c(_C.DIM, f'Enter number (default {default + 1})')}: "
        ).strip()
        if not raw:
            return default
        if raw.isdigit() and 1 <= int(raw) <= len(choices):
            return int(raw) - 1
        error(f"Enter a number 1-{len(choices)}.")


# ---------------------------------------------------------------------------
# Shell helpers
# ---------------------------------------------------------------------------

def is_root() -> bool:
    return os.geteuid() == 0


def run(cmd: str, *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, shell=True, capture_output=capture, text=True)
    if check and r.returncode != 0:
        error(f"Command failed: {cmd}")
        if capture and r.stderr:
            error(r.stderr.strip())
        sys.exit(1)
    return r


def parse_env() -> dict[str, str]:
    path = Path(ENV_FILE)
    try:
        if not path.exists():
            return {}
        text = path.read_text()
    except PermissionError:
        return {}
    env: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


def find_executable() -> str:
    return shutil.which(SERVICE_NAME) or f"/usr/local/bin/{SERVICE_NAME}"


def ngrok_installed() -> str | None:
    return shutil.which("ngrok")


def ngrok_service_active() -> bool:
    r = run(f"systemctl is-active {NGROK_SERVICE_NAME}", capture=True, check=False)
    return r.stdout.strip() == "active"


def ngrok_public_url() -> str | None:
    try:
        import urllib.request
        import json

        with urllib.request.urlopen(f"{NGROK_API_URL}/api/tunnels", timeout=3) as resp:
            data = json.loads(resp.read())
            tunnels = data.get("tunnels", [])
            for t in tunnels:
                url = t.get("public_url", "")
                if url.startswith("https://"):
                    return url
    except Exception:
        pass
    return None


def setup_ngrok(port: str) -> None:
    print(f"\n{_c(_C.BOLD, '--- Public Exposure (ngrok) ---')}")

    ngrok_bin = ngrok_installed()
    if not ngrok_bin:
        warn("ngrok binary not found.")
        if confirm("Download and install ngrok?", default=True):
            info("Installing ngrok ...")
            run(
                "curl -sSL https://ngrok-agent.s3.amazonaws.com/ngrok-v3-stable-linux-amd64.tgz "
                "| tar -xz -C /usr/local/bin",
                check=False,
            )
            ngrok_bin = ngrok_installed()
        if not ngrok_bin:
            error("ngrok installation failed. Install manually from https://ngrok.com/download")
            return
        success(f"ngrok installed: {ngrok_bin}")

    # Authtoken
    need_auth = True
    if Path(NGROK_CONFIG_FILE).exists():
        try:
            content = Path(NGROK_CONFIG_FILE).read_text()
            if "authtoken:" in content:
                need_auth = False
        except PermissionError:
            pass

    if need_auth:
        print(f"\n  Get your authtoken from {_c(_C.CYAN, 'https://dashboard.ngrok.com/get-started/your-authtoken')}")
        token = prompt("ngrok authtoken", secret=True)
        Path(NGROK_CONFIG_DIR).mkdir(parents=True, exist_ok=True)
        Path(NGROK_CONFIG_FILE).write_text(f'version: "3"\nagent:\n    authtoken: {token}\n')
        success("ngrok authtoken saved.")
    else:
        success("ngrok authtoken already configured.")

    # Write service file
    info("Writing ngrok service file ...")
    content = NGROK_SERVICE_TEMPLATE.format(
        harness_service=SERVICE_NAME,
        ngrok_bin=ngrok_bin,
        port=port,
    )
    Path(NGROK_SERVICE_FILE).write_text(content)
    run("systemctl daemon-reload")
    run(f"systemctl enable {NGROK_SERVICE_NAME}")

    if confirm("Start ngrok tunnel now?", default=True):
        info("Starting ngrok ...")
        run(f"systemctl restart {NGROK_SERVICE_NAME}")
        time.sleep(4)
        url = ngrok_public_url()
        if url:
            success(f"ngrok tunnel active: {_c(_C.CYAN, url)}")
        else:
            if ngrok_service_active():
                warn("ngrok service is running but public URL not yet available.")
            else:
                error("ngrok service failed to start.")
                warn(f"Check logs: journalctl -u {NGROK_SERVICE_NAME} -f")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_install(args: argparse.Namespace) -> None:
    """Interactive setup: configure + install systemd service + start."""
    if not is_root():
        error("lhm install must run as root (use sudo).")
        sys.exit(1)

    print(f"\n{_c(_C.BOLD + _C.CYAN, '🚀 Linux Harness Manager — Installation')}\n")

    existing_env = parse_env()

    if existing_env:
        warn(f"Existing configuration found at {ENV_FILE}")
        if not confirm("Reconfigure?", default=False):
            info("Keeping existing configuration.")
        else:
            existing_env = {}

    if not existing_env:
        # --- Bind address ---
        host = prompt(
            "Bind address",
            default="127.0.0.1",
            validator=lambda v: None if v else "Required.",
        )

        # --- Port ---
        port = prompt(
            "Port",
            default="8765",
            validator=lambda v: None
            if v.isdigit() and 1 <= int(v) <= 65535
            else "Enter a valid port (1-65535).",
        )

        # --- Auth method ---
        auth_idx = select(
            "Authentication method",
            [
                "Basic Auth (username/password)",
                "Bearer Token",
                "None (not recommended — open access)",
            ],
            default=0,
        )

        auth_lines: list[str] = []
        if auth_idx == 0:
            username = prompt("Username", default="admin")
            suggested_pw = secrets.token_urlsafe(12)
            print(f"  {_c(_C.DIM, f'Suggested password: {suggested_pw}')}")
            if confirm("Use suggested password?", default=True):
                password = suggested_pw
            else:
                while True:
                    password = prompt("Password", secret=True)
                    if len(password) < 4:
                        error("Password too short (min 4 chars).")
                        continue
                    if password != prompt("Confirm password", secret=True):
                        error("Passwords don't match.")
                        continue
                    break
            auth_lines.append(f"HARNESS_AUTH_USER={username}")
            auth_lines.append(f"HARNESS_AUTH_PASS={password}")
        elif auth_idx == 1:
            suggested_tok = secrets.token_urlsafe(24)
            print(f"  {_c(_C.DIM, f'Suggested token: {suggested_tok}')}")
            if confirm("Use suggested token?", default=True):
                token = suggested_tok
            else:
                token = prompt("Token")
            auth_lines.append(f"HARNESS_TOKEN={token}")

        # --- Origins ---
        origins = ""
        if confirm(
            "Restrict allowed Origins (DNS-rebinding protection)?", default=False
        ):
            origins = prompt(
                "Comma-separated Origin list (e.g. https://example.com)"
            )

        # --- Write env file ---
        info(f"Writing configuration to {ENV_FILE} ...")
        os.makedirs(ENV_DIR, exist_ok=True)
        lines = [f"HARNESS_HOST={host}", f"HARNESS_PORT={port}"]
        lines.extend(auth_lines)
        if origins:
            lines.append(f"HARNESS_ALLOWED_ORIGINS={origins}")
        Path(ENV_FILE).write_text("\n".join(lines) + "\n")
        os.chmod(ENV_FILE, 0o600)
        success(f"Configuration written to {ENV_FILE}")

    # --- Write systemd service ---
    exec_start = find_executable()
    info("Writing systemd service file ...")
    service_content = SERVICE_TEMPLATE.format(
        env_file=ENV_FILE,
        exec_start=exec_start,
        service_name=SERVICE_NAME,
    )
    Path(SERVICE_FILE).write_text(service_content)
    success(f"Service file written to {SERVICE_FILE}")

    # --- Reload + enable + start ---
    info("Reloading systemd daemon ...")
    run("systemctl daemon-reload")

    info("Enabling service ...")
    run(f"systemctl enable {SERVICE_NAME}")

    if confirm("Start service now?", default=True):
        info("Starting service ...")
        run(f"systemctl restart {SERVICE_NAME}")
        time.sleep(1)

    # --- Verify ---
    r = run(f"systemctl is-active {SERVICE_NAME}", capture=True, check=False)
    if r.stdout.strip() == "active":
        success(f"Service is {_c(_C.GREEN, 'active (running)')}")
    else:
        error(f"Service is {r.stdout.strip() or 'unknown'}")
        warn(f"Check logs: journalctl -u {SERVICE_NAME} -f")

    if confirm("Expose via ngrok for public HTTPS access?", default=False):
        setup_ngrok(port)

    # --- Summary ---
    env = parse_env()
    host = env.get("HARNESS_HOST", "127.0.0.1")
    port = env.get("HARNESS_PORT", "8765")
    auth = (
        "basic"
        if env.get("HARNESS_AUTH_USER")
        else ("bearer" if env.get("HARNESS_TOKEN") else "none")
    )

    print(f"\n{_c(_C.BOLD, '--- Summary ---')}")
    print(f"  Endpoint:  {_c(_C.CYAN, f'http://{host}:{port}/mcp')}")
    print(f"  Health:    {_c(_C.CYAN, f'http://{host}:{port}/health')}")
    print(f"  Auth:      {auth}")
    print(f"  Service:   systemctl status {SERVICE_NAME}")
    print(f"  Logs:      journalctl -u {SERVICE_NAME} -f")
    print()


def cmd_uninstall(args: argparse.Namespace) -> None:
    if not is_root():
        error("lhm uninstall must run as root (use sudo).")
        sys.exit(1)

    print(f"\n{_c(_C.BOLD + _C.RED, 'Uninstall Linux Harness')}\n")

    if not confirm("This will stop and remove the service. Continue?", default=False):
        info("Aborted.")
        return

    if ngrok_service_active():
        info("Stopping ngrok tunnel ...")
        run(f"systemctl stop {NGROK_SERVICE_NAME}", check=False)
        run(f"systemctl disable {NGROK_SERVICE_NAME}", check=False)
        Path(NGROK_SERVICE_FILE).unlink(missing_ok=True)
        success("ngrok service removed.")

    if Path(SERVICE_FILE).exists():
        info("Stopping service ...")
        run(f"systemctl stop {SERVICE_NAME}", check=False)
        info("Disabling service ...")
        run(f"systemctl disable {SERVICE_NAME}", check=False)
        info("Removing service file ...")
        Path(SERVICE_FILE).unlink(missing_ok=True)
        run("systemctl daemon-reload")
        success("Service removed.")

    if Path(ENV_FILE).exists():
        if confirm(f"Remove configuration file ({ENV_FILE})?", default=True):
            Path(ENV_FILE).unlink()
            try:
                Path(ENV_DIR).rmdir()
            except OSError:
                pass
            success("Configuration removed.")

    success("Uninstall complete.")


def cmd_status(args: argparse.Namespace) -> None:
    r = run(f"systemctl is-active {SERVICE_NAME}", capture=True, check=False)
    state = r.stdout.strip()

    if state == "active":
        print(f"{_c(_C.GREEN, '●')} {SERVICE_NAME} — {_c(_C.GREEN, 'active (running)')}")
    elif state == "inactive":
        print(f"{_c(_C.RED, '●')} {SERVICE_NAME} — {_c(_C.RED, 'inactive')}")
    elif state == "failed":
        print(f"{_c(_C.RED, '●')} {SERVICE_NAME} — {_c(_C.RED, 'failed')}")
    else:
        print(f"{_c(_C.YELLOW, '●')} {SERVICE_NAME} — {_c(_C.YELLOW, state or 'unknown')}")

    env = parse_env()
    if env:
        host = env.get("HARNESS_HOST", "127.0.0.1")
        port = env.get("HARNESS_PORT", "8765")
        auth = (
            "basic"
            if env.get("HARNESS_AUTH_USER")
            else ("bearer" if env.get("HARNESS_TOKEN") else "none")
        )
        print(f"\n  Endpoint:  http://{host}:{port}/mcp")
        print(f"  Health:    http://{host}:{port}/health")
        print(f"  Auth:      {auth}")
    elif os.access(ENV_FILE, os.R_OK):
        print(f"\n  {_c(_C.DIM, '(config not readable, run with sudo for details)')}")
    else:
        print(f"\n  {_c(_C.DIM, '(run with sudo for full status)')}")

    if ngrok_service_active():
        url = ngrok_public_url()
        if url:
            print(f"  Public:    {_c(_C.CYAN, url + '/mcp')}")
        else:
            print(f"  Public:    {_c(_C.DIM, 'ngrok active, URL pending')}")
    elif Path(NGROK_SERVICE_FILE).exists():
        print(f"  Public:    {_c(_C.YELLOW, 'ngrok configured but not running')}")

    if args.verbose:
        print()
        run(f"systemctl status {SERVICE_NAME}", check=False)


def cmd_restart(args: argparse.Namespace) -> None:
    if not is_root():
        error("lhm restart must run as root (use sudo).")
        sys.exit(1)
    info("Restarting service ...")
    run(f"systemctl restart {SERVICE_NAME}")
    time.sleep(1)
    r = run(f"systemctl is-active {SERVICE_NAME}", capture=True, check=False)
    if r.stdout.strip() == "active":
        success("Service restarted.")
    else:
        error("Service failed to restart.")
        run(f"journalctl -u {SERVICE_NAME} --no-pager -n 20", check=False)


def cmd_logs(args: argparse.Namespace) -> None:
    unit = NGROK_SERVICE_NAME if args.ngrok else SERVICE_NAME
    cmd = f"journalctl -u {unit}"
    if args.follow:
        cmd += " -f"
    else:
        cmd += f" --no-pager -n {args.lines}"
    run(cmd, check=False)


def cmd_config(args: argparse.Namespace) -> None:
    if not Path(ENV_FILE).exists():
        error(f"No configuration found at {ENV_FILE}")
        info("Run 'lhm install' to create one.")
        sys.exit(1)

    if args.edit:
        if not is_root():
            error("lhm config --edit must run as root (use sudo).")
            sys.exit(1)
        editor = os.environ.get("EDITOR", "nano")
        run(f"{editor} {ENV_FILE}")
        return

    env = parse_env()
    print(f"\n{_c(_C.BOLD, f'Configuration ({ENV_FILE})')}:\n")
    for k, v in env.items():
        if "PASS" in k or "TOKEN" in k:
            v = _c(_C.DIM, "•" * min(len(v), 20)) if v else ""
        print(f"  {k}={v}")
    print()


def cmd_doctor(args: argparse.Namespace) -> None:
    print(f"\n{_c(_C.BOLD, 'Linux Harness — Doctor')}\n")

    checks: list[tuple[str, bool, str]] = []

    exe = find_executable()
    ok = Path(exe).exists()
    checks.append(("Binary installed", ok, f"{exe}" if ok else f"not found: {exe}"))

    ok = Path(ENV_FILE).exists()
    checks.append(("Config file", ok, ENV_FILE if ok else f"missing: {ENV_FILE}"))

    ok = Path(SERVICE_FILE).exists()
    checks.append(("Service file", ok, SERVICE_FILE if ok else f"missing: {SERVICE_FILE}"))

    r = run(f"systemctl is-active {SERVICE_NAME}", capture=True, check=False)
    ok = r.stdout.strip() == "active"
    checks.append(("Service running", ok, r.stdout.strip()))

    env = parse_env()
    host = env.get("HARNESS_HOST", "127.0.0.1")
    port = env.get("HARNESS_PORT", "8765")
    r = run(
        f"curl -s -o /dev/null -w '%{{http_code}}' --max-time {HEALTH_TIMEOUT} http://{host}:{port}/health",
        capture=True,
        check=False,
    )
    code = r.stdout.strip()
    ok = code == "200"
    checks.append(("Health endpoint", ok, f"HTTP {code}" if code else "unreachable"))

    ngrok_ok = ngrok_service_active()
    checks.append(("ngrok binary", ngrok_installed() is not None, "installed" if ngrok_installed() else "not found"))
    checks.append(("ngrok service", ngrok_ok, "active" if ngrok_ok else "inactive"))
    if ngrok_ok:
        url = ngrok_public_url()
        checks.append(("ngrok tunnel", url is not None, url or "URL not available yet"))

    all_ok = True
    for name, ok, detail in checks:
        mark = _c(_C.GREEN, "✓") if ok else _c(_C.RED, "✗")
        print(f"  {mark} {name}: {detail}")
        if not ok:
            all_ok = False

    print()
    if all_ok:
        success("All checks passed.")
    else:
        error("Some checks failed. Run 'lhm install' to fix.")
        sys.exit(1)


def cmd_url(args: argparse.Namespace) -> None:
    url = ngrok_public_url()
    if url:
        print(f"{url}/mcp")
    elif ngrok_service_active():
        error("ngrok is running but tunnel URL not available yet.")
        warn("Wait a few seconds and retry, or check: journalctl -u ngrok-harness -f")
        sys.exit(1)
    else:
        error("ngrok tunnel is not active.")
        warn("Run 'lhm install' and enable ngrok, or: sudo systemctl start ngrok-harness")
        sys.exit(1)


def cmd_version(args: argparse.Namespace) -> None:
    print(f"lhm {__version__}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lhm",
        description="Linux Harness Manager — install, configure, and manage the linux-harness MCP service.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""\
Commands:
  install     Interactive setup: configure + install systemd service
  uninstall   Stop and remove the service + optional config cleanup
  status      Show service status and endpoint info
  restart     Restart the service
  logs        View service logs (journalctl)
  config      Show or edit configuration
  doctor      Run health checks
  url         Print the public ngrok MCP endpoint
  version     Show version

Examples:
  sudo lhm install          # Full interactive setup
  lhm status                # Check if service is running
  lhm logs -f               # Follow logs
  lhm logs --ngrok -f       # Follow ngrok tunnel logs
  lhm url                   # Get public MCP endpoint
  sudo lhm config --edit    # Edit env file
  lhm doctor                # Diagnose issues
""",
    )
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("install", help="Interactive setup: configure + systemd service")
    sub.add_parser("uninstall", help="Stop and remove the service")

    status_p = sub.add_parser("status", help="Show service status")
    status_p.add_argument("-v", "--verbose", action="store_true", help="Show full systemctl status")

    sub.add_parser("restart", help="Restart the service")

    logs_p = sub.add_parser("logs", help="View service logs")
    logs_p.add_argument("-f", "--follow", action="store_true", help="Follow logs")
    logs_p.add_argument("-n", "--lines", type=int, default=50, help="Number of lines (default: 50)")
    logs_p.add_argument("--ngrok", action="store_true", help="Show ngrok tunnel logs instead")

    config_p = sub.add_parser("config", help="Show or edit configuration")
    config_p.add_argument("--edit", action="store_true", help="Edit config in $EDITOR")

    sub.add_parser("doctor", help="Run health checks")
    sub.add_parser("url", help="Print the public ngrok MCP endpoint")
    sub.add_parser("version", help="Show version")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    commands = {
        "install": cmd_install,
        "uninstall": cmd_uninstall,
        "status": cmd_status,
        "restart": cmd_restart,
        "logs": cmd_logs,
        "config": cmd_config,
        "doctor": cmd_doctor,
        "url": cmd_url,
        "version": cmd_version,
    }

    if not args.command:
        cmd_status(argparse.Namespace(verbose=False))
        return

    if args.command not in commands:
        error(f"Unknown command: {args.command}")
        parser.print_help()
        sys.exit(1)

    commands[args.command](args)


if __name__ == "__main__":
    main()
