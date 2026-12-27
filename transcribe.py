# -*- coding: utf-8 -*-
"""Offline transcription for Arabic Voice Studio (faster-whisper).

Everything runs on this machine: no API key, no upload, no account. The model
weights are downloaded once on first use (like the TTS models) and then work
with the network off.

faster-whisper decodes audio and video through PyAV, so an .mp4 or .mov file
works as it is; there is no separate ffmpeg step.
"""

from __future__ import annotations

from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
OUT_DIR = PROJECT_DIR / "outputs"
OUT_DIR.mkdir(exist_ok=True)

# size -> label shown in the UI
SIZES = {
    "small": "صغير — أسرع، دقة أقل",
    "medium": "متوسط — توازن",
    "large-v3": "كبير — أدق، أبطأ",
}

# language -> label. None means "detect".
LANGUAGES = {
    "ar": "عربي",
    "auto": "اكتشف اللغة تلقائيًا",
}

_models: dict = {}


def available() -> bool:
    """True when faster-whisper is installed."""
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _has_cuda() -> bool:
    try:
        import torch
        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001
        return False


def load_model(size: str = "medium"):
    """Load (and cache) one faster-whisper model on the best device we have."""
    from faster_whisper import WhisperModel

    device = "cuda" if _has_cuda() else "cpu"
    compute = "int8_float16" if device == "cuda" else "int8"
    key = (size, device, compute)
    if key not in _models:
        _models[key] = WhisperModel(size, device=device, compute_type=compute)
    return _models[key]


def _clock(seconds: float) -> str:
    """00:00:00,000 as SRT wants it."""
    seconds = max(0.0, float(seconds or 0.0))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = int(seconds % 60)
    ms = int(round((seconds - int(seconds)) * 1000))
    if ms >= 1000:
        ms, s = 0, s + 1
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def to_srt(rows: list) -> str:
    """rows: [{'index','start','end','text'}] -> SRT text."""
    out = []
    for i, r in enumerate(rows, 1):
        out.append(str(i))
        out.append(f"{_clock(r['start'])} --> {_clock(r['end'])}")
        out.append(r["text"].strip())
        out.append("")
    return "\n".join(out)


def transcribe(path: str, size: str = "medium", language: str = "ar",
               on_progress=None):
    """Transcribe one audio or video file.

    Returns (plain_text, rows, info). on_progress(done_seconds, total_seconds)
    is called for each segment so the UI can show how far along it is.
    """
    model = load_model(size)
    lang = None if (not language or language == "auto") else language
    segments, info = model.transcribe(
        str(path),
        language=lang,
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 400},
    )
    total = float(getattr(info, "duration", 0.0) or 0.0)
    rows, lines = [], []
    for seg in segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        rows.append({"index": len(rows) + 1, "start": seg.start, "end": seg.end, "text": text})
        lines.append(text)
        if on_progress:
            try:
                on_progress(float(seg.end), total)
            except Exception:  # noqa: BLE001
                pass
    return " ".join(lines).strip(), rows, info


def write_srt(rows: list, name: str = "transcript") -> str:
    """Write an .srt next to the other outputs and return its path."""
    safe = "".join(ch for ch in (name or "transcript") if ch.isalnum() or ch in "-_") or "transcript"
    path = OUT_DIR / f"{safe}.srt"
    path.write_text(to_srt(rows), encoding="utf-8")
    return str(path)


def write_txt(text: str, name: str = "transcript") -> str:
    safe = "".join(ch for ch in (name or "transcript") if ch.isalnum() or ch in "-_") or "transcript"
    path = OUT_DIR / f"{safe}.txt"
    path.write_text(text or "", encoding="utf-8")
    return str(path)
