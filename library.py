# -*- coding: utf-8 -*-
"""Voice library for Arabic Voice Studio (Phase 1).

One saved voice = one profile in voice_library.json plus its reference audio and
a 3-second preview in the library/ folder. The profile keeps everything needed to
reproduce a take: engine, dialect, speed, seed, exaggeration/cfg, tashkeel flag,
plus a pronunciation dictionary and the licence label.

Nothing here loads a TTS model, so the library works even when no engine is
installed (the UI stays usable and the MOCK engine can render previews).
"""

from __future__ import annotations

import json
import random
import re
import shutil
import time
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LIB_DIR = ROOT / "library"
PREVIEW_DIR = LIB_DIR / "previews"
DB_PATH = ROOT / "voice_library.json"

LIB_DIR.mkdir(exist_ok=True)
PREVIEW_DIR.mkdir(exist_ok=True)

AGE_BANDS = {
    "6-9": "طفل ٦-٩",
    "10-12": "طفل ١٠-١٢",
    "teen": "مراهق ١٣-١٥",
    "young": "شاب ١٨-٢٥",
    "adult": "كبير ٢٥-٤٥",
    "mature": "مسنّ ٤٥+",
}
GENDERS = {"female": "بنت/ست", "male": "ولد/راجل"}
DIALECTS = {"MSA": "فصحى", "EGY": "مصري", "UNK": "غير محدّد"}
LICENCES = {
    "commercial": "مسموح تجاري",
    "noncommercial": "تجارب فقط (غير تجاري)",
    "unknown": "ترخيص غير معروف",
}
KINDS = {
    "recorded": "مستنسخ من تسجيل",
    "designed": "مصمّم من وصف",
    "builtin": "مرفق مع الأداة",
}
ENGINES = {"habibi": "Habibi", "silma": "SILMA", "ice": "ICE-012", "mock": "MOCK"}


# ------------------------------------------------------------------ storage

def _blank() -> list:
    return []


def load_db() -> list:
    if not DB_PATH.exists():
        return _blank()
    try:
        data = json.loads(DB_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else _blank()
    except Exception:
        return _blank()


def save_db(items: list) -> None:
    DB_PATH.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def _slug(text: str) -> str:
    text = (text or "").strip().lower()
    text = re.sub(r"[^\w\u0600-\u06FF\-]+", "-", text)
    return text.strip("-")[:40] or "voice"


def new_id(name: str) -> str:
    base = _slug(name)
    existing = {p["id"] for p in load_db()}
    candidate, n = base, 2
    while candidate in existing:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def get(profile_id: str):
    for p in load_db():
        if p["id"] == profile_id:
            return p
    return None


def upsert(profile: dict) -> dict:
    items = load_db()
    for i, p in enumerate(items):
        if p["id"] == profile["id"]:
            items[i] = {**p, **profile}
            save_db(items)
            return items[i]
    items.append(profile)
    save_db(items)
    return profile


def remove(profile_id: str) -> bool:
    """Soft delete: the profile leaves the list and its files move to library/_deleted."""
    items = load_db()
    keep, gone = [], None
    for p in items:
        (keep if p["id"] != profile_id else []).append(p) if p["id"] != profile_id else None
        if p["id"] == profile_id:
            gone = p
    if not gone:
        return False
    trash = LIB_DIR / "_deleted"
    trash.mkdir(exist_ok=True)
    for key in ("ref_wav", "preview_wav"):
        path = gone.get(key)
        if path and Path(path).exists():
            try:
                shutil.move(str(path), str(trash / Path(path).name))
            except Exception:
                pass
    save_db(keep)
    return True


# ------------------------------------------------------------------ audio helpers

def analyse_wav(path: str) -> dict:
    """Cheap, model-free checks on a reference clip before saving it."""
    info = {"ok": False, "reason": "", "seconds": 0.0, "sample_rate": 0,
            "peak": 0.0, "rms": 0.0, "clipped": False, "silent_head": 0.0}
    try:
        import numpy as np
        import soundfile as sf
        data, sr = sf.read(str(path))
        if getattr(data, "ndim", 1) > 1:
            data = data.mean(axis=1)
        data = np.asarray(data, dtype="float32")
        info["sample_rate"] = int(sr)
        info["seconds"] = round(len(data) / sr, 2) if sr else 0.0
        if len(data):
            info["peak"] = round(float(np.abs(data).max()), 3)
            info["rms"] = round(float(np.sqrt((data ** 2).mean())), 4)
            info["clipped"] = info["peak"] >= 0.999
            thresh = max(info["rms"] * 2.0, 0.01)
            loud = np.where(np.abs(data) > thresh)[0]
            info["silent_head"] = round(float(loud[0] / sr), 2) if len(loud) else info["seconds"]
    except Exception as exc:  # noqa: BLE001
        info["reason"] = f"تعذّر قراءة الملف: {exc}"
        return info

    if info["seconds"] < 3:
        info["reason"] = "المقطع قصير جدًا — ١٠ لـ٦٠ ثانية أفضل."
    elif info["seconds"] > 90:
        info["reason"] = "المقطع طويل — الأفضل ١٠ لـ٦٠ ثانية."
    elif info["rms"] < 0.005:
        info["reason"] = "الصوت واطي جدًا — سجّل أقرب للميكروفون."
    elif info["clipped"]:
        info["reason"] = "الصوت فيه قصّ (distortion) — قلّل مستوى التسجيل وأعد التسجيل."
    else:
        info["ok"] = True
        info["reason"] = "المقطع مناسب."
    return info


def trim_reference(src: str, dest: Path, keep_head_s: float = 0.15) -> Path:
    """Trim silence at both ends, normalise the peak and save a clean reference."""
    import numpy as np
    import soundfile as sf
    data, sr = sf.read(str(src))
    if getattr(data, "ndim", 1) > 1:
        data = data.mean(axis=1)
    data = np.asarray(data, dtype="float32")
    rms = float(np.sqrt((data ** 2).mean())) if len(data) else 0.0
    thresh = max(rms * 0.5, 0.005)
    loud = np.where(np.abs(data) > thresh)[0]
    if len(loud):
        start = max(0, int(loud[0] - keep_head_s * sr))
        end = min(len(data), int(loud[-1] + keep_head_s * sr))
        data = data[start:end]
    peak = float(np.abs(data).max()) if len(data) else 0.0
    if peak > 0.95:
        data = data * (0.95 / peak)
    dest.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(dest), data, sr)
    return dest


# ------------------------------------------------------------------ profiles

def add_profile(name_ar: str, *, kind: str = "recorded", engine: str = "habibi",
                age_band: str = "10-12", gender: str = "female", dialect: str = "MSA",
                licence: str = "unknown", licence_note: str = "", character: str = "",
                notes: str = "", ref_audio: str | None = None, ref_text: str = "",
                params: dict | None = None) -> dict:
    pid = new_id(name_ar)
    ref_wav = None
    if ref_audio:
        dest = LIB_DIR / f"{pid}.wav"
        trim_reference(ref_audio, dest)
        ref_wav = str(dest)
    profile = {
        "id": pid,
        "name_ar": name_ar.strip() or pid,
        "character": character.strip(),
        "kind": kind,
        "engine": engine,
        "age_band": age_band,
        "gender": gender,
        "dialect": dialect,
        "licence": licence,
        "licence_note": licence_note.strip(),
        "ref_wav": ref_wav,
        "ref_txt": (ref_text or "").strip(),
        "params": {
            "speed": 1.0, "seed": -1, "dialect_id": dialect,
            "tashkeel": True, "num_step": 32, "cfg_weight": 0.5, "exaggeration": 0.5,
            **(params or {}),
        },
        "pron_dict": {},
        "preview_wav": None,
        "notes": notes.strip(),
        "created": time.strftime("%Y-%m-%d %H:%M"),
    }
    return upsert(profile)


def update_profile(profile_id: str, **fields) -> dict | None:
    p = get(profile_id)
    if not p:
        return None
    p.update({k: v for k, v in fields.items() if v is not None})
    return upsert(p)


def set_params(profile_id: str, **params) -> dict | None:
    p = get(profile_id)
    if not p:
        return None
    p.setdefault("params", {}).update(params)
    return upsert(p)


def set_preview(profile_id: str, preview_path: str) -> dict | None:
    return update_profile(profile_id, preview_wav=str(preview_path))


def as_engine_voice(profile: dict) -> dict:
    """Shape a profile the way engines.synthesize() expects a reference voice."""
    return {"name": profile["id"], "wav": profile.get("ref_wav") or "",
            "txt": profile.get("ref_txt") or ""}


def parse_pron_dict(text: str) -> dict:
    """'كلمة=نُطق' per line -> dict."""
    out = {}
    for line in (text or "").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k.strip():
                out[k.strip()] = v.strip()
    return out


def format_pron_dict(d: dict) -> str:
    return "\n".join(f"{k}={v}" for k, v in (d or {}).items())


def apply_pron_dict(text: str, d: dict) -> str:
    for k, v in (d or {}).items():
        text = text.replace(k, v)
    return text


# ------------------------------------------------------------------ migration

BUILTIN_LICENCES = {
    "female-ar": ("commercial", "SILMA TTS (Apache-2.0) — صوت مرفق مع النموذج"),
    "child-girl-6": ("commercial", "SpeechOcean762 / OpenSLR SLR101 (CC BY 4.0)"),
    "child-boy-6": ("commercial", "SpeechOcean762 / OpenSLR SLR101 (CC BY 4.0)"),
    "child-girl-10": ("commercial", "SpeechOcean762 / OpenSLR SLR101 (CC BY 4.0)"),
    "child-boy-15": ("commercial", "SpeechOcean762 / OpenSLR SLR101 (CC BY 4.0)"),
}

BUILTIN_NAMES = {
    "female-ar": ("ست فصحى (مرفق)", "adult", "female", "MSA"),
    "child-girl-6": ("بنت ٦ سنين (مرفق)", "6-9", "female", "MSA"),
    "child-boy-6": ("ولد ٦ سنين (مرفق)", "6-9", "male", "MSA"),
    "child-girl-10": ("بنت ١٠ سنين (مرفق)", "10-12", "female", "MSA"),
    "child-boy-15": ("ولد ١٥ سنة (مرفق)", "teen", "male", "MSA"),
}


def migrate_voices_dir(voices_dir: Path) -> int:
    """Import every voices/<name>.wav + .txt pair that is not in the library yet."""
    added = 0
    known = {p["id"] for p in load_db()}
    for wav in sorted(Path(voices_dir).glob("*.wav")):
        name = wav.stem
        txt = wav.with_suffix(".txt")
        if not txt.exists() or name in known:
            continue
        label, age_band, gender, dialect = BUILTIN_NAMES.get(
            name, (name, "adult", "female", "MSA"))
        licence, note = BUILTIN_LICENCES.get(name, ("unknown", ""))
        upsert({
            "id": name, "name_ar": label, "character": "", "kind": "builtin",
            "engine": "habibi", "age_band": age_band, "gender": gender,
            "dialect": dialect, "licence": licence, "licence_note": note,
            "ref_wav": str(wav), "ref_txt": txt.read_text(encoding="utf-8").strip(),
            "params": {"speed": 1.0, "seed": -1, "dialect_id": dialect, "tashkeel": True,
                       "num_step": 32, "cfg_weight": 0.5, "exaggeration": 0.5},
            "pron_dict": {}, "preview_wav": None, "notes": "",
            "created": time.strftime("%Y-%m-%d %H:%M"),
        })
        added += 1
    return added


# ------------------------------------------------------------------ rendering

_BADGE = {
    "commercial": ("#0f7b3f", "مسموح تجاري"),
    "noncommercial": ("#a3540a", "تجارب فقط"),
    "unknown": ("#5a5f66", "ترخيص غير معروف"),
}


def _esc(text: str) -> str:
    return (str(text or "")
            .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def cards_html(items: list) -> str:
    """A grid of voice cards (display only; selection happens in the dropdown)."""
    if not items:
        return ("<div class='avs-empty'>مفيش أصوات في المكتبة بعد. "
                "استخدم «إضافة صوت» تحت.</div>")
    cards = []
    for p in items:
        colour, badge = _BADGE.get(p.get("licence", "unknown"), _BADGE["unknown"])
        meta = " · ".join(filter(None, [
            AGE_BANDS.get(p.get("age_band"), ""),
            GENDERS.get(p.get("gender"), ""),
            DIALECTS.get(p.get("dialect"), ""),
        ]))
        name = p.get("name_ar") or p.get("id", "")
        initials = (name.strip()[:1] or "♪")
        preview = ("عينة جاهزة" if p.get("preview_wav") and Path(p["preview_wav"]).exists()
                   else "بدون عينة")
        cards.append(f"""
        <div class="avs-card">
          <div class="avs-top">
            <div class="avs-ava">{_esc(initials)}</div>
            <div>
              <div class="avs-name">{_esc(name)}</div>
              <div class="avs-meta">{_esc(meta)}</div>
            </div>
          </div>
          <div class="avs-sub">{_esc(KINDS.get(p.get('kind'), p.get('kind','')))} · {_esc(ENGINES.get(p.get('engine'), p.get('engine','')))}</div>
          <div class="avs-row">
            <span class="avs-badge" style="background:{colour}">{badge}</span>
            <span class="avs-preview">{preview}</span>
          </div>
        </div>""")
    return "<div class='avs-grid'>" + "".join(cards) + "</div>"


LIBRARY_CSS = """
.avs-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr)); gap: 12px; }
.avs-card { border: 1px solid #e3e6ea; border-radius: 14px; padding: 12px 14px; background: #fff;
            box-shadow: 0 1px 2px rgba(16,24,40,.06); }
.avs-name { font-weight: 700; font-size: 1.02rem; margin-bottom: 4px; }
.avs-meta { color: #475467; font-size: .9rem; margin-bottom: 4px; }
.avs-sub { color: #667085; font-size: .8rem; margin-bottom: 8px; }
.avs-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.avs-badge { color: #fff; border-radius: 999px; padding: 2px 10px; font-size: .72rem; }
.avs-preview { color: #667085; font-size: .72rem; }
.avs-empty { color: #667085; padding: 14px; border: 1px dashed #d0d5dd; border-radius: 12px; }
"""


def summary_row(p: dict) -> list:
    return [
        p.get("name_ar", ""),
        AGE_BANDS.get(p.get("age_band"), ""),
        GENDERS.get(p.get("gender"), ""),
        DIALECTS.get(p.get("dialect"), ""),
        KINDS.get(p.get("kind"), ""),
        ENGINES.get(p.get("engine"), ""),
        LICENCES.get(p.get("licence"), ""),
    ]


def summary_table(items: list) -> list:
    header = ["الصوت", "العمر", "النوع", "اللهجة", "النوع", "المحرك", "الترخيص"]
    return [header] + [summary_row(p) for p in items]


def random_seed() -> int:
    return random.randint(1, 999_999)
