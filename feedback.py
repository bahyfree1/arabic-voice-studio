# -*- coding: utf-8 -*-
"""Tester feedback for Arabic Voice Studio.

Every note is written to feedback.jsonl next to the app (the master copy, it
never leaves the machine) and, when the internet is available, also posted to a
small relay topic so the developer can read it without touching this PC.

The relay is ntfy.sh: no account, no sign-up, the topic name is the only secret.
Messages there are kept about 12 hours, so the local file is the real record and
the "أعد إرسال الكل" button pushes everything again if a note was missed.

Config lives in feedback_config.json:
    {"topic": "avs-fb-xxxx", "enabled": true, "title": "Arabic Voice Studio"}
"""

from __future__ import annotations

import csv
import io
import json
import os
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
LOG = ROOT / "feedback.jsonl"
CONFIG_PATH = ROOT / "feedback_config.json"

# No topic is shipped: set AVS_FEEDBACK_TOPIC (any ntfy.sh topic you choose) to
# switch the relay on, or put "topic" in feedback_config.json. Without it, notes
# are only written to feedback.jsonl on this machine.
DEFAULT_CONFIG = {
    "topic": os.environ.get("AVS_FEEDBACK_TOPIC", ""),
    "enabled": bool(os.environ.get("AVS_FEEDBACK_TOPIC")),
    "title": "Arabic Voice Studio",
}


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return {**DEFAULT_CONFIG, **data}
        except Exception:
            pass
    save_config(DEFAULT_CONFIG)
    return dict(DEFAULT_CONFIG)


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")


def _post(cfg: dict, text: str, tags: str = "speech_balloon") -> bool:
    """Best-effort publish to the relay. Never raises: offline is normal."""
    if not cfg.get("enabled") or not cfg.get("topic"):
        return False
    url = f"https://ntfy.sh/{quote(cfg['topic'])}"
    req = Request(url, data=text.encode("utf-8"), method="POST")
    req.add_header("Title", cfg.get("title", "Arabic Voice Studio"))
    req.add_header("Tags", tags)
    try:
        with urlopen(req, timeout=8) as resp:
            return 200 <= resp.status < 300
    except Exception:
        return False


def add(comment: str, name: str = "", page: str = "", voice: str = "") -> dict:
    comment = (comment or "").strip()
    if not comment:
        raise ValueError("اكتب الملاحظة الأول")
    item = {
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "name": (name or "").strip(),
        "page": page or "",
        "voice": voice or "",
        "comment": comment,
    }
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")
    cfg = load_config()
    body = (f"[{item['page'] or 'عام'}] {item['name'] or 'بدون اسم'}"
            + (f" · {item['voice']}" if item["voice"] else "")
            + f"\n{item['comment']}")
    item["sent"] = _post(cfg, body)
    return item


def all_items() -> list:
    if not LOG.exists():
        return []
    items = []
    for line in LOG.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            items.append(json.loads(line))
        except Exception:
            continue
    return items


def as_text(limit: int = 200) -> str:
    items = all_items()[-limit:]
    if not items:
        return "مفيش ملاحظات لسه."
    lines = []
    for it in reversed(items):
        head = " · ".join(filter(None, [it.get("ts", ""), it.get("name", ""),
                                        it.get("page", ""), it.get("voice", "")]))
        lines.append(f"{head}\n{it.get('comment','')}")
    return "\n\n".join(lines)


def as_csv() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time", "name", "page", "voice", "comment"])
    for it in all_items():
        w.writerow([it.get("ts", ""), it.get("name", ""), it.get("page", ""),
                    it.get("voice", ""), it.get("comment", "")])
    return buf.getvalue()


def resend_all() -> tuple:
    """Push every stored note to the relay again; returns (sent, total)."""
    cfg = load_config()
    items = all_items()
    sent = 0
    for it in items:
        body = (f"[{it.get('page','')}] {it.get('name') or 'بدون اسم'}"
                + (f" · {it.get('voice')}" if it.get("voice") else "")
                + f"\n{it.get('comment','')}\n({it.get('ts','')})")
        if _post(cfg, body, tags="repeat"):
            sent += 1
    return sent, len(items)


def csv_path() -> Path:
    path = ROOT / "feedback.csv"
    path.write_text("\ufeff" + as_csv(), encoding="utf-8")
    return path
