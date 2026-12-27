# -*- coding: utf-8 -*-
"""Short history of the last generations, so a take can be replayed or redone.

Kept in history.json next to the app. Only the WAV path, the text and a label
are stored, so the file stays tiny and nothing is copied.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PATH = ROOT / "history.json"
KEEP = 30      # how many entries the file keeps
SLOTS = 5      # how many the generation screen shows


def load() -> list:
    try:
        items = json.loads(PATH.read_text(encoding="utf-8"))
        return [i for i in items if isinstance(i, dict)]
    except Exception:  # noqa: BLE001
        return []


def add(text: str, voice: str = "", engine: str = "", wav: str = "") -> list:
    items = load()
    items.insert(0, {
        "ts": time.strftime("%Y-%m-%d %H:%M"),
        "text": (text or "").strip(),
        "voice": voice or "",
        "engine": engine or "",
        "wav": wav or "",
    })
    items = items[:KEEP]
    try:
        PATH.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return items


def slot_values(items: list | None = None) -> list:
    """SLOTS triples of (wav, label, visible), newest first."""
    items = load() if items is None else items
    out = []
    for i in range(SLOTS):
        if i < len(items):
            it = items[i]
            wav = it.get("wav") or ""
            ok = bool(wav) and Path(wav).exists()
            clock = (it.get("ts") or "")[-5:]
            label = f"{i + 1} · {it.get('voice') or 'صوت'} · {clock}"
            out.append((wav if ok else None, label, ok))
        else:
            out.append((None, "", False))
    return out


def last_text() -> str:
    items = load()
    return items[0].get("text", "") if items else ""
