"""Pembuat subtitle ASS yang dibakar ffmpeg."""
from __future__ import annotations

import textwrap
from pathlib import Path
from typing import Any

from . import config

ASS_HEADER = """[Script Info]
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
PlayResX: {w}
PlayResY: {h}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font},{size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,{outline},1,2,{margin},{margin},{bottom},1

[Events]
Format: Layer, Start, End, Style, Text
"""


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours}:{minutes:02d}:{secs:05.2f}"


def _clean(text: str) -> str:
    return (
        text.replace("\\", " ")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\n", " ")
        .strip()
    )


def _wrap(text: str, width: int) -> str:
    lines = textwrap.wrap(_clean(text), width=width, break_long_words=False)
    return "\\N".join(lines[:2])


def build_ass(
    path: Path,
    cues: list[dict[str, Any]],
    width: int,
    height: int,
    portrait: bool,
) -> Path:
    """cues: [{start, end, text}] dalam detik."""
    font_size = 62 if portrait else 52
    margin = int(width * 0.07)
    bottom = int(height * (0.16 if portrait else 0.08))
    # Arial di Windows, DejaVu Sans di Linux. Bisa ditimpa lewat STUDIO_FONT_NAME.
    font = config.font_name()
    header = ASS_HEADER.format(
        w=width, h=height, font=font, size=font_size, outline=4,
        margin=margin, bottom=bottom
    )
    body = []
    chars = 26 if portrait else 52
    for cue in cues:
        if cue["end"] <= cue["start"]:
            continue
        body.append(
            "Dialogue: 0,{start},{end},Default,,{text}".format(
                start=_ts(cue["start"]), end=_ts(cue["end"]), text=_wrap(cue["text"], chars)
            )
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n".join(body) + "\n", encoding="utf-8")
    return path


def cues_from_shots(shots: list[dict[str, Any]], narrations: dict[int, float]) -> list[dict[str, Any]]:
    """Bangun cue subtitle dari shot list dan durasi narasi tiap shot."""
    cues = []
    for shot in shots:
        start = float(shot["start"]) + 0.15
        narration = narrations.get(int(shot["order"]), 0.0)
        end = start + min(float(shot["duration"]) - 0.2, max(1.4, narration + 0.6))
        cues.append({"start": start, "end": end, "text": shot["line"]})
    return cues
