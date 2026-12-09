"""Scheduler Windows: Task Scheduler (tanpa admin) atau NSSM bila terpasang."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from . import config
from .utils import LOG, StudioError, run

DAILY_TASK = "StudioKonten-Daily"
BOT_TASK = "StudioKonten-Bot"
STATE_PATH: Path | None = None


def _state_path() -> Path:
    global STATE_PATH
    if STATE_PATH is None:
        STATE_PATH = config.paths().data / "scheduler.json"
    return STATE_PATH


def _powershell() -> str:
    return config.env(
        "POWERSHELL_EXE", "C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
    )


def run_ps(script: str, timeout: int = 120) -> subprocess.CompletedProcess:
    return run([_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script], timeout=timeout)


def _run_ps1(path: Path, *args: str, timeout: int = 300) -> subprocess.CompletedProcess:
    return run(
        [_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path), *args],
        timeout=timeout,
    )


def nssm_path() -> str | None:
    return shutil.which("nssm") or (config.env("NSSM_EXE") or None)


def task_exists(name: str) -> bool:
    proc = run(["schtasks", "/Query", "/TN", name], check=False)
    return proc.returncode == 0


def install() -> str:
    """Pasang jadwal harian dan bot saat logon. Kembalian: pesan ringkas."""
    root = config.paths().root
    runner = root / "run.ps1"
    if not runner.exists():
        raise StudioError(f"run.ps1 tidak ada di {root}")
    time_str = config.daily_time()
    ps = _powershell()
    done: list[str] = []

    if nssm_path():
        # Mode service: tetap hidup tanpa login.
        python = config.env("PYTHON_EXE", "py")
        for name, mode in ((DAILY_TASK, "schedule"), (BOT_TASK, "bot")):
            run([nssm_path(), "install", name, ps, "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(runner), "-Mode", mode], check=False)
            run([nssm_path(), "set", name, "AppDirectory", str(root)], check=False)
            run([nssm_path(), "set", name, "Start", "SERVICE_AUTO_START"], check=False)
            run([nssm_path(), "start", name], check=False)
        done.append("NSSM service dipasang")
    else:
        daily_cmd = f'"{ps}" -NoProfile -ExecutionPolicy Bypass -File "{runner}" -Mode schedule'
        proc = run(
            ["schtasks", "/Create", "/TN", DAILY_TASK, "/TR", daily_cmd,
             "/SC", "DAILY", "/ST", time_str, "/F"],
            check=False,
            timeout=120,
        )
        if proc.returncode != 0:
            raise StudioError(
                "Gagal membuat Task Scheduler harian: " + (proc.stderr or proc.stdout).strip()
            )
        done.append(f"Task {DAILY_TASK} harian {time_str}")

        bot_cmd = f'"{ps}" -NoProfile -ExecutionPolicy Bypass -File "{runner}" -Mode bot'
        proc = run(
            ["schtasks", "/Create", "/TN", BOT_TASK, "/TR", bot_cmd, "/SC", "ONLOGON", "/F"],
            check=False,
            timeout=120,
        )
        if proc.returncode == 0:
            done.append(f"Task {BOT_TASK} saat logon")
        else:
            LOG.warning("Task bot gagal dibuat: %s", (proc.stderr or proc.stdout).strip())

    payload = {
        "installed_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "mode": "nssm" if nssm_path() else "schtasks",
        "daily_task": DAILY_TASK,
        "bot_task": BOT_TASK,
        "time": time_str,
        "summary": done,
    }
    _state_path().write_text(json.dumps(payload, indent=2), encoding="utf-8")
    LOG.info("Scheduler terpasang: %s", "; ".join(done))
    return "; ".join(done)


def uninstall() -> str:
    removed: list[str] = []
    for name in (DAILY_TASK, BOT_TASK):
        if nssm_path() and task_exists_fuzzy(name):
            run([nssm_path(), "stop", name], check=False)
            run([nssm_path(), "remove", name, "confirm"], check=False)
            removed.append(name)
        proc = run(["schtasks", "/Delete", "/TN", name, "/F"], check=False)
        if proc.returncode == 0:
            removed.append(name)
    return ", ".join(removed) or "tidak ada task yang dihapus"


def task_exists_fuzzy(name: str) -> bool:
    return run(["sc", "query", name], check=False).returncode == 0


def status() -> str:
    lines = []
    for name in (DAILY_TASK, BOT_TASK):
        found = task_exists(name) or (nssm_path() and task_exists_fuzzy(name))
        lines.append(f"{name}: {'terpasang' if found else 'belum terpasang'}")
    if _state_path().exists():
        try:
            state = json.loads(_state_path().read_text(encoding="utf-8"))
            lines.append(f"Terakhir dipasang: {state.get('installed_at')} ({state.get('mode')})")
            lines.append(f"Jam harian: {state.get('time')}")
        except json.JSONDecodeError:
            pass
    return "\n".join(lines)
