"""Konfigurasi Studio Konten Otomatis.

Semua kunci dibaca dari file .env (atau environment). Tidak ada key di kode.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(os.environ.get("STUDIO_HOME") or Path(__file__).resolve().parent.parent).resolve()

_FILE_ENV: dict[str, str] = {}


def parse_env_file(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        data[key] = value
    return data


def reload_env() -> None:
    global _FILE_ENV
    _FILE_ENV = parse_env_file(ROOT / ".env")


reload_env()


def env(key: str, default: str = "") -> str:
    value = os.environ.get(key)
    if value is not None and value.strip() != "":
        return value.strip()
    value = _FILE_ENV.get(key)
    if value is not None and value.strip() != "":
        return value.strip()
    return default


def env_bool(key: str, default: bool = False) -> bool:
    raw = env(key, "").lower()
    if raw in ("1", "true", "ya", "yes", "on"):
        return True
    if raw in ("0", "false", "tidak", "no", "off"):
        return False
    return default


def env_int(key: str, default: int) -> int:
    try:
        return int(env(key, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class Paths:
    root: Path
    clips: Path
    music: Path
    jobs: Path
    data: Path
    logs: Path
    outputs: Path
    tools: Path


def paths(create: bool = True) -> Paths:
    p = Paths(
        root=ROOT,
        clips=ROOT / "clips" / "inbox",
        music=ROOT / "assets" / "music",
        jobs=ROOT / "jobs",
        data=ROOT / "data",
        logs=ROOT / "logs",
        outputs=ROOT / "output",
        tools=ROOT / "tools",
    )
    if create:
        for folder in (p.clips, p.music, p.jobs, p.data, p.logs, p.outputs, p.tools):
            folder.mkdir(parents=True, exist_ok=True)
    return p


# --- Telegram -------------------------------------------------------------
def telegram_token() -> str:
    return env("TELEGRAM_BOT_TOKEN")


def telegram_chat_id() -> str:
    return env("TELEGRAM_CHAT_ID")


def telegram_enabled() -> bool:
    return bool(telegram_token() and telegram_chat_id())


# --- TTS ------------------------------------------------------------------
def tts_voice() -> str:
    return env("TTS_VOICE", "id-ID-ArdiNeural")


def tts_rate() -> str:
    return env("TTS_RATE", "+0%")


def tts_provider_order() -> list[str]:
    raw = env("TTS_PROVIDERS", "edge,sapi,silent")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


# --- Teks -----------------------------------------------------------------
def text_provider_order() -> list[str]:
    raw = env("TEXT_PROVIDERS", "gemini,groq,openrouter,cloudflare,local")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


def gemini_key() -> str:
    return env("GEMINI_API_KEY")


def gemini_model() -> str:
    return env("GEMINI_MODEL", "gemini-4-carbon")


def gemini_model_free() -> str:
    return env("GEMINI_MODEL_FREE", "gemini-3.5-flash-lite")


def groq_key() -> str:
    return env("GROQ_API_KEY")


def groq_model() -> str:
    return env("GROQ_MODEL", "openai/gpt-oss-120b")


def groq_model_free() -> str:
    return env("GROQ_MODEL_FREE", "openai/gpt-oss-20b")


def openrouter_key() -> str:
    return env("OPENROUTER_API_KEY")


def openrouter_model() -> str:
    return env("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct")


def openrouter_model_free() -> str:
    return env("OPENROUTER_MODEL_FREE", "nvidia/nemotron-3-ultra-550b-a55b:free")


def cloudflare_account() -> str:
    return env("CLOUDFLARE_ACCOUNT_ID")


def cloudflare_token() -> str:
    return env("CLOUDFLARE_API_TOKEN")


def cloudflare_model() -> str:
    return env("CLOUDFLARE_MODEL", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")


def cloudflare_model_free() -> str:
    return env("CLOUDFLARE_MODEL_FREE", "@cf/meta/llama-3.1-8b-instruct")


# Urutan model tiap provider: premium dulu, lalu free tier, lalu versi di bawahnya.
MODEL_DEFAULTS: dict[str, list[str]] = {
    "gemini": [
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite",
    ],
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b"],
    "openrouter": [
        "meta-llama/llama-3.3-70b-instruct",
        "google/gemini-4-hydrogen",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "google/gemma-4-31b-it:free",
    ],
    "cloudflare": [
        "@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        "@cf/meta/llama-3.1-8b-instruct",
    ],
}


def model_chain(provider: str) -> list[str]:
    """Daftar model untuk satu provider. Bisa ditimpa lewat <PROVIDER>_MODELS."""
    override = env(f"{provider.upper()}_MODELS")
    if override:
        names = [item.strip() for item in override.split(",")]
    else:
        names = list(MODEL_DEFAULTS.get(provider, []))
        if not names:
            pairs = {
                "gemini": (gemini_model(), gemini_model_free()),
                "groq": (groq_model(), groq_model_free()),
                "openrouter": (openrouter_model(), openrouter_model_free()),
                "cloudflare": (cloudflare_model(), cloudflare_model_free()),
            }
            names = list(pairs.get(provider, ()))
    chain: list[str] = []
    for name in names:
        if name and name not in chain:
            chain.append(name)
    return chain


# --- Render ---------------------------------------------------------------
def is_windows() -> bool:
    """Windows atau Linux. Bagian khusus Windows dilewati di Linux."""
    return os.name == "nt"


def font_path() -> str:
    custom = env("STUDIO_FONT")
    if custom and Path(custom).exists():
        return custom
    for candidate in (
        Path("C:/Windows/Fonts/arial.ttf"),
        Path("C:/Windows/Fonts/segoeui.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        Path("/usr/share/fonts/TTF/DejaVuSans.ttf"),
    ):
        if candidate.exists():
            return str(candidate)
    return ""


def font_name() -> str:
    """Nama keluarga font untuk subtitle ASS (harus ada di sistem)."""
    custom = env("STUDIO_FONT_NAME")
    if custom:
        return custom
    return "Arial" if is_windows() else "DejaVu Sans"


def fps() -> int:
    return env_int("STUDIO_FPS", 30)


def output_formats() -> list[str]:
    raw = env("STUDIO_FORMATS", "9:16,16:9")
    return [x.strip() for x in raw.split(",") if x.strip()]


def mock_enabled() -> bool:
    """Klip uji hanya boleh jalan kalau MOCK=1 diset eksplisit."""
    return env_bool("MOCK", False)


def shot_seconds() -> float:
    try:
        return float(env("STUDIO_SHOT_SECONDS", "5"))
    except ValueError:
        return 5.0


def music_volume() -> float:
    try:
        return float(env("STUDIO_MUSIC_VOLUME", "0.12"))
    except ValueError:
        return 0.12


def daily_time() -> str:
    return env("SCHEDULE_TIME", "09:00")
