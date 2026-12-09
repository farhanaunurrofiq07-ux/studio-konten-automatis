"""Penyimpanan job, kuota harian, dan antrean topik. Semua JSON di disk."""
from __future__ import annotations

import csv
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config
from .utils import StudioError, now_iso, today

STATUSES = [
    "draft",
    "scripted",
    "shotlisted",
    "narrated",
    "rendered",
    "awaiting_approval",
    "approved",
    "postponed",
    "rejected",
    "failed",
]


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


@dataclass
class Job:
    id: str
    topic: str
    status: str = "draft"
    data: dict[str, Any] = field(default_factory=dict)

    # --- IO ---------------------------------------------------------
    @property
    def dir(self) -> Path:
        return config.paths().jobs / self.id

    @property
    def meta_path(self) -> Path:
        return self.dir / "job.json"

    @property
    def shots_path(self) -> Path:
        return self.dir / "shots.csv"

    @property
    def audio_dir(self) -> Path:
        return self.dir / "audio"

    @property
    def work_dir(self) -> Path:
        return self.dir / "work"

    def ensure_dirs(self) -> None:
        for folder in (self.dir, self.audio_dir, self.work_dir):
            folder.mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        self.data.update(
            {
                "id": self.id,
                "topic": self.topic,
                "status": self.status,
                "updated_at": now_iso(),
            }
        )
        self.data.setdefault("created_at", now_iso())
        self.data.setdefault("history", [])
        _write_json(self.meta_path, self.data)

    def set_status(self, status: str, note: str = "") -> None:
        if status not in STATUSES:
            raise StudioError(f"Status tidak dikenal: {status}")
        self.status = status
        self.data.setdefault("history", []).append(
            {"at": now_iso(), "status": status, "note": note}
        )
        self.save()

    # --- Akses data -------------------------------------------------
    @property
    def script(self) -> dict[str, Any]:
        return self.data.get("script", {})

    @property
    def outputs(self) -> dict[str, str]:
        return self.data.get("outputs", {})

    @property
    def approval(self) -> dict[str, Any]:
        return self.data.get("approval", {})

    def set_approval(self, decision: str, by: str = "", note: str = "") -> None:
        self.data["approval"] = {
            "decision": decision,
            "at": now_iso(),
            "by": by,
            "note": note,
        }
        self.save()

    # --- Shot list --------------------------------------------------
    def write_shots(self, shots: list[dict[str, Any]]) -> None:
        self.ensure_dirs()
        with self.shots_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(
                handle, fieldnames=["order", "clip", "start", "duration", "line"]
            )
            writer.writeheader()
            for shot in shots:
                writer.writerow(shot)
        self.data["shots"] = len(shots)
        self.save()

    def read_shots(self) -> list[dict[str, Any]]:
        if not self.shots_path.exists():
            raise StudioError(f"Shot list tidak ada: {self.shots_path}")
        shots: list[dict[str, Any]] = []
        with self.shots_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if not (row.get("clip") or "").strip():
                    continue
                shots.append(
                    {
                        "order": int(row.get("order") or len(shots) + 1),
                        "clip": row["clip"].strip(),
                        "start": float(row.get("start") or 0),
                        "duration": float(row.get("duration") or config.shot_seconds()),
                        "line": (row.get("line") or "").strip(),
                    }
                )
        shots.sort(key=lambda item: item["order"])
        if not shots:
            raise StudioError("Shot list kosong.")
        return shots


def new_job(topic: str, job_id: str | None = None) -> Job:
    base = job_id or f"{today()}-{uuid.uuid4().hex[:6]}"
    job = Job(id=base, topic=topic)
    if job.meta_path.exists():
        raise StudioError(f"Job sudah ada: {base}")
    job.ensure_dirs()
    job.save()
    return job


def load_job(job_id: str) -> Job:
    meta_path = config.paths().jobs / job_id / "job.json"
    data = _read_json(meta_path)
    if not data:
        raise StudioError(f"Job tidak ditemukan: {job_id}")
    return Job(id=data.get("id", job_id), topic=data.get("topic", ""), status=data.get("status", "draft"), data=data)


def list_jobs(limit: int = 20) -> list[Job]:
    root = config.paths().jobs
    jobs: list[Job] = []
    for meta in sorted(root.glob("*/job.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        data = _read_json(meta, {}) or {}
        jobs.append(
            Job(
                id=data.get("id", meta.parent.name),
                topic=data.get("topic", ""),
                status=data.get("status", "draft"),
                data=data,
            )
        )
        if len(jobs) >= limit:
            break
    return jobs


def jobs_by_status(status: str) -> list[Job]:
    return [job for job in list_jobs(limit=200) if job.status == status]


# --- Kuota harian ---------------------------------------------------------
QUOTA_PATH: Path | None = None


def _quota_path() -> Path:
    global QUOTA_PATH
    if QUOTA_PATH is None:
        QUOTA_PATH = config.paths().data / "quotas.json"
    return QUOTA_PATH


def load_quotas() -> dict[str, Any]:
    data = _read_json(_quota_path(), {}) or {}
    if data.get("date") != today():
        data = {"date": today(), "providers": {}, "render": {"videos": 0}}
    data.setdefault("providers", {})
    data.setdefault("render", {"videos": 0})
    return data


def record_quota(provider: str, ok: bool = True) -> None:
    data = load_quotas()
    entry = data["providers"].setdefault(
        provider, {"used": 0, "ok": 0, "error": 0}
    )
    entry["used"] = entry.get("used", 0) + 1
    entry["ok" if ok else "error"] = entry.get("ok" if ok else "error", 0) + 1
    _write_json(_quota_path(), data)


def record_render() -> None:
    data = load_quotas()
    data["render"]["videos"] = int(data["render"].get("videos", 0)) + 1
    _write_json(_quota_path(), data)


def quota_snapshot() -> dict[str, Any]:
    return load_quotas()


# --- Antrean topik --------------------------------------------------------
PLAN_PATH: Path | None = None


def _plan_path() -> Path:
    global PLAN_PATH
    if PLAN_PATH is None:
        PLAN_PATH = config.paths().root / "content_plan.csv"
    return PLAN_PATH


def next_topic() -> str:
    path = _plan_path()
    if not path.exists():
        raise StudioError(
            f"Rencana konten tidak ada: {path}. Isi kolom topik di content_plan.csv."
        )
    rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for index, row in enumerate(rows):
        used = (row.get("dipakai") or "").strip().lower()
        topic = (row.get("topik") or "").strip()
        if topic and used not in ("ya", "yes", "true", "1"):
            rows[index]["dipakai"] = "ya"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
                writer.writeheader()
                writer.writerows(rows)
            return topic
    raise StudioError("Semua topik di content_plan.csv sudah dipakai. Tambah baris baru.")
