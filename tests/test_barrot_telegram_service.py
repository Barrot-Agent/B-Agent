from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "barrot_telegram_service.sh"


def run_service(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


def service_env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_AUTHORIZED_CHAT_ID", "TELEGRAM_CHAT_ID"):
        env.pop(name, None)
    env["BARROT_TELEGRAM_PID"] = str(tmp_path / "bridge.pid")
    env["BARROT_TELEGRAM_SERVICE_LOG"] = str(tmp_path / "bridge.log")
    return env


def fake_python(tmp_path: Path) -> Path:
    path = tmp_path / "fake-python"
    path.write_text(
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do\n'
        '  if [[ "$arg" == "--check" ]]; then echo "ok"; exit 0; fi\n'
        "done\n"
        "exec sleep 30\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def test_service_script_has_valid_bash_syntax() -> None:
    subprocess.run(["bash", "-n", str(SCRIPT)], check=True, timeout=10)


def test_status_reports_stopped_when_no_process_exists(tmp_path: Path) -> None:
    result = run_service("status", env=service_env(tmp_path))
    assert result.returncode == 1
    assert "stopped" in result.stdout


def test_start_refuses_without_configuration(tmp_path: Path) -> None:
    env = service_env(tmp_path)
    env["BARROT_ENV_FILE"] = str(tmp_path / "missing.env")

    result = run_service("start", env=env)

    assert result.returncode == 2
    assert "configuration check failed" in result.stderr
    assert not (tmp_path / "bridge.pid").exists()


def test_start_status_and_stop_cycle(tmp_path: Path) -> None:
    env = service_env(tmp_path)
    env["PYTHON"] = str(fake_python(tmp_path))

    try:
        started = run_service("start", env=env)
        assert started.returncode == 0, started.stderr
        assert (tmp_path / "bridge.pid").exists()

        status = run_service("status", env=env)
        assert status.returncode == 0
        assert "running" in status.stdout

        again = run_service("start", env=env)
        assert again.returncode == 0
        assert "already running" in again.stdout
    finally:
        run_service("stop", env=env)

    assert not (tmp_path / "bridge.pid").exists()
    stopped = run_service("status", env=env)
    assert stopped.returncode == 1
    assert "stopped" in stopped.stdout


def test_unknown_subcommand_is_rejected(tmp_path: Path) -> None:
    result = run_service("deploy", env=service_env(tmp_path))
    assert result.returncode == 2
    assert "usage" in result.stderr
