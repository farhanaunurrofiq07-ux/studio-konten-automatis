"""Pembuat teks (skrip, judul, deskripsi) dengan failover provider gratis.

Urutan: Gemini -> Groq -> OpenRouter (:free) -> Cloudflare Workers AI -> lokal.
Kuota dihitung per hari di data/quotas.json. Bila habis, pindah provider.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any

from . import config
from .storage import load_quotas, record_quota
from .utils import LOG, StudioError

# Batas gratis (perkiraan resmi free tier) per provider.
LIMITS = {
    "gemini": {"requests": 1400, "label": "Gemini API (free tier)"},
    "groq": {"requests": 1000, "label": "Groq (1.000 req/hari)"},
    "openrouter": {"requests": 50, "label": "OpenRouter :free (50 req/hari)"},
    "cloudflare": {"requests": 300, "label": "Cloudflare Workers AI (10K neuron/hari)"},
    "local": {"requests": 100000, "label": "Lokal (tanpa kuota)"},
}

SYSTEM_PROMPT = (
    "Kamu penulis naskah video pendek berbahasa Indonesia. "
    "Jawab HANYA dengan JSON valid, tanpa penjelasan."
)

USER_TEMPLATE = """Buat naskah video pendek vertikal tentang: {topic}

Aturan:
- 6 baris narasi, tiap baris maksimal 90 karakter, bahasa Indonesia santai dan jelas. Naskah harus benar-benar membahas topik di atas, bukan kalimat umum.
- Setiap baris punya satu prompt visual bahasa Inggris yang COCOK dengan baris itu. Tiap prompt harus berbeda dan menggambarkan aksi spesifik dari barisnya.
- Prompt visual wajib menyebut subjek, aksi, latar, cahaya, dan kamera.
- Prompt visual untuk model video Wan 2.2: satu subjek utama, gerak sederhana, tanpa teks di layar.
- Dilarang membuat prompt yang tidak berhubungan dengan narasinya.
- Judul maksimal 60 karakter.
- Deskripsi 2 kalimat + 5 tagar.

Balas JSON dengan kunci: title, hook, lines (array 6 string), scenes (array 6 objek dengan keys narasi dan prompt), description, hashtags (array string)."""


def _used(provider: str) -> int:
    data = load_quotas()
    return int(data["providers"].get(provider, {}).get("used", 0))


def remaining(provider: str) -> int:
    limit = LIMITS.get(provider, {}).get("requests", 0)
    return max(0, limit - _used(provider))


def quota_lines() -> list[str]:
    lines = []
    for provider, info in LIMITS.items():
        if provider == "local":
            continue
        lines.append(f"- {info['label']}: sisa {remaining(provider)}/{info['requests']} hari ini")
    return lines


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: int = 90) -> dict[str, Any]:
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    for key, value in headers.items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        raise StudioError(f"HTTP {exc.code} dari {url.split('/')[2]}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise StudioError(f"Jaringan gagal ke {url.split('/')[2]}: {exc.reason}") from exc


# --- Provider -------------------------------------------------------------
def _gemini(topic: str, model: str) -> str:
    key = config.gemini_key()
    if not key:
        raise StudioError("GEMINI_API_KEY kosong")
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{model}:generateContent?key={key}"
    )
    data = _post_json(
        url,
        {
            "systemInstruction": {"parts": [{"text": SYSTEM_PROMPT}]},
            "contents": [{"parts": [{"text": USER_TEMPLATE.format(topic=topic)}]}],
            "generationConfig": {"temperature": 0.8, "responseMimeType": "application/json"},
        },
        {},
    )
    return data["candidates"][0]["content"]["parts"][0]["text"]


def _groq(topic: str, model: str) -> str:
    key = config.groq_key()
    if not key:
        raise StudioError("GROQ_API_KEY kosong")
    data = _post_json(
        "https://api.groq.com/openai/v1/chat/completions",
        {
            "model": model,
            "temperature": 0.8,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_TEMPLATE.format(topic=topic)},
            ],
        },
        {"Authorization": f"Bearer {key}"},
    )
    return data["choices"][0]["message"]["content"]


def _openrouter(topic: str, model: str) -> str:
    key = config.openrouter_key()
    if not key:
        raise StudioError("OPENROUTER_API_KEY kosong")
    data = _post_json(
        "https://openrouter.ai/api/v1/chat/completions",
        {
            "model": model,
            "temperature": 0.8,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_TEMPLATE.format(topic=topic)},
            ],
        },
        {"Authorization": f"Bearer {key}", "X-Title": "Studio Konten Otomatis"},
    )
    return data["choices"][0]["message"]["content"]


def _cloudflare(topic: str, model: str) -> str:
    account = config.cloudflare_account()
    token = config.cloudflare_token()
    if not (account and token):
        raise StudioError("CLOUDFLARE_ACCOUNT_ID / CLOUDFLARE_API_TOKEN kosong")
    data = _post_json(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
        {
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": USER_TEMPLATE.format(topic=topic)},
            ]
        },
        {"Authorization": f"Bearer {token}"},
    )
    if not data.get("success", True):
        raise StudioError(f"Cloudflare menolak: {data.get('errors')}")
    result = data.get("result") or {}
    answer = result.get("response", result)
    if isinstance(answer, str):
        return answer
    return json.dumps(answer, ensure_ascii=False)


PROVIDERS = {
    "gemini": _gemini,
    "groq": _groq,
    "openrouter": _openrouter,
    "cloudflare": _cloudflare,
}


def models_for(provider: str) -> list[str]:
    """Model premium dulu, lalu free tier, lalu versi di bawahnya."""
    return config.model_chain(provider)


# --- Lokal (tanpa internet) ----------------------------------------------
_PROMPT_LOKAL = [
    "close-up of a person looking at the camera with a surprised expression, bright kitchen, soft morning light, slow push-in, photorealistic",
    "close-up of hands showing a simple object on a table, bright room, soft window light, static camera, photorealistic",
    "medium shot of a person demonstrating the first step with their hands, tidy home background, soft daylight, slow pan right, photorealistic",
    "close-up of hands doing the second step, clear simple action, bright room, soft window light, static camera, photorealistic",
    "medium shot of a person doing the last step and smiling at the camera, bright home setting, soft daylight, slow push-in, photorealistic",
    "close-up of a person holding an object toward the camera as a reminder, bright room, soft window light, static camera, photorealistic",
]


def _local(topic: str) -> dict[str, Any]:
    title = topic if len(topic) <= 60 else topic[:57] + "..."
    lines = [
        f"Pernah dengar soal {topic}?",
        f"Banyak orang belum tahu fakta dasar tentang {topic}.",
        "Pertama, cek dulu sumbernya. Jangan langsung percaya.",
        "Kedua, lihat angkanya. Data lebih jujur dari opini.",
        "Ketiga, mulai dari langkah kecil hari ini.",
        f"Simpan video ini supaya tidak lupa soal {topic}.",
    ]
    scenes = [
        {"narasi": line, "prompt": _PROMPT_LOKAL[i % len(_PROMPT_LOKAL)]}
        for i, line in enumerate(lines)
    ]
    return {
        "title": title,
        "hook": lines[0],
        "lines": lines,
        "scenes": scenes,
        "description": f"Ringkasan singkat tentang {topic}. Fakta dasar, langkah praktis, tanpa basa-basi.",
        "hashtags": ["#edukasi", "#fakta", "#indonesia", "#tips", "#shorts"],
        "provider": "local",
    }


def _parse(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("```")[1]
        if text.startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def _normalize(data: dict[str, Any], topic: str, provider: str) -> dict[str, Any]:
    lines = [str(x).strip() for x in data.get("lines") or [] if str(x).strip()]
    if not lines:
        raise StudioError("Provider tidak mengirim baris narasi")
    lines = [line[:110] for line in lines[:8]]
    scenes = []
    for item in data.get("scenes") or []:
        if not isinstance(item, dict):
            continue
        narasi = str(item.get("narasi") or item.get("line") or "").strip()
        prompt = str(item.get("prompt") or "").strip()
        if narasi and prompt:
            scenes.append({"narasi": narasi[:200], "prompt": " ".join(prompt.split())[:400]})
    if not scenes:
        # Provider lama tidak mengirim scenes: pasangkan narasi dengan prompt kosong.
        scenes = [{"narasi": line, "prompt": ""} for line in lines]
    # Prompt kosong atau duplikat: pakai prompt lokal yang beda tiap scene,
    # bukan contoh charger yang tidak nyambung dengan topik.
    seen: set[str] = set()
    for idx, scene in enumerate(scenes):
        key = " ".join(scene.get("prompt", "").lower().split())
        if not scene.get("prompt") or key in seen:
            scene["prompt"] = _PROMPT_LOKAL[idx % len(_PROMPT_LOKAL)]
            key = scene["prompt"]
        seen.add(key)
    hashtags = data.get("hashtags") or []
    result = {
        "scenes": scenes,
        "title": str(data.get("title") or topic)[:80],
        "hook": str(data.get("hook") or lines[0])[:100],
        "lines": [scene["narasi"] for scene in scenes],
        "description": str(data.get("description") or "")[:600],
        "hashtags": [str(tag) for tag in hashtags][:8],
        "provider": provider,
    }
    return result


def generate_script(topic: str) -> dict[str, Any]:
    """Hasilkan skrip. Pindah provider bila kuota habis atau gagal."""
    errors: list[str] = []
    for provider in config.text_provider_order():
        if provider == "local":
            LOG.info("Teks: pakai template lokal")
            return _local(topic)
        if provider not in PROVIDERS:
            continue
        if remaining(provider) <= 0:
            errors.append(f"{provider}: kuota harian habis")
            LOG.warning("Kuota %s habis, lanjut provider berikutnya", provider)
            continue
        models = models_for(provider)
        if not models:
            models = [""]
        for model in models:
            label = f"{provider} ({model or 'model bawaan'})"
            try:
                raw = PROVIDERS[provider](topic, model)
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                LOG.warning("Teks %s gagal: %s", label, exc)
                continue
            try:
                script = _normalize(_parse(raw), topic, provider)
            except Exception as exc:
                errors.append(f"{label}: balasan tidak terbaca ({exc})")
                LOG.warning("Teks %s gagal dibaca: %s", label, exc)
                continue
            record_quota(provider, ok=True)
            script["model"] = model
            return script
        record_quota(provider, ok=False)
    LOG.warning("Semua provider teks gagal, pakai template lokal. %s", " | ".join(errors))
    result = _local(topic)
    result["fallback_reason"] = " | ".join(errors)
    return result
