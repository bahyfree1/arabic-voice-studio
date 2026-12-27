# -*- coding: utf-8 -*-
"""Long-form audio studio and dialogue studio for Arabic Voice Studio.

Two things live here, both of them plain orchestration over the TTS engines:

1. Audio Studio: a long script is split into blocks, every block is rendered on
   its own, and the blocks are joined into one WAV. One block can be re-rendered
   and the file re-joined without touching the rest.
2. Dialogue Studio: a script written as "اسم الصوت: النص" per line, rendered line
   by line with the voice named on that line, then joined with a short pause.

Nothing here calls an API and nothing here loads a model of its own: it uses the
engines the app already has, so it stays free and works offline.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

import engines
import library

PROJECT_DIR = Path(__file__).resolve().parent
OUT_DIR = PROJECT_DIR / "outputs" / "studio"
PROJ_DIR = PROJECT_DIR / "projects"
OUT_DIR.mkdir(parents=True, exist_ok=True)
PROJ_DIR.mkdir(parents=True, exist_ok=True)

_SPEAKER = re.compile(r"^\s*([^:：]{1,60})\s*[:：]\s*(.+)$")


# ------------------------------------------------------------------ scripts

def split_blocks(text: str) -> list:
    """Split a script into blocks: a blank line starts a new block."""
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    raw = re.split(r"\n\s*\n", text)
    blocks = []
    for chunk in raw:
        chunk = " ".join(line.strip() for line in chunk.split("\n") if line.strip())
        if chunk:
            blocks.append(chunk)
    return blocks


def parse_dialogue(text: str) -> list:
    """Parse 'اسم: نص' lines into [{'speaker':..,'text':..}]. Blank lines are skipped."""
    rows = []
    for line in (text or "").replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        m = _SPEAKER.match(line)
        if m:
            rows.append({"speaker": m.group(1).strip(), "text": m.group(2).strip()})
        else:
            rows.append({"speaker": "", "text": line})
    return rows


def resolve_voice(token: str):
    """Find a saved voice by id first, then by its Arabic name."""
    token = (token or "").strip()
    if not token:
        return None
    p = library.get(token)
    if p:
        return p
    for item in library.load_db():
        if (item.get("name_ar") or "").strip() == token:
            return item
    low = token.lower()
    for item in library.load_db():
        if (item.get("id") or "").lower() == low:
            return item
    return None


def voice_list_hint() -> str:
    """One line listing the saved voices, for the dialogue box hint."""
    items = library.load_db()
    if not items:
        return "مفيش أصوات محفوظة لسه."
    return "، ".join(f"{p.get('name_ar') or p['id']}" for p in items)


# ------------------------------------------------------------------ render

def _stamp() -> str:
    return time.strftime("%Y%m%d-%H%M%S")


def _render(text: str, engine_key: str, profile, dialect: str, speed: float,
            seed, profile_label: str = "") -> str:
    """Render one line with one saved voice and return the wav path."""
    seed_val = None if seed is None or int(seed) < 0 else int(seed)
    if engine_key in engines.TEXT_ONLY_ENGINES:
        raise ValueError("المحرك اللي بيولّد من النص لوحده مش بيستخدم صوت محفوظ")
    if not profile:
        raise ValueError("اختار صوت من المكتبة")
    if not profile.get("ref_wav"):
        raise ValueError(f"الصوت '{profile.get('name_ar')}' ملوش تسجيل مرجعي")
    body = library.apply_pron_dict(text, profile.get("pron_dict") or {})
    out = engines.synthesize(engine_key, library.as_engine_voice(profile), body,
                             dialect, speed, seed=seed_val)
    if profile_label:
        import voice_profiles
        voice_profiles.apply_profile(out, profile_label)
    return out


def render_blocks(blocks: list, engine_key: str, profile, dialect: str, speed: float,
                  seed, profile_label: str = "", on_progress=None) -> list:
    """Render every block, returning [{'text','file'}]."""
    out = []
    total = max(1, len(blocks))
    for i, text in enumerate(blocks):
        if on_progress:
            try:
                on_progress((i + 0.5) / total, f"المقطع {i + 1} من {total}")
            except Exception:  # noqa: BLE001
                pass
        out.append({"text": text, "file": _render(text, engine_key, profile, dialect,
                                                  speed, seed, profile_label)})
    if on_progress:
        try:
            on_progress(1.0, "خلص")
        except Exception:  # noqa: BLE001
            pass
    return out


def render_dialogue(lines: list, engine_key: str, default_profile, dialect: str,
                    speed: float, seed, profile_label: str = "", on_progress=None) -> list:
    """Render a dialogue line by line. A line with no speaker uses the default voice."""
    out = []
    total = max(1, len(lines))
    for i, row in enumerate(lines):
        profile = resolve_voice(row.get("speaker")) or default_profile
        if on_progress:
            try:
                on_progress((i + 0.5) / total, f"السطر {i + 1} من {total}")
            except Exception:  # noqa: BLE001
                pass
        out.append({"speaker": row.get("speaker") or "",
                    "text": row.get("text") or "",
                    "file": _render(row.get("text") or "", engine_key, profile, dialect,
                                    speed, seed, profile_label)})
    if on_progress:
        try:
            on_progress(1.0, "خلص")
        except Exception:  # noqa: BLE001
            pass
    return out


def join_files(items: list, gap_ms: int = 350, name: str = "joined") -> str:
    """Join rendered files into one WAV with a pause between them."""
    import numpy as np
    import soundfile as sf

    files = [it["file"] for it in items if it.get("file") and Path(it["file"]).exists()]
    if not files:
        raise ValueError("مفيش ملفات تتجمع")
    if len(files) == 1:
        return files[0]

    data, sr = None, None
    same_rate = True
    for p in files:
        d, s = sf.read(p)
        if sr is None:
            sr = s
        elif s != sr:
            same_rate = False
            break
    if not same_rate:
        # mixed sample rates: fall back to the plain crossfade join, no pause
        out = OUT_DIR / f"{name}-{_stamp()}.wav"
        engines.concat_wavs(files, out)
        return str(out)

    gap = np.zeros(int(sr * max(0, gap_ms) / 1000.0), dtype=np.float32)
    parts = []
    for i, p in enumerate(files):
        d, _ = sf.read(p)
        if d.ndim > 1:
            d = d.mean(axis=1)
        parts.append(d.astype(np.float32))
        if i < len(files) - 1 and len(gap):
            parts.append(gap)
    data = np.concatenate(parts)
    peak = float(np.abs(data).max()) if len(data) else 0.0
    if peak > 0.95:
        data = data * (0.95 / peak)
    out = OUT_DIR / f"{name}-{_stamp()}.wav"
    sf.write(str(out), data, sr)
    return str(out)


def describe(items: list) -> str:
    """A short summary of what was rendered, one line per item."""
    lines = []
    for i, it in enumerate(items, 1):
        who = f"{it.get('speaker')}: " if it.get("speaker") else ""
        text = (it.get("text") or "").strip()
        if len(text) > 60:
            text = text[:60] + "…"
        lines.append(f"{i}. {who}{text}")
    return "\n".join(lines)


# ------------------------------------------------------------------ projects

def _slug(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^\w\u0600-\u06FF\-]+", "-", text)
    return text.strip("-")[:40] or "project"


def save_project(title: str, payload: dict) -> str:
    path = PROJ_DIR / f"{_slug(title)}.json"
    payload = dict(payload)
    payload["title"] = title
    payload["saved"] = time.strftime("%Y-%m-%d %H:%M")
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(path)


def list_projects() -> list:
    return sorted(p.stem for p in PROJ_DIR.glob("*.json"))


def load_project(name: str) -> dict:
    path = PROJ_DIR / f"{name}.json"
    if not path.exists():
        raise ValueError(f"مفيش مشروع بالاسم {name}")
    return json.loads(path.read_text(encoding="utf-8"))
