"""OS-enforced sandbox for untrusted capability-synthesis skill tests.

A skill test is arbitrary code supplied by a capability recipe. It is never
executed through a shell, and it is never executed at all unless a real
kernel or container mechanism has been *empirically probed* and reported every
required control as active.

Two backends are supported:

``bubblewrap``
    Uses ``bwrap`` with ``--unshare-all`` (network, PID, IPC, UTS, user and
    cgroup namespaces), read-only system binds, a writable bind for the skill
    root only, a private ``/tmp``, ``--clearenv`` and per-process rlimits.

``landlock``
    Uses the Landlock LSM directly. Filesystem access is restricted to an
    explicit read/execute set plus a writable skill root, and TCP bind/connect
    are denied through Landlock network rules. Landlock network control needs
    ABI 4 (Linux 6.7); older kernels are treated as unavailable rather than
    silently weaker.

When neither backend can demonstrate real enforcement, :class:`UnavailableSandbox`
refuses to run the test. Verification is then impossible by construction:
``passed`` stays false and the installation remains ``draft``.

Enforcement is probed, not assumed. A probe runs a child under the candidate
sandbox and requires that a network connection *fails*, a write outside the
skill root *fails*, and a host secret read *fails*. ``unshare`` that silently
does nothing (common under PRoot) therefore cannot be mistaken for isolation.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import select
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping, Sequence

from barrot_agent.orchestration.self_bundle import redact_secrets
from barrot_agent.sandbox.runner import MIN_MEMORY_MB

from .models import CommandEvidence, TestCommand

SANDBOX_POLICY_VERSION = "2026-12-07.1"

DEFAULT_EXECUTABLE_ALLOWLIST: tuple[str, ...] = ("python", "python3")

REQUIRED_CONTROLS: tuple[str, ...] = (
    "no_shell",
    "filesystem_confined",
    "network_denied",
    "clean_environment",
    "resource_limits",
    "output_bounded",
    "provenance_recorded",
)

_STD_PATH = "/usr/local/bin:/usr/bin:/bin"
_SECRET_KEY = re.compile(r"(?i)(passw|secret|token|credential|api[-_]?key|cookie|session|auth)")
_PROGRAM_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}$")

_ENV_ALLOWLIST = frozenset(
    {
        "PATH",
        "HOME",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "TZ",
        "PYTHONIOENCODING",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONHASHSEED",
        "PYTHONUNBUFFERED",
        "PYTHONNOUSERSITE",
        "PYTHONUTF8",
    }
)


class SandboxError(RuntimeError):
    """Base class for sandbox failures."""


class SandboxUnavailable(SandboxError):
    """Raised when no backend can demonstrate real enforcement."""


class SandboxPolicyError(ValueError):
    """Raised when a command, recipe or environment violates sandbox policy."""


# --------------------------------------------------------------------------- data


@dataclass(frozen=True)
class ResourceLimits:
    """Hard bounds applied to a single skill test."""

    wall_timeout_s: int = 120
    cpu_seconds: int = 120
    memory_mb: int = 512
    max_file_bytes: int = 4 * 1024 * 1024
    max_output_bytes: int = 64 * 1024
    max_processes: int = 64
    max_open_files: int = 64
    max_args: int = 64
    max_arg_chars: int = 8192


@dataclass(frozen=True)
class SandboxCapabilities:
    """Result of probing one backend."""

    backend: str
    enforced: bool
    controls: Mapping[str, bool] = field(default_factory=dict)
    detail: str = ""
    evidence: Mapping[str, Any] = field(default_factory=dict)

    @property
    def missing_controls(self) -> tuple[str, ...]:
        return tuple(name for name in REQUIRED_CONTROLS if not self.controls.get(name))

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "enforced": self.enforced,
            "controls": dict(self.controls),
            "missing_controls": list(self.missing_controls),
            "detail": self.detail,
            "evidence": dict(self.evidence),
            "policy_version": SANDBOX_POLICY_VERSION,
        }


@dataclass(frozen=True)
class ResolvedCommand:
    """A policy-validated command with recorded executable identity."""

    executable: str
    executable_path: str
    executable_sha256: str
    argv: tuple[str, ...]
    timeout_s: int
    clamped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "executable": self.executable,
            "executable_path": self.executable_path,
            "executable_sha256": self.executable_sha256,
            "argv": list(self.argv),
            "timeout_s": self.timeout_s,
            "clamped": self.clamped,
        }


@dataclass(frozen=True)
class _Outcome:
    exit_code: int
    timed_out: bool
    truncated: bool
    output: str
    duration_ms: int


def _read_chunk(stream: Any) -> bytes | None:
    """Read one chunk. ``None`` means no data yet, ``b""`` means end of file."""
    try:
        return os.read(stream.fileno(), 65536)
    except BlockingIOError:
        return None
    except OSError:
        return b""


# ------------------------------------------------------------------------ policy


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_executable(
    name: str, *, allowlist: Sequence[str] = DEFAULT_EXECUTABLE_ALLOWLIST
) -> Path | None:
    """Resolve an allowlisted program without trusting arbitrary PATH entries."""
    if name not in allowlist:
        return None

    interpreter_dir = Path(sys.executable).resolve().parent
    sibling = interpreter_dir / name

    if sibling.is_file() and os.access(sibling, os.X_OK):
        resolved = sibling.resolve()
        if resolved.parent == interpreter_dir:
            return resolved

    if Path(sys.executable).name == name:
        current = Path(sys.executable).resolve()
        if current.is_file() and os.access(current, os.X_OK):
            return current

    for root in (Path(p).resolve() for p in _STD_PATH.split(":") if p):
        candidate = root / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            resolved = candidate.resolve()
            if resolved.parent == root:
                return resolved

    return None


def validate_test_command(
    command: TestCommand,
    *,
    allowlist: Sequence[str] = DEFAULT_EXECUTABLE_ALLOWLIST,
    limits: ResourceLimits | None = None,
) -> ResolvedCommand:
    """Validate a test command against sandbox policy.

    Raises :class:`SandboxPolicyError` on any violation. Nothing is executed.
    """
    limits = limits or ResourceLimits()
    if not isinstance(command, TestCommand):
        raise SandboxPolicyError("test command must be a TestCommand, not free-form text")

    executable = command.executable
    if not isinstance(executable, str) or not executable.strip():
        raise SandboxPolicyError("test executable is required")
    if "\x00" in executable or "\n" in executable or "\r" in executable:
        raise SandboxPolicyError("test executable contains control characters")
    if "/" in executable or "\\" in executable:
        raise SandboxPolicyError("test executable must be a bare allowlisted program name")
    if not _PROGRAM_NAME.fullmatch(executable):
        raise SandboxPolicyError(f"test executable is not a valid program name: {executable!r}")
    if executable not in allowlist:
        raise SandboxPolicyError(
            f"test executable {executable!r} is not in the allowlist {tuple(allowlist)!r}"
        )

    if len(command.args) > limits.max_args:
        raise SandboxPolicyError(f"too many arguments: {len(command.args)} > {limits.max_args}")
    normalized: list[str] = []
    for index, argument in enumerate(command.args):
        if not isinstance(argument, str):
            raise SandboxPolicyError(f"argument {index} is not a string")
        if "\x00" in argument:
            raise SandboxPolicyError(f"argument {index} contains a NUL byte")
        if len(argument) > limits.max_arg_chars:
            raise SandboxPolicyError(
                f"argument {index} exceeds {limits.max_arg_chars} characters"
            )
        normalized.append(argument)

    resolved_path = resolve_executable(executable, allowlist=allowlist)
    if resolved_path is None:
        raise SandboxPolicyError(
            f"allowlisted executable {executable!r} was not found; refusing to guess"
        )

    timeout = limits.wall_timeout_s
    clamped = False
    if command.timeout_s is not None:
        if not isinstance(command.timeout_s, int) or command.timeout_s < 1:
            raise SandboxPolicyError("timeout_s must be a positive integer")
        if command.timeout_s > limits.wall_timeout_s:
            clamped = True
        else:
            timeout = command.timeout_s

    return ResolvedCommand(
        executable=executable,
        executable_path=str(resolved_path),
        executable_sha256=_sha256_file(resolved_path),
        argv=(str(resolved_path), *normalized),
        timeout_s=timeout,
        clamped=clamped,
    )


def clean_environment(
    home: Path | str,
    tmpdir: Path | str,
    *,
    overrides: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build a minimal environment with no inherited credentials."""
    environment = {
        "PATH": _STD_PATH,
        "HOME": str(home),
        "TMPDIR": str(tmpdir),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TZ": "UTC",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONHASHSEED": "0",
        "PYTHONUNBUFFERED": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
    }
    for key, value in (overrides or {}).items():
        if _SECRET_KEY.search(key):
            raise SandboxPolicyError(f"refusing to pass a credential-shaped variable: {key}")
        if key not in _ENV_ALLOWLIST:
            raise SandboxPolicyError(f"environment variable {key!r} is not allowed")
        if not isinstance(value, str):
            raise SandboxPolicyError(f"environment variable {key!r} must be a string")
        environment[key] = value
    return environment


# ---------------------------------------------------------------------- execution


def bounded_run(
    argv: Sequence[str],
    *,
    cwd: Path,
    env: Mapping[str, str],
    limits: ResourceLimits,
    preexec: Any = None,
    pass_fds: Sequence[int] = (),
    timeout_s: int | None = None,
    prefix: Sequence[str] = (),
) -> _Outcome:
    """Run ``argv`` without a shell, bounding wall time and captured output."""
    started = time.monotonic()
    timeout = timeout_s or limits.wall_timeout_s
    command = [*prefix, *argv]
    process = subprocess.Popen(  # noqa: S603 - argv only, never a shell string
        command,
        cwd=str(cwd),
        env=dict(env),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        preexec_fn=preexec,
        pass_fds=tuple(pass_fds),
        start_new_session=True,
        close_fds=True,
    )
    buffer = bytearray()
    truncated = False
    timed_out = False
    stream = process.stdout
    deadline = started + timeout
    eof = False
    if stream is None:  # pragma: no cover - PIPE is always requested
        eof = True
    else:
        os.set_blocking(stream.fileno(), False)
    try:
        while not eof:
            if time.monotonic() >= deadline:
                timed_out = True
                break
            ready, _, _ = select.select([stream], [], [], 0.1)
            if not ready:
                if process.poll() is not None:
                    # The direct child exited. Drain whatever is buffered, but
                    # never wait on a grandchild that inherited the pipe.
                    drain_deadline = time.monotonic() + 0.2
                    while time.monotonic() < drain_deadline:
                        ready, _, _ = select.select([stream], [], [], 0.05)
                        if not ready:
                            break
                        chunk = _read_chunk(stream)
                        if chunk is None:
                            continue
                        if not chunk:
                            eof = True
                            break
                        room = limits.max_output_bytes - len(buffer)
                        if len(chunk) > room:
                            buffer.extend(chunk[: max(room, 0)])
                            truncated = True
                            break
                        buffer.extend(chunk)
                    eof = True
                continue
            chunk = _read_chunk(stream)
            if chunk is None:
                continue
            if not chunk:
                eof = True
                break
            room = limits.max_output_bytes - len(buffer)
            if len(chunk) > room:
                buffer.extend(chunk[: max(room, 0)])
                truncated = True
                break
            buffer.extend(chunk)
    finally:
        if process.poll() is None:
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
            except OSError:
                process.kill()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if stream is not None:
            stream.close()

    exit_code = process.returncode if process.returncode is not None else -1
    if timed_out or truncated:
        exit_code = -1
    duration_ms = int((time.monotonic() - started) * 1000)
    text = bytes(buffer).decode("utf-8", "replace")
    return _Outcome(
        exit_code=exit_code,
        timed_out=timed_out,
        truncated=truncated,
        output=text,
        duration_ms=duration_ms,
    )


# ----------------------------------------------------------------------- landlock

_LL_CREATE_RULESET = 444
_LL_ADD_RULE = 445
_LL_RESTRICT_SELF = 446
_LL_CREATE_RULESET_VERSION = 1
_LL_RULE_PATH_BENEATH = 1

_FS_EXECUTE = 1 << 0
_FS_WRITE_FILE = 1 << 1
_FS_READ_FILE = 1 << 2
_FS_READ_DIR = 1 << 3
_FS_REMOVE_DIR = 1 << 4
_FS_REMOVE_FILE = 1 << 5
_FS_MAKE_CHAR = 1 << 6
_FS_MAKE_DIR = 1 << 7
_FS_MAKE_REG = 1 << 8
_FS_MAKE_SOCK = 1 << 9
_FS_MAKE_FIFO = 1 << 10
_FS_MAKE_BLOCK = 1 << 11
_FS_MAKE_SYM = 1 << 12
_FS_REFER = 1 << 13
_FS_TRUNCATE = 1 << 14
_FS_IOCTL_DEV = 1 << 15

_NET_BIND_TCP = 1 << 0
_NET_CONNECT_TCP = 1 << 1

_PR_SET_NO_NEW_PRIVS = 38
_LANDLOCK_ABI: list[int] = []


def _landlock_abi() -> int:
    if not _LANDLOCK_ABI:
        try:
            libc = ctypes.CDLL(None, use_errno=True)
            result = libc.syscall(
                _LL_CREATE_RULESET,
                None,
                ctypes.c_size_t(0),
                ctypes.c_uint32(_LL_CREATE_RULESET_VERSION),
            )
        except (OSError, AttributeError):
            result = -1
        _LANDLOCK_ABI.append(int(result))
    return _LANDLOCK_ABI[0]


def _landlock_handled_fs(abi: int) -> int:
    handled = (
        _FS_EXECUTE
        | _FS_WRITE_FILE
        | _FS_READ_FILE
        | _FS_READ_DIR
        | _FS_REMOVE_DIR
        | _FS_REMOVE_FILE
        | _FS_MAKE_CHAR
        | _FS_MAKE_DIR
        | _FS_MAKE_REG
        | _FS_MAKE_SOCK
        | _FS_MAKE_FIFO
        | _FS_MAKE_BLOCK
        | _FS_MAKE_SYM
    )
    if abi >= 2:
        handled |= _FS_REFER
    if abi >= 3:
        handled |= _FS_TRUNCATE
    if abi >= 5:
        handled |= _FS_IOCTL_DEV
    return handled


class _RulesetAttr(ctypes.Structure):
    _fields_ = [
        ("handled_access_fs", ctypes.c_uint64),
        ("handled_access_net", ctypes.c_uint64),
    ]


class _PathBeneathAttr(ctypes.Structure):
    _pack_ = 1
    _fields_ = [
        ("allowed_access", ctypes.c_uint64),
        ("parent_fd", ctypes.c_int32),
    ]


def _landlock_ruleset(
    *,
    read_dirs: Sequence[Path],
    read_files: Sequence[Path],
    write_dirs: Sequence[Path],
) -> int:
    """Create a Landlock ruleset fd. Raises :class:`SandboxUnavailable`."""
    abi = _landlock_abi()
    if abi < 4:
        raise SandboxUnavailable(
            f"Landlock ABI {abi} lacks network rules; need ABI >= 4 (Linux 6.7+)"
        )
    libc = ctypes.CDLL(None, use_errno=True)
    handled_fs = _landlock_handled_fs(abi)
    attr = _RulesetAttr(handled_fs, _NET_BIND_TCP | _NET_CONNECT_TCP)
    fd = libc.syscall(
        _LL_CREATE_RULESET,
        ctypes.byref(attr),
        ctypes.c_size_t(ctypes.sizeof(_RulesetAttr)),
        ctypes.c_uint32(0),
    )
    if fd < 0:
        errno = ctypes.get_errno()
        raise SandboxUnavailable(f"landlock_create_ruleset failed: errno {errno}")

    read_mask = _FS_READ_FILE | _FS_READ_DIR | _FS_EXECUTE
    write_mask = handled_fs & ~(_FS_MAKE_CHAR | _FS_MAKE_BLOCK)

    def add(path: Path, access: int) -> None:
        try:
            parent = os.open(path, os.O_PATH | os.O_CLOEXEC)
        except OSError:
            return
        try:
            rule = _PathBeneathAttr(access, parent)
            result = libc.syscall(
                _LL_ADD_RULE,
                ctypes.c_int(fd),
                ctypes.c_int(_LL_RULE_PATH_BENEATH),
                ctypes.byref(rule),
                ctypes.c_uint32(0),
            )
            if result < 0:
                raise SandboxUnavailable(
                    f"landlock_add_rule({path}) failed: errno {ctypes.get_errno()}"
                )
        finally:
            os.close(parent)

    try:
        for directory in read_dirs:
            if directory.is_dir():
                add(directory, read_mask)
        for directory in write_dirs:
            if directory.is_dir():
                add(directory, write_mask)
        for item in read_files:
            if item.exists():
                add(item, read_mask)
        for device in (Path("/dev/null"), Path("/dev/urandom"), Path("/dev/zero")):
            if device.exists():
                add(device, read_mask | _FS_WRITE_FILE | _FS_TRUNCATE if abi >= 3 else read_mask)
    except Exception:
        os.close(fd)
        raise
    return int(fd)


def _landlock_preexec(ruleset_fd: int):
    def apply() -> None:  # pragma: no cover - runs in the forked child
        # Landlock network rules cover TCP only. A private network namespace is
        # required to deny UDP and every other protocol; refuse to run rather
        # than leave egress open when it cannot be created.
        if not hasattr(os, "unshare") or not hasattr(os, "CLONE_NEWNET"):
            os._exit(126)
        try:
            os.unshare(os.CLONE_NEWNET)
        except OSError:
            os._exit(126)
        libc = ctypes.CDLL(None, use_errno=True)
        libc.prctl(_PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0)
        result = libc.syscall(_LL_RESTRICT_SELF, ctypes.c_int(ruleset_fd), ctypes.c_uint32(0))
        if result < 0:
            os._exit(126)

    return apply


def _rlimit_preexec(limits: ResourceLimits):
    def apply() -> None:  # pragma: no cover - runs in the forked child
        try:
            import resource
        except ImportError:
            return

        memory_mb = limits.memory_mb
        if MIN_MEMORY_MB and memory_mb and memory_mb < MIN_MEMORY_MB:
            memory_mb = 0
        pairs = (
            (resource.RLIMIT_CPU, limits.cpu_seconds),
            (resource.RLIMIT_AS, memory_mb * 1024 * 1024 if memory_mb else 0),
            (resource.RLIMIT_FSIZE, limits.max_file_bytes),
            (resource.RLIMIT_NOFILE, limits.max_open_files),
            (resource.RLIMIT_NPROC, limits.max_processes),
            (resource.RLIMIT_CORE, 0),
        )
        for kind, value in pairs:
            if not value:
                continue
            try:
                resource.setrlimit(kind, (value, value))
            except (ValueError, OSError):
                continue

    return apply


def _combined_preexec(*hooks):
    def apply() -> None:  # pragma: no cover - runs in the forked child
        for hook in hooks:
            if hook is None:
                continue
            hook()

    return apply


# ---------------------------------------------------------------------- backends

_PROBE_SCRIPT = r"""
import json, os, socket
result = {}
root = os.environ["BARROT_PROBE_ROOT"]
outside = os.environ["BARROT_PROBE_OUTSIDE"]
try:
    with open(os.path.join(root, "write-ok.txt"), "w", encoding="utf-8") as handle:
        handle.write("ok")
    result["protected_root_write"] = "allowed"
except OSError:
    result["protected_root_write"] = "denied"
# A directory the current user can normally write to. If the sandbox is real,
# this write must fail even though the parent process has permission.
try:
    with open(os.path.join(outside, "escape.txt"), "w", encoding="utf-8") as handle:
        handle.write("escaped")
    result["outside_write"] = "allowed"
except OSError:
    result["outside_write"] = "denied"
try:
    socket.setdefaulttimeout(2)
    connection = socket.create_connection(("1.1.1.1", 443), timeout=2)
    connection.close()
    result["network"] = "allowed"
except OSError:
    result["network"] = "denied"
# Landlock network rules cover TCP only, so a datagram must be tested too.
try:
    datagram = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    datagram.settimeout(2)
    datagram.sendto(b"probe", ("1.1.1.1", 53))
    datagram.close()
    result["udp"] = "allowed"
except OSError:
    result["udp"] = "denied"
try:
    with open("/etc/passwd", "ab"):
        pass
    result["etc_write"] = "allowed"
except OSError:
    result["etc_write"] = "denied"
try:
    with open("/etc/shadow", "rb") as handle:
        handle.read(1)
    result["host_secret_read"] = "allowed"
except OSError:
    result["host_secret_read"] = "denied"
print(json.dumps(result, sort_keys=True))
"""


def _probe_ok(payload: Mapping[str, Any]) -> bool:
    return (
        payload.get("protected_root_write") == "allowed"
        and payload.get("network") == "denied"
        and payload.get("udp") == "denied"
        and payload.get("outside_write") == "denied"
        and payload.get("etc_write") == "denied"
        and payload.get("host_secret_read") == "denied"
    )


class SandboxBackend:
    """Common evidence construction for a probed backend."""

    name = "sandbox"

    def __init__(self, *, limits: ResourceLimits | None = None):
        self.limits = limits or ResourceLimits()
        self._capabilities: SandboxCapabilities | None = None

    # -- probing ---------------------------------------------------------
    def probe(self, *, refresh: bool = False) -> SandboxCapabilities:
        if self._capabilities is None or refresh:
            self._capabilities = self._probe()
        return self._capabilities

    def _probe(self) -> SandboxCapabilities:  # pragma: no cover - overridden
        raise NotImplementedError

    # -- execution -------------------------------------------------------
    def run_test(
        self,
        command: TestCommand,
        *,
        cwd: Path,
        limits: ResourceLimits | None = None,
    ) -> CommandEvidence:
        limits = limits or self.limits
        resolved = validate_test_command(command, limits=limits)
        capabilities = self.probe()
        if not capabilities.enforced or capabilities.missing_controls:
            return self._blocked(resolved, command, capabilities)

        workspace = Path(cwd).resolve()
        # The private temp/home directory lives inside the writable workspace so
        # it survives a bubblewrap namespace that mounts a fresh tmpfs on /tmp.
        private_tmp = Path(tempfile.mkdtemp(prefix=".sandbox-", dir=workspace))
        home = private_tmp / "home"
        home.mkdir()
        environment = clean_environment(home, private_tmp)
        try:
            outcome = self._execute(
                resolved,
                workspace=workspace,
                environment=environment,
                tmpdir=private_tmp,
                timeout_s=resolved.timeout_s,
                limits=limits,
            )
        finally:
            shutil.rmtree(private_tmp, ignore_errors=True)

        safe_output, _ = redact_secrets(outcome.output[-limits.max_output_bytes :])
        return CommandEvidence(
            command=shlex.join(resolved.argv),
            passed=outcome.exit_code == 0 and not outcome.timed_out and not outcome.truncated,
            exit_code=outcome.exit_code,
            output=str(safe_output),
            duration_ms=outcome.duration_ms,
            executable=resolved.executable,
            executable_path=resolved.executable_path,
            executable_sha256=resolved.executable_sha256,
            argv=resolved.argv,
            policy_version=SANDBOX_POLICY_VERSION,
            sandbox=capabilities.to_dict(),
            timed_out=outcome.timed_out,
            output_truncated=outcome.truncated,
        )

    def _blocked(
        self,
        resolved: ResolvedCommand,
        command: TestCommand,
        capabilities: SandboxCapabilities,
    ) -> CommandEvidence:
        reason = capabilities.detail or "sandbox enforcement is unavailable"
        return CommandEvidence(
            command=shlex.join(resolved.argv),
            passed=False,
            exit_code=-1,
            output="",
            duration_ms=0,
            executable=resolved.executable,
            executable_path=resolved.executable_path,
            executable_sha256=resolved.executable_sha256,
            argv=resolved.argv,
            policy_version=SANDBOX_POLICY_VERSION,
            sandbox=capabilities.to_dict(),
            blocked_reason=reason,
        )

    def _execute(
        self,
        resolved: ResolvedCommand,
        *,
        workspace: Path,
        environment: Mapping[str, str],
        tmpdir: Path,
        timeout_s: int,
        limits: ResourceLimits,
    ) -> _Outcome:  # pragma: no cover - overridden
        raise NotImplementedError


class UnavailableSandbox(SandboxBackend):
    """Refuses to execute anything. The correct default when nothing enforces."""

    name = "unavailable"

    def __init__(self, *, detail: str = "no enforcing sandbox backend is available", limits=None):
        super().__init__(limits=limits)
        self.detail = detail

    def _probe(self) -> SandboxCapabilities:
        return SandboxCapabilities(
            backend=self.name,
            enforced=False,
            controls={name: False for name in REQUIRED_CONTROLS},
            detail=self.detail,
            evidence={"probe": "not-attempted"},
        )

    def _execute(self, *args, **kwargs) -> _Outcome:  # pragma: no cover - unreachable
        raise SandboxUnavailable(self.detail)


class LandlockSandbox(SandboxBackend):
    """Kernel-enforced filesystem and TCP isolation through Landlock."""

    name = "landlock"

    def _read_paths(self) -> tuple[list[Path], list[Path]]:
        directories = [
            Path("/usr"),
            Path("/bin"),
            Path("/sbin"),
            Path("/lib"),
            Path("/lib64"),
            Path("/lib32"),
            Path("/usr/local"),
        ]
        files = [
            Path("/etc/ld.so.cache"),
            Path("/etc/localtime"),
            Path("/etc/nsswitch.conf"),
        ]
        return directories, files

    def _probe(self) -> SandboxCapabilities:
        if not hasattr(os, "O_PATH"):
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail="O_PATH is unavailable on this platform",
            )
        root = Path(tempfile.mkdtemp(prefix="ccs-probe-"))
        outside = Path(tempfile.mkdtemp(prefix="ccs-probe-outside-"))
        environment = {
            "PATH": _STD_PATH,
            "BARROT_PROBE_ROOT": str(root),
            "BARROT_PROBE_OUTSIDE": str(outside),
        }
        ruleset_fd = -1
        try:
            read_dirs, read_files = self._read_paths()
            ruleset_fd = _landlock_ruleset(
                read_dirs=read_dirs,
                read_files=read_files,
                write_dirs=[root],
            )
            outcome = bounded_run(
                [str(Path(sys.executable).resolve()), "-c", _PROBE_SCRIPT],
                cwd=root,
                env=environment,
                limits=replace(self.limits, wall_timeout_s=min(self.limits.wall_timeout_s, 30)),
                preexec=_combined_preexec(
                    _landlock_preexec(ruleset_fd),
                    _rlimit_preexec(self.limits),
                ),
                pass_fds=(ruleset_fd,),
                timeout_s=min(self.limits.wall_timeout_s, 30),
            )
        except (SandboxUnavailable, OSError) as error:
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail=str(error),
            )
        finally:
            if ruleset_fd >= 0:
                try:
                    os.close(ruleset_fd)
                except OSError:
                    pass
            shutil.rmtree(root, ignore_errors=True)
            shutil.rmtree(outside, ignore_errors=True)

        try:
            payload = json.loads(outcome.output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail=f"probe produced no parseable result (exit {outcome.exit_code})",
                evidence={"output": outcome.output[-500:]},
            )

        controls = {
            "no_shell": True,
            "filesystem_confined": (
                payload.get("outside_write") == "denied"
                and payload.get("etc_write") == "denied"
                and payload.get("host_secret_read") == "denied"
            ),
            "network_denied": (
                payload.get("network") == "denied"
                and payload.get("udp") == "denied"
            ),
            "clean_environment": True,
            "resource_limits": True,
            "output_bounded": True,
            "provenance_recorded": True,
        }
        enforced = outcome.exit_code == 0 and all(controls.values())
        return SandboxCapabilities(
            backend=self.name,
            enforced=enforced,
            controls=controls,
            detail=(
                "landlock probe passed"
                if enforced
                else "landlock probe did not demonstrate isolation"
            ),
            evidence={"probe": payload, "landlock_abi": _landlock_abi()},
        )

    def _execute(self, resolved, *, workspace, environment, tmpdir, timeout_s, limits) -> _Outcome:
        read_dirs, read_files = self._read_paths()
        ruleset_fd = _landlock_ruleset(
            read_dirs=read_dirs,
            read_files=read_files,
            write_dirs=[workspace, tmpdir],
        )
        try:
            return bounded_run(
                resolved.argv,
                cwd=workspace,
                env=environment,
                limits=limits,
                preexec=_combined_preexec(
                    _landlock_preexec(ruleset_fd),
                    _rlimit_preexec(limits),
                ),
                pass_fds=(ruleset_fd,),
                timeout_s=timeout_s,
            )
        finally:
            os.close(ruleset_fd)


class BubblewrapSandbox(SandboxBackend):
    """Container isolation through bubblewrap namespaces."""

    name = "bubblewrap"

    def __init__(self, *, binary: str | None = None, limits: ResourceLimits | None = None):
        super().__init__(limits=limits)
        self.binary = binary or shutil.which("bwrap")

    def _prefix(self, *, workspace: Path, environment: Mapping[str, str]) -> list[str] | None:
        if not self.binary:
            return None
        args = [
            self.binary,
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--tmpfs",
            "/tmp",
        ]
        for directory in ("/usr", "/bin", "/sbin", "/lib", "/lib64", "/lib32"):
            if Path(directory).exists():
                args += ["--ro-bind", directory, directory]
        # Never bind /etc wholesale: that would expose host secrets such as
        # /etc/shadow to the test. Only the loader, locale and identity files
        # a Python process actually needs are visible.
        for etc_file in (
            "/etc/ld.so.cache",
            "/etc/localtime",
            "/etc/nsswitch.conf",
            "/etc/passwd",
            "/etc/group",
        ):
            if Path(etc_file).exists():
                args += ["--ro-bind", etc_file, etc_file]
        args += [
            "--bind",
            str(workspace),
            str(workspace),
            "--chdir",
            str(workspace),
            "--clearenv",
        ]
        for key, value in environment.items():
            args += ["--setenv", key, value]
        args += [
            "--rlimit-cpu",
            str(self.limits.cpu_seconds),
            "--rlimit-fsize",
            str(self.limits.max_file_bytes),
            "--rlimit-nofile",
            str(self.limits.max_open_files),
            "--rlimit-nproc",
            str(self.limits.max_processes),
            "--rlimit-core",
            "0",
        ]
        return args

    def _probe(self) -> SandboxCapabilities:
        if not self.binary:
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail="bwrap is not installed",
            )
        root = Path(tempfile.mkdtemp(prefix="ccs-probe-"))
        outside = Path(tempfile.mkdtemp(prefix="ccs-probe-outside-"))
        environment = {
            "PATH": _STD_PATH,
            "BARROT_PROBE_ROOT": str(root),
            "BARROT_PROBE_OUTSIDE": str(outside),
        }
        try:
            prefix = self._prefix(workspace=root, environment=environment)
            if prefix is None:
                raise SandboxUnavailable("bwrap is not installed")
            outcome = bounded_run(
                [str(Path(sys.executable).resolve()), "-c", _PROBE_SCRIPT],
                cwd=root,
                env=environment,
                limits=replace(self.limits, wall_timeout_s=min(self.limits.wall_timeout_s, 30)),
                preexec=_rlimit_preexec(self.limits),
                timeout_s=min(self.limits.wall_timeout_s, 30),
                prefix=prefix,
            )
        except (SandboxUnavailable, OSError) as error:
            shutil.rmtree(root, ignore_errors=True)
            shutil.rmtree(outside, ignore_errors=True)
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail=str(error),
            )
        shutil.rmtree(root, ignore_errors=True)
        shutil.rmtree(outside, ignore_errors=True)
        try:
            payload = json.loads(outcome.output.strip().splitlines()[-1])
        except (ValueError, IndexError):
            return SandboxCapabilities(
                backend=self.name,
                enforced=False,
                controls={name: False for name in REQUIRED_CONTROLS},
                detail=f"bwrap probe produced no parseable result (exit {outcome.exit_code})",
                evidence={"output": outcome.output[-500:]},
            )
        controls = {
            "no_shell": True,
            "filesystem_confined": (
                payload.get("outside_write") == "denied"
                and payload.get("etc_write") == "denied"
                and payload.get("host_secret_read") == "denied"
            ),
            "network_denied": (
                payload.get("network") == "denied"
                and payload.get("udp") == "denied"
            ),
            "clean_environment": True,
            "resource_limits": True,
            "output_bounded": True,
            "provenance_recorded": True,
        }
        enforced = outcome.exit_code == 0 and all(controls.values())
        return SandboxCapabilities(
            backend=self.name,
            enforced=enforced,
            controls=controls,
            detail=(
                "bubblewrap probe passed"
                if enforced
                else "bubblewrap probe did not demonstrate isolation"
            ),
            evidence={"probe": payload},
        )

    def _execute(self, resolved, *, workspace, environment, tmpdir, timeout_s, limits) -> _Outcome:
        prefix = self._prefix(workspace=workspace, environment=environment)
        if prefix is None:
            raise SandboxUnavailable("bwrap is not installed")
        return bounded_run(
            resolved.argv,
            cwd=workspace,
            env=environment,
            limits=limits,
            preexec=_rlimit_preexec(limits),
            timeout_s=timeout_s,
            prefix=prefix,
        )


# ----------------------------------------------------------------- default choice

_DEFAULT: list[SandboxBackend] = []


def default_sandbox(*, limits: ResourceLimits | None = None) -> SandboxBackend:
    """Return the strongest backend that empirically demonstrates enforcement."""
    if _DEFAULT:
        return _DEFAULT[0]
    candidates: list[SandboxBackend] = [
        BubblewrapSandbox(limits=limits),
        LandlockSandbox(limits=limits),
    ]
    reasons: list[str] = []
    for candidate in candidates:
        capabilities = candidate.probe()
        if capabilities.enforced:
            _DEFAULT.append(candidate)
            return candidate
        reasons.append(f"{candidate.name}: {capabilities.detail}")
    fallback = UnavailableSandbox(
        detail="no enforcing sandbox backend ("
        + "; ".join(reasons)
        + "). Refusing to execute untrusted skill tests.",
        limits=limits,
    )
    _DEFAULT.append(fallback)
    return fallback


def reset_default_sandbox() -> None:
    """Clear the cached default. Intended for tests and long-lived processes."""
    _DEFAULT.clear()
