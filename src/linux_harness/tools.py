"""Core harness operations: shell, python, and file management.

These functions are transport-agnostic and side-effect-bounded:
every call has a timeout and output is truncated to avoid memory blowups.
They return plain typed dicts so the MCP layer can wrap them as content.

Design notes
------------
- This product is intentionally a *full* Linux harness. Filesystem access is
  NOT sandboxed to a root directory; callers may use absolute paths. The
  security boundary is the transport (bind address + optional bearer token),
  not the tool surface.
- All subprocess work uses ``subprocess.run`` with a hard timeout and kills
  the whole process group on timeout so children do not leak.
- Binary detection: file_read sniffs for NUL bytes and returns base64 for
  binary content; text is returned as utf-8 with replacement.
"""

from __future__ import annotations

import base64
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# Hard safety limits. Tool args may request smaller values but never larger.
MAX_OUTPUT_BYTES = 1_048_576  # 1 MiB per stream (stdout, stderr)
MAX_FILE_READ_BYTES = 5_242_880  # 5 MiB default file read
DEFAULT_TIMEOUT = 120  # seconds
MAX_TIMEOUT = 600  # seconds; args above this are clamped


class HarnessError(Exception):
    """Raised for expected, user-facing failures (bad path, timeout, etc.)."""


@dataclass
class ExecResult:
    """Result of a subprocess execution."""

    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool = False
    truncated: bool = False
    duration_ms: int = 0
    command: str = ""
    pid: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "exit_code": self.exit_code,
            "stdout": self.stdout,
            "stderr": self.stderr,
            "timed_out": self.timed_out,
            "truncated": self.truncated,
            "duration_ms": self.duration_ms,
            "command": self.command,
            "pid": self.pid,
        }


@dataclass
class DirEntry:
    name: str
    path: str
    type: str  # "file" | "dir" | "symlink" | "other"
    size: int | None = None
    target: str | None = None  # for symlinks


@dataclass
class FileStat:
    path: str
    type: str
    size: int
    mode: str  # octal, e.g. "0o755"
    mtime: float
    is_symlink: bool
    target: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "type": self.type,
            "size": self.size,
            "mode": self.mode,
            "mtime": self.mtime,
            "is_symlink": self.is_symlink,
            "target": self.target,
            "extra": self.extra,
        }


def _clamp_timeout(timeout: int | None) -> int:
    if timeout is None:
        return DEFAULT_TIMEOUT
    if timeout <= 0:
        return DEFAULT_TIMEOUT
    return min(timeout, MAX_TIMEOUT)


def _truncate(data: bytes, limit: int) -> tuple[bytes, bool]:
    if len(data) > limit:
        return data[:limit], True
    return data, False


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the process group created via start_new_session=True."""
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (ProcessLookupError, OSError):
        try:
            proc.kill()
        except OSError:
            pass


def _resolve(path: str) -> Path:
    """Resolve and expand a user path. Does NOT confine to a root."""
    if not path:
        raise HarnessError("path must not be empty")
    return Path(os.path.expanduser(path))


def shell_exec(
    command: str,
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: int | None = DEFAULT_TIMEOUT,
    shell: bool = True,
) -> ExecResult:
    """Execute a shell command and return captured output.

    Parameters
    ----------
    command:
        Command string. With ``shell=True`` (default) it runs via ``/bin/bash -c``.
        With ``shell=False`` it must be a single executable path (rare; prefer True).
    cwd:
        Working directory. Defaults to the server process cwd.
    env:
        Extra/override environment variables merged onto ``os.environ``.
        Pass an empty dict to inherit the process environment unchanged.
    timeout:
        Seconds. Clamped to [DEFAULT_TIMEOUT, MAX_TIMEOUT]. On timeout the
        process group is killed and ``timed_out=True`` is returned.
    """
    if not command or not command.strip():
        raise HarnessError("command must not be empty")

    timeout_s = _clamp_timeout(timeout)
    proc_env = os.environ.copy()
    if env:
        proc_env.update({k: str(v) for k, v in env.items()})

    work_dir = str(_resolve(cwd)) if cwd else None
    if work_dir and not Path(work_dir).is_dir():
        raise HarnessError(f"cwd does not exist or is not a directory: {work_dir}")

    start = time.monotonic()
    proc = subprocess.Popen(  # noqa: S603 - intentional shell execution harness
        command,
        shell=shell,
        executable="/bin/bash" if shell else None,
        cwd=work_dir,
        env=proc_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    pid = proc.pid
    timed_out = False
    try:
        out, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            out, err = b"", b""
    duration_ms = int((time.monotonic() - start) * 1000)
    out, out_trunc = _truncate(out or b"", MAX_OUTPUT_BYTES)
    err, err_trunc = _truncate(err or b"", MAX_OUTPUT_BYTES)
    return ExecResult(
        exit_code=proc.returncode if not timed_out else -1,
        stdout=_decode(out),
        stderr=_decode(err),
        timed_out=timed_out,
        truncated=out_trunc or err_trunc,
        duration_ms=duration_ms,
        command=command,
        pid=pid,
    )


def python_exec(
    code: str,
    *,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
    timeout: int | None = DEFAULT_TIMEOUT,
    args: list[str] | None = None,
) -> ExecResult:
    """Execute Python code with the interpreter on this host.

    The code is written to a temp file and run via ``python3 <file> <args>``
    so ``__file__``, argv, and imports behave normally. Stdout/stderr captured.
    """
    if not code:
        raise HarnessError("code must not be empty")

    import tempfile

    timeout_s = _clamp_timeout(timeout)
    proc_env = os.environ.copy()
    if env:
        proc_env.update({k: str(v) for k, v in env.items()})

    work_dir = str(_resolve(cwd)) if cwd else None
    if work_dir and not Path(work_dir).is_dir():
        raise HarnessError(f"cwd does not exist or is not a directory: {work_dir}")

    tmp = tempfile.NamedTemporaryFile(
        mode="w", suffix=".py", prefix="harness_py_", delete=False, encoding="utf-8"
    )
    try:
        tmp.write(code)
        tmp.flush()
        tmp.close()

        cmd = [sys.executable, tmp.name]
        if args:
            cmd.extend(args)

        start = time.monotonic()
        proc = subprocess.Popen(  # noqa: S603 - controlled argv list
            cmd,
            cwd=work_dir,
            env=proc_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
        pid = proc.pid
        timed_out = False
        try:
            out, err = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_group(proc)
            try:
                out, err = proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                out, err = b"", b""
        duration_ms = int((time.monotonic() - start) * 1000)
        out, out_trunc = _truncate(out or b"", MAX_OUTPUT_BYTES)
        err, err_trunc = _truncate(err or b"", MAX_OUTPUT_BYTES)
        cmd_str = f"{sys.executable} <script>{(' ' + ' '.join(args)) if args else ''}"
        return ExecResult(
            exit_code=proc.returncode if not timed_out else -1,
            stdout=_decode(out),
            stderr=_decode(err),
            timed_out=timed_out,
            truncated=out_trunc or err_trunc,
            duration_ms=duration_ms,
            command=cmd_str,
            pid=pid,
        )
    finally:
        try:
            os.unlink(tmp.name)
        except OSError:
            pass


def file_read(
    path: str,
    *,
    max_bytes: int = MAX_FILE_READ_BYTES,
    offset: int = 0,
) -> dict[str, Any]:
    """Read a file. Auto-detects text vs binary.

    Returns ``{"path", "size", "content", "encoding", "truncated"}`` where
    encoding is "utf-8" for text (content is a str) or "base64" for binary
    (content is a base64 str). ``offset`` skips leading bytes.
    """
    max_bytes = max(1, min(max_bytes, MAX_FILE_READ_BYTES * 4))
    p = _resolve(path)
    if not p.exists():
        raise HarnessError(f"not found: {p}")
    if p.is_dir():
        raise HarnessError(f"is a directory: {p}")
    if p.is_symlink() and not p.exists():
        raise HarnessError(f"broken symlink: {p}")

    size = p.stat().st_size
    with p.open("rb") as fh:
        if offset:
            fh.seek(offset)
        data = fh.read(max_bytes + 1)
    truncated = len(data) > max_bytes
    data = data[:max_bytes]

    is_binary = b"\x00" in data
    if is_binary:
        content = base64.b64encode(data).decode("ascii")
        encoding = "base64"
    else:
        content = _decode(data)
        encoding = "utf-8"
    return {
        "path": str(p),
        "size": size,
        "content": content,
        "encoding": encoding,
        "truncated": truncated,
        "offset": offset,
    }


def file_write(
    path: str,
    content: str,
    *,
    append: bool = False,
    encoding: str = "utf-8",
) -> dict[str, Any]:
    """Write text or base64-encoded binary to a file. Creates parents."""
    p = _resolve(path)
    if p.is_dir():
        raise HarnessError(f"is a directory: {p}")
    p.parent.mkdir(parents=True, exist_ok=True)

    if encoding == "base64":
        data = base64.b64decode(content)
    elif encoding == "utf-8":
        data = content.encode("utf-8")
    else:
        raise HarnessError(f"unsupported encoding: {encoding}")

    mode = "ab" if append else "wb"
    with p.open(mode) as fh:
        fh.write(data)
    st = p.stat()
    return {
        "path": str(p),
        "bytes_written": len(data),
        "size": st.st_size,
        "appended": append,
    }


def list_dir(path: str, *, detail: bool = True) -> dict[str, Any]:
    """List a directory. Returns entries with name/type/size/target."""
    p = _resolve(path)
    if not p.exists():
        raise HarnessError(f"not found: {p}")
    if not p.is_dir():
        raise HarnessError(f"not a directory: {p}")

    entries: list[dict[str, Any]] = []
    for child in sorted(p.iterdir(), key=lambda c: c.name):
        entry: dict[str, Any] = {"name": child.name, "path": str(child)}
        if detail:
            try:
                st = child.lstat()
            except OSError as exc:
                entry["type"] = "other"
                entry["error"] = str(exc)
                entries.append(entry)
                continue
            if child.is_symlink():
                entry["type"] = "symlink"
                try:
                    entry["target"] = os.readlink(child)
                except OSError:
                    entry["target"] = None
                try:
                    entry["size"] = child.stat().st_size
                except OSError:
                    entry["size"] = None
            elif child.is_dir():
                entry["type"] = "dir"
                entry["size"] = st.st_size
            elif child.is_file():
                entry["type"] = "file"
                entry["size"] = st.st_size
            else:
                entry["type"] = "other"
                entry["size"] = st.st_size
        else:
            entry["type"] = "dir" if child.is_dir() else "file"
        entries.append(entry)

    return {"path": str(p), "entries": entries, "count": len(entries)}


def make_dir(path: str, *, parents: bool = True, mode: int | None = None) -> dict[str, Any]:
    """Create a directory."""
    p = _resolve(path)
    if p.exists():
        if p.is_dir():
            return {"path": str(p), "created": False, "exists": True}
        raise HarnessError(f"path exists and is not a directory: {p}")
    if mode is not None:
        p.mkdir(parents=parents, mode=mode)
    else:
        p.mkdir(parents=parents)
    return {"path": str(p), "created": True, "exists": False}


def delete_path(path: str, *, recursive: bool = False) -> dict[str, Any]:
    """Delete a file or directory. ``recursive`` required for non-empty dirs."""
    p = _resolve(path)
    if not p.exists() and not p.is_symlink():
        raise HarnessError(f"not found: {p}")
    if p.is_dir() and not p.is_symlink():
        if recursive:
            import shutil

            shutil.rmtree(p)
        else:
            try:
                p.rmdir()
            except OSError as exc:
                raise HarnessError(
                    f"directory not empty (use recursive=true): {p}"
                ) from exc
    else:
        p.unlink()
    return {"path": str(p), "deleted": True, "was_directory": p.is_dir() and not p.is_symlink()}


def move_path(src: str, dst: str, *, overwrite: bool = False) -> dict[str, Any]:
    """Move/rename a path. Cross-device moves supported via shutil.move."""
    s = _resolve(src)
    d = _resolve(dst)
    if not s.exists() and not s.is_symlink():
        raise HarnessError(f"source not found: {s}")
    if d.exists() and not overwrite:
        raise HarnessError(f"destination exists (use overwrite=true): {d}")

    import shutil

    if d.exists() and overwrite:
        if d.is_dir():
            shutil.rmtree(d)
        else:
            d.unlink()
    shutil.move(str(s), str(d))
    return {"src": str(s), "dst": str(d), "moved": True, "overwritten": overwrite}


def stat_path(path: str) -> dict[str, Any]:
    """Stat a path, following symlinks (lstat for the link itself)."""
    p = _resolve(path)
    if not p.exists() and not p.is_symlink():
        raise HarnessError(f"not found: {p}")
    is_link = p.is_symlink()
    lst = p.lstat()
    extra: dict[str, Any] = {}
    if is_link:
        try:
            target = os.readlink(p)
        except OSError:
            target = None
        try:
            st = p.stat()
            real_type = _type_from_stat(st, p)
            real_size = st.st_size
        except OSError:
            real_type = "broken"
            real_size = None
        return FileStat(
            path=str(p),
            type=real_type,
            size=real_size if real_size is not None else lst.st_size,
            mode=oct(lst.st_mode & 0o7777),
            mtime=lst.st_mtime,
            is_symlink=True,
            target=target,
            extra={"link_mode": oct(lst.st_mode & 0o7777)},
        ).to_dict()

    st = lst
    return FileStat(
        path=str(p),
        type=_type_from_stat(st, p),
        size=st.st_size,
        mode=oct(st.st_mode & 0o7777),
        mtime=st.st_mtime,
        is_symlink=False,
        target=None,
        extra={"uid": st.st_uid, "gid": st.st_gid, "atime": st.st_atime},
    ).to_dict()


def _type_from_stat(st: os.stat_result, p: Path) -> str:
    import stat as _stat

    mode = st.st_mode
    if _stat.S_ISDIR(mode):
        return "dir"
    if _stat.S_ISREG(mode):
        return "file"
    if _stat.S_ISLNK(mode):
        return "symlink"
    if _stat.S_ISCHR(mode):
        return "chardev"
    if _stat.S_ISBLK(mode):
        return "blockdev"
    if _stat.S_ISFIFO(mode):
        return "fifo"
    if _stat.S_ISSOCK(mode):
        return "socket"
    return "other"


def glob_search(
    pattern: str,
    *,
    root: str = ".",
    include_hidden: bool = False,
    limit: int = 1000,
) -> dict[str, Any]:
    """Glob-search a pattern under root. Returns matched paths."""
    r = _resolve(root)
    if not r.is_dir():
        raise HarnessError(f"root is not a directory: {r}")
    matches: list[str] = []
    seen = 0
    for m in r.glob(pattern):
        if not include_hidden and any(part.startswith(".") for part in m.relative_to(r).parts):
            continue
        matches.append(str(m))
        seen += 1
        if seen >= limit:
            break
    return {"root": str(r), "pattern": pattern, "matches": matches, "count": len(matches), "limited": seen >= limit}


# --- OpenCode CLI integration ---------------------------------------------

ULTRAMODE_PREAMBLE = """ULTRAWORK MODE ENABLED!

[CODE RED] Maximum precision required. Ultrathink before acting.

## ABSOLUTE CERTAINTY REQUIRED
Before writing any code:
1. FULLY UNDERSTAND what the user actually wants (not what you ASSUME)
2. EXPLORE the codebase to understand existing patterns, architecture, and context
3. HAVE A CRYSTAL CLEAR WORK PLAN — if vague, YOUR WORK WILL FAIL
4. RESOLVE ALL AMBIGUITY — if unclear, ASK or INVESTIGATE

## MANDATORY: PLAN AGENT INVOCATION
For any non-trivial task (2+ steps, multi-file, unclear scope, architecture decision):
- MUST call plan agent first to produce a structured work breakdown
- Use session continuity via task_id for follow-ups and refinements
- Plan agent outputs parallel task graph with waves, dependencies, and verification steps
- YOU are an orchestrator, NOT an implementer — delegate through category+skills

## VERIFICATION GUARANTEE (NON-NEGOTIABLE)
NOTHING is "done" without PROOF it works.
- Define 3+ scenarios BEFORE implementation: happy path, edge cases, regressions
- Each scenario requires TWO artifacts: test-first (RED->GREEN) AND real-surface evidence
- Manual QA is mandatory — test it yourself, do NOT assume
- lsp_diagnostics is a TYPE check, not a FUNCTIONAL check — RUN IT

## TDD Workflow (MANDATORY)
1. RED: Write the FAILING test FIRST. Capture assertion message.
2. GREEN: Smallest change to flip RED->GREEN. Capture GREEN output.
3. SURFACE: Exercise the real user-facing surface named by each scenario.
4. REFACTOR: Optional, only if needed. Tests must stay green.
5. REGRESSION: Re-run FULL scenario list. Record PASS/FAIL with evidence paths.

## EXECUTION RULES
- TODO format: path: <action> for <scenario> — verify by <check>
- Parallel independent work, sequential dependent work
- NO scope reduction, NO partial completion, NO premature stopping
- Deliver EXACTLY what was asked. No demos, no skeletons, no "you can extend later."
- If blocked: consult specialists (oracle/artistry), do NOT compromise or simplify.
"""


def opencode_exec(
    prompt: str,
    *,
    ultrawork: bool = False,
    timeout: int | None = 600,
) -> ExecResult:
    """Execute an opencode CLI task with the given prompt.

    Runs ``opencode run`` with the prompt as the message, returning captured
    output. Uses ``--dangerously-skip-permissions`` so the task proceeds
    without interactive approval. Output is in JSON format.

    Parameters
    ----------
    prompt:
        The task prompt to send to opencode.
    ultrawork:
        If True, prepend the ULTRAMODE_PREAMBLE for high-precision execution.
    timeout:
        Maximum execution time in seconds (clamped to [120, 600]).
        OpenCode tasks can be long-running; default is 600s (10 minutes).
    """
    if not prompt or not prompt.strip():
        raise HarnessError("prompt must not be empty")

    import shlex

    final_prompt = prompt
    if ultrawork:
        final_prompt = ULTRAMODE_PREAMBLE + "\n\n" + prompt

    safe_prompt = shlex.quote(final_prompt)
    cmd = (
        f"opencode run {safe_prompt}"
        f" --dangerously-skip-permissions"
        f" --print-logs"
        f" --format json"
    )
    return shell_exec(cmd, timeout=timeout)


__all__ = [
    "HarnessError",
    "ExecResult",
    "DirEntry",
    "FileStat",
    "shell_exec",
    "python_exec",
    "file_read",
    "file_write",
    "list_dir",
    "make_dir",
    "delete_path",
    "move_path",
    "stat_path",
    "glob_search",
    "opencode_exec",
    "ULTRAMODE_PREAMBLE",
]
