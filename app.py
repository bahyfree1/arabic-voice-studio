# -*- coding: utf-8 -*-
"""Arabic Voice Studio: paste Arabic text, review the tashkeel, pick a voice, get audio.

Run:  python app.py   (then open http://127.0.0.1:7860)

Screens:
  1. التوليد        - text, tashkeel review, voice cards, generate, result, last takes.
  2. مكتبة الأصوات  - saved voice profiles with age, dialect, licence badge,
                     a 3-second preview, per-voice settings and a pronunciation
                     dictionary. Voices are stored in voice_library.json and
                     library/, so they survive restarts and can be reused.
  3. الملاحظات      - everything testers wrote in the feedback box.
  4. عن الأداة      - where things are stored, licensing and consent notes.
"""

from pathlib import Path

import gradio as gr

import engines
import feedback
import history
import library
import studio
import transcribe
from tashkeel_utils import vocalize

ROOT = Path(__file__).resolve().parent
VOICES_DIR = ROOT / "voices"
ASSETS = ROOT / "assets"

# Import the bundled voices/ folder into the library once, so the picker and
# the library show the same list.
try:
    library.migrate_voices_dir(VOICES_DIR)
except Exception as exc:  # noqa: BLE001
    print("library migration skipped:", exc)


def _fonts_css() -> str:
    """The bundled Arabic font, inlined so the app looks the same offline."""
    try:
        return (ASSETS / "fonts.css").read_text(encoding="utf-8")
    except Exception:  # noqa: BLE001
        return ""


# ------------------------------------------------------------------ helpers

def voice_items():
    return library.load_db()


def choices():
    return [(p.get("name_ar") or p["id"], p["id"]) for p in voice_items()]


def first_voice():
    items = voice_items()
    return items[0]["id"] if items else None


def voice_card_choices(search: str = "", dialect: str = "", age: str = "") -> list:
    """Choices for the voice picker: name on the first line, facts on the second."""
    q = (search or "").strip().lower()
    out = []
    for p in voice_items():
        if dialect and p.get("dialect") != dialect:
            continue
        if age and p.get("age_band") != age:
            continue
        name = p.get("name_ar") or p["id"]
        if q and q not in name.lower() and q not in str(p.get("id", "")).lower():
            continue
        meta = " · ".join(filter(None, [
            library.AGE_BANDS.get(p.get("age_band"), ""),
            library.DIALECTS.get(p.get("dialect"), ""),
            library.LICENCES.get(p.get("licence"), ""),
        ]))
        out.append((f"{name}\n{meta}", p["id"]))
    return out


def filter_voices(search, dialect, age, current=None):
    opts = voice_card_choices(search, dialect, age)
    ids = [c[1] for c in opts]
    value = current if current in ids else (ids[0] if ids else None)
    return gr.Radio(choices=opts, value=value)


def refresh_radio(current=None):
    return filter_voices("", "", "", current)


def dropdown_update(value=None):
    items = voice_items()
    value = value or (items[0]["id"] if items else None)
    return gr.Dropdown(choices=choices(), value=value)


def cards_md():
    return library.cards_html(voice_items())


def status(text):
    return f"**{text}**"


def count_chars(text):
    n = len((text or "").strip())
    seconds = round(n / 14) if n else 0
    return (f'<div class="counter">{n:,} حرف · حوالي {seconds} ثانية صوت</div>'
            .replace(",", "٬"))


def selected_meta(voice_id):
    p = library.get(voice_id) if voice_id else None
    if not p:
        return ('<div class="sel-meta muted">مفيش صوت مختار — ضيف صوت من المكتبة الأول.</div>')
    bits = [library.AGE_BANDS.get(p.get("age_band"), ""),
            library.DIALECTS.get(p.get("dialect"), ""),
            library.KINDS.get(p.get("kind"), "")]
    engine = library.ENGINES.get(p.get("engine"), p.get("engine", ""))
    note = (p.get("licence_note") or "").strip()
    has_preview = bool(p.get("preview_wav")) and Path(p["preview_wav"]).exists()
    return (
        '<div class="sel-meta">'
        f'<span class="sel-name">{p.get("name_ar") or p["id"]}</span>'
        f'<span class="sel-facts">{" · ".join(b for b in bits if b)} · محرك {engine}</span>'
        f'{f"<span class=sel-note>{note}</span>" if note else ""}'
        f'<span class="sel-note">{"عينة محفوظة جاهزة" if has_preview else "لسه مفيش عينة محفوظة"}</span>'
        '</div>'
    )


# ------------------------------------------------------------------ tashkeel

def do_tashkeel(text):
    if not text.strip():
        return ""
    return vocalize(text)


# ------------------------------------------------------------------ generate

ICE_GENDERS = {"ولد": "male", "بنت": "female"}
ICE_AGES = {"طفل (٦-٩ سنين)": "child", "مراهق (١٣-١٥ سنة)": "teenager",
            "شاب": "young adult", "كبير": "middle-aged"}


def do_synthesize(engine_key, voice_id, text, dialect, speed, seed,
                  ice_gender, ice_age, profile, progress=gr.Progress()):
    if not text.strip():
        raise gr.Error("اكتب النص الأول")
    progress(0.1, desc="بيتم التوليد...")
    seed_val = None if seed is None or int(seed) < 0 else int(seed)
    if engine_key in engines.TEXT_ONLY_ENGINES:
        instruct = engines.build_ice_instruct(ICE_GENDERS[ice_gender], ICE_AGES[ice_age])
        out = engines.synthesize(engine_key, None, text, dialect, speed, instruct=instruct)
    else:
        profile_data = library.get(voice_id) if voice_id else None
        if not profile_data:
            raise gr.Error("اختار صوت من المكتبة الأول")
        if not profile_data.get("ref_wav"):
            raise gr.Error(f"الصوت '{profile_data.get('name_ar')}' ملوش تسجيل مرجعي")
        text = library.apply_pron_dict(text, profile_data.get("pron_dict") or {})
        out = engines.synthesize(engine_key, library.as_engine_voice(profile_data),
                                 text, dialect, speed, seed=seed_val)
        import voice_profiles
        voice_profiles.apply_profile(out, profile)
        # remember the settings on the profile so the same take can be repeated
        try:
            library.set_params(voice_id, engine=engine_key, dialect=dialect,
                               speed=float(speed), seed=int(seed) if seed is not None else -1)
        except Exception:  # noqa: BLE001
            pass
    progress(1.0, desc="خلص")
    if engine_key in engines.TEXT_ONLY_ENGINES:
        note = f"اتولّد بمحرك {engines.ENGINES[engine_key][0]} — {ice_gender}، {ice_age}"
    else:
        p_name = (library.get(voice_id) or {}).get("name_ar", voice_id)
        note = (f"اتولّد بصوت **{p_name}** — {engines.ENGINES[engine_key][0]}، لهجة {dialect}، "
                f"سرعة {speed}، بذرة {seed_val if seed_val is not None else 'عشوائية'}")
    return gr.update(value=out, visible=True), note, gr.update(visible=False)


def push_history(audio_path, text, voice_id, engine_key):
    """Record the take and refresh the five history players."""
    if not audio_path:
        return [gr.update() for _ in range(history.SLOTS)]
    p = library.get(voice_id) or {}
    label = engines.ENGINES.get(engine_key, (engine_key, ""))[0]
    history.add(text, voice=p.get("name_ar") or (voice_id or ""), engine=label, wav=audio_path)
    ups = []
    for value, slot_label, visible in history.slot_values():
        ups.append(gr.update(value=value, label=slot_label, visible=visible))
    return ups


def restore_last_text():
    text = history.last_text()
    if not text:
        raise gr.Error("مفيش توليدات سابقة")
    return text


def do_ab(engine_key, voice_a, voice_b, text, dialect, speed, seed, progress=gr.Progress()):
    if not text.strip():
        raise gr.Error("اكتب النص الأول")
    if not voice_a or not voice_b:
        raise gr.Error("اختار صوتين للمقارنة")
    outs = []
    for vid in (voice_a, voice_b):
        p = library.get(vid)
        if not p:
            continue
        progress(0.3 if not outs else 0.7, desc=f"بيتولّد: {p.get('name_ar')}")
        outs.append(engines.synthesize(engine_key, library.as_engine_voice(p),
                                       library.apply_pron_dict(text, p.get("pron_dict") or {}),
                                       dialect, speed,
                                       seed=None if seed is None or int(seed) < 0 else int(seed)))
    if len(outs) < 2:
        raise gr.Error("مقدرتش أولّد النسختين")
    return outs[0], outs[1]


def lock_seed():
    value = library.random_seed()
    return value, status(f"البذرة مقفولة على {value} — نفس النص هيطلع بنفس الصوت كل مرة")


# ------------------------------------------------------------------ library tab

DETAIL_FIELDS = ["name", "age", "gender", "dialect", "engine", "licence", "licence_note",
                 "character", "notes", "ref_txt", "pron", "preview", "ref_audio"]


def on_select(voice_id):
    p = library.get(voice_id) if voice_id else None
    if not p:
        return [gr.update() for _ in DETAIL_FIELDS]
    preview = p.get("preview_wav")
    if preview and not Path(preview).exists():
        preview = None
    return [
        p.get("name_ar", ""),
        p.get("age_band", "10-12"),
        p.get("gender", "female"),
        p.get("dialect", "MSA"),
        p.get("engine", "habibi"),
        p.get("licence", "unknown"),
        p.get("licence_note", ""),
        p.get("character", ""),
        p.get("notes", ""),
        p.get("ref_txt", ""),
        library.format_pron_dict(p.get("pron_dict") or {}),
        preview,
        p.get("ref_wav"),
    ]


def save_details(voice_id, name, age, gender, dialect, engine_key, licence, licence_note,
                 character, notes, ref_txt, pron_text, ref_audio):
    if not voice_id:
        raise gr.Error("اختار صوت الأول")
    fields = dict(name_ar=name, age_band=age, gender=gender, dialect=dialect,
                  engine=engine_key, licence=licence, licence_note=licence_note,
                  character=character, notes=notes, ref_txt=ref_txt,
                  pron_dict=library.parse_pron_dict(pron_text))
    if ref_audio:
        info = library.analyse_wav(ref_audio)
        if not info["ok"]:
            raise gr.Error(f"التسجيل الجديد مش صالح: {info['reason']}")
        dest = library.LIB_DIR / f"{voice_id}.wav"
        library.trim_reference(ref_audio, dest)
        fields["ref_wav"] = str(dest)
    library.update_profile(voice_id, **fields)
    return cards_md(), dropdown_update(voice_id), status("اتحفظ")


def add_voice(name, kind, age, gender, dialect, engine_key, licence, licence_note,
              character, ref_audio, ref_text):
    if not name or not name.strip():
        raise gr.Error("اكتب اسم للصوت")
    if not ref_audio:
        raise gr.Error("ارفع أو سجّل مقطع ١٠ لـ٦٠ ثانية")
    if not ref_text or not ref_text.strip():
        raise gr.Error("اكتب الكلام اللي اتقال في التسجيل بالظبط")
    info = library.analyse_wav(ref_audio)
    if not info["ok"]:
        raise gr.Error(f"المقطع مش صالح: {info['reason']}")
    p = library.add_profile(name, kind=kind, engine=engine_key, age_band=age,
                            gender=gender, dialect=dialect, licence=licence,
                            licence_note=licence_note, character=character,
                            ref_audio=ref_audio, ref_text=ref_text)
    return cards_md(), dropdown_update(p["id"]), status(f"اتضاف: {p['name_ar']}"), None


def check_clip(ref_audio):
    if not ref_audio:
        return status("ارفع مقطع الأول")
    info = library.analyse_wav(ref_audio)
    mark = "✅" if info["ok"] else "⚠️"
    return status(f"{mark} {info['reason']} — المدة {info['seconds']} ثانية، "
                  f"أعلى مستوى {info['peak']}, متوسط {info['rms']}")


def make_preview(voice_id, engine_key, sample_text):
    if not voice_id:
        raise gr.Error("اختار صوت الأول")
    p = library.get(voice_id)
    if not p or not p.get("ref_wav"):
        raise gr.Error("الصوت ملوش تسجيل مرجعي")
    text = (sample_text or "").strip() or "أهلًا بيكوا، ده صوتي في استوديو الصوت العربي."
    out = engines.synthesize(engine_key, library.as_engine_voice(p), text,
                             p.get("dialect", "MSA"), 1.0,
                             seed=None if (p.get("params", {}).get("seed", -1) or -1) < 0
                             else int(p["params"]["seed"]))
    library.set_preview(voice_id, out)
    return cards_md(), gr.update(value=out, visible=True), status("العينة اتعملت واتحفظت مع الصوت")


def delete_voice(voice_id):
    if not voice_id:
        raise gr.Error("اختار صوت الأول")
    p = library.get(voice_id)
    library.remove(voice_id)
    return cards_md(), dropdown_update(), status(f"اتشال من المكتبة: {p.get('name_ar') if p else voice_id}")


def use_voice(voice_id):
    if not voice_id:
        raise gr.Error("اختار صوت الأول")
    p = library.get(voice_id) or {}
    params = p.get("params", {})
    return (gr.Radio(choices=voice_card_choices(), value=voice_id),
            params.get("dialect", p.get("dialect", "MSA")),
            float(params.get("speed", 1.0) or 1.0),
            int(params.get("seed", -1) if params.get("seed") is not None else -1))


# ------------------------------------------------------------------ feedback

FEEDBACK_PAGES = ["التوليد", "التفريغ", "استوديو الصوت", "الحوار", "مكتبة الأصوات",
                  "الملاحظات", "عن الأداة", "حاجة تانية"]


def send_feedback(comment, name, page, voice_id):
    p = library.get(voice_id) or {}
    item = feedback.add(comment, name=name, page=page, voice=p.get("name_ar", ""))
    note = "شكرًا، الملاحظة اتسجلت" + (" واتبعتت" if item.get("sent") else " (هتتبعت لما النت يرجع)")
    return "", note, feedback.as_text()


def refresh_feedback():
    return feedback.as_text()


def resend_feedback():
    sent, total = feedback.resend_all()
    return f"اتبعت {sent} من {total} ملاحظة.", feedback.as_text()


def download_feedback():
    return str(feedback.csv_path())


# ------------------------------------------------------------------ UI

CSS = _fonts_css() + """
:root{
  --ink:#0f172a; --muted:#64748b; --line:#e5e9f0; --surface:#ffffff;
  --page:#f5f7fb; --accent:#4f46e5; --accent2:#7c6cf5; --soft:#eef0ff;
  --r:16px; --shadow:0 1px 2px rgba(15,23,42,.05), 0 10px 30px rgba(15,23,42,.05);
}
.gradio-container {
  --color-accent: #4f46e5; --color-accent-soft: #eef0ff;
  --slider-color: #4f46e5; --loader-color: #4f46e5;
  --primary-500: #4f46e5; --primary-600: #4338ca;
  --button-primary-background-fill: #4f46e5;
  --button-primary-background-fill-hover: #4338ca;
  --button-primary-text-color: #fff; --button-primary-border-color: transparent;
  --body-text-color: #0f172a; --body-text-color-subdued: #64748b;
  --border-color-primary: #e5e9f0; --border-color-accent: #4f46e5;
  --block-background-fill: #ffffff; --background-fill-primary: #ffffff;
  --block-label-text-color: #64748b; --block-title-text-color: #0f172a;
  --checkbox-background-color-selected: #4f46e5; --checkbox-border-color-selected: #4f46e5;
  --input-background-fill: #ffffff; --input-border-color: #e5e9f0;
}
html, body { background: var(--page) !important; }
.gradio-container {
  direction: rtl; text-align: right; background: var(--page);
  max-width: 1240px !important; margin: 0 auto; padding: 0 22px 56px !important;
  font-family: 'IBM Plex Sans Arabic', Tahoma, 'Segoe UI', sans-serif !important;
  color: var(--ink);
}
.gradio-container textarea, .gradio-container input, .gradio-container select,
.gradio-container button, .gradio-container label, .gradio-container span,
.gradio-container p, .gradio-container div { font-family: 'IBM Plex Sans Arabic', Tahoma, sans-serif; }
.gradio-container textarea, .gradio-container input { direction: rtl; text-align: right; }
footer, .built-with, div[class*="footer"] { display: none !important; }

/* ---------------- top bar ---------------- */
.topbar { align-items: center !important; gap: 14px; padding: 22px 0 12px;
          border-bottom: 1px solid var(--line); margin-bottom: 10px; }
.hero { display: flex; align-items: center; gap: 14px; flex: 1 1 auto; }
.hero > div { text-align: right; }
.hero-logo { width: 50px; height: 50px; border-radius: 15px; flex: 0 0 auto;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  display: grid; place-items: center; color: #fff; font-size: 23px;
  box-shadow: 0 10px 22px rgba(79,70,229,.28); }
.hero h1 { margin: 0; font-size: 1.4rem; font-weight: 700; letter-spacing: -.2px; }
.hero p { margin: 3px 0 0; color: var(--muted); font-size: .9rem; }
.topbar-actions { display: flex; align-items: center; justify-content: flex-start;
                  gap: 10px; min-width: 320px !important; flex-grow: 0 !important;
                  flex-wrap: nowrap !important; }
.topbar-actions .block { min-width: auto !important; }
.topbar-actions button { white-space: nowrap; }
.pill { display: inline-flex; align-items: center; gap: 7px; background: #ecfdf3;
  color: #067647; border: 1px solid #abefc6; border-radius: 999px;
  padding: 5px 13px; font-size: .8rem; font-weight: 600; white-space: nowrap; }
.pill .dot { width: 7px; height: 7px; border-radius: 50%; background: #17b26a; }

/* ---------------- tabs ---------------- */
.main-tabs .tab-wrapper { border: none !important; }
.main-tabs .tab-container[role="tablist"] {
  border: none !important; gap: 3px !important; background: #eceff5;
  padding: 5px !important; border-radius: 14px; display: inline-flex;
  margin: 16px 0 18px; width: auto !important; }
.main-tabs button[role="tab"] { border: none !important; background: transparent !important;
  border-radius: 10px !important; padding: 8px 18px !important; font-size: .92rem !important;
  font-weight: 600 !important; color: var(--muted) !important; box-shadow: none !important;
  margin: 0 !important; }
.main-tabs button[role="tab"]:hover { color: var(--ink) !important; }
.main-tabs button[role="tab"].selected { background: #fff !important; color: var(--ink) !important;
  box-shadow: 0 1px 3px rgba(15,23,42,.14) !important; }
.tabitem { padding-top: 4px !important; border: none !important; }

/* ---------------- cards ---------------- */
.card { background: var(--surface); border: 1px solid var(--line);
  border-radius: var(--r); padding: 18px; box-shadow: var(--shadow); gap: 12px !important; }
.sec { display: flex; align-items: baseline; justify-content: space-between;
       gap: 10px; margin: 0 0 4px; }
.sec-title { font-size: 1rem; font-weight: 700; }
.sec-hint { color: var(--muted); font-size: .82rem; }
.muted { color: var(--muted); }

/* ---------------- inputs ---------------- */
.big-text textarea { min-height: 200px !important; font-size: 1.05rem !important;
  line-height: 1.95 !important; border-radius: 14px !important;
  border: 1.5px solid var(--line) !important; padding: 14px 16px !important;
  background: #fbfcfe !important; }
.big-text textarea:focus { border-color: var(--accent) !important; background: #fff !important;
  box-shadow: 0 0 0 3px rgba(79,70,229,.12) !important; }
.review-text textarea { min-height: 120px !important; line-height: 1.95 !important;
  border-radius: 12px !important; font-size: 1rem !important; }
.counter { color: var(--muted); font-size: .78rem; margin: -6px 2px 0; }
.gradio-container .block { border: none; }
.gradio-container input[type=text], .gradio-container input[type=number],
.gradio-container select { border-radius: 11px !important; }
.gradio-container label > span { font-size: .82rem !important; color: var(--muted) !important;
  font-weight: 600 !important; }

/* ---------------- buttons ---------------- */
.big-gen { min-height: 54px !important; border-radius: 14px !important;
  font-size: 1.06rem !important; font-weight: 700 !important; color: #fff !important;
  background: linear-gradient(180deg, #5b52e8, #4f46e5) !important; border: none !important;
  box-shadow: 0 10px 24px rgba(79,70,229,.26) !important; margin-top: 4px; }
.big-gen:hover { filter: brightness(1.06); }
.ghost { background: #fff !important; border: 1px solid var(--line) !important;
  color: var(--ink) !important; box-shadow: none !important; border-radius: 11px !important;
  font-weight: 600 !important; min-width: 0 !important; padding: 8px 15px !important;
  font-size: .88rem !important; }
.ghost:hover { background: #f8fafc !important; border-color: #cbd5e1 !important; }
.tashkeel-btn { background: var(--soft) !important; border: 1px solid #dcdcff !important;
  color: #4338ca !important; border-radius: 11px !important; font-weight: 700 !important;
  min-height: 42px !important; box-shadow: none !important; }

/* ---------------- voice picker ---------------- */
.voice-pick { border: none !important; background: transparent !important; padding: 0 !important;
  direction: rtl !important; }
.voice-pick .wrap:not(.hide) { display: grid !important; gap: 10px;
  grid-template-columns: repeat(auto-fill, minmax(158px, 1fr));
  max-height: 320px; overflow-y: auto; padding: 2px; }

.voice-pick label { position: relative; display: block; line-height: 1.45;
  border: 1.5px solid var(--line) !important; border-radius: 14px !important;
  background: #fff !important; padding: 11px 13px !important; cursor: pointer;
  transition: border-color .14s ease, box-shadow .14s ease, background .14s ease; }
.voice-pick label:hover { border-color: #c7cbe0 !important;
  box-shadow: 0 6px 16px rgba(15,23,42,.07); }
.voice-pick input[type=radio] { position: absolute; opacity: 0; width: 0; height: 0; }
.voice-pick label:has(input:checked) { border-color: var(--accent) !important;
  background: var(--soft) !important; box-shadow: 0 0 0 3px rgba(79,70,229,.12) !important; }
.voice-pick label span { font-weight: 600 !important; font-size: .88rem !important;
  white-space: pre-line !important; color: var(--ink) !important; }
div.block:has(> button.label-wrap) { border: 1px solid var(--line) !important;
  border-radius: 14px !important; background: #fff !important; padding: 0 4px 6px !important; }
button.label-wrap { border: none !important; background: transparent !important;
  padding: 11px 12px !important; font-weight: 600 !important; font-size: .9rem !important;
  color: var(--ink) !important; }
button.label-wrap:hover { background: #f8fafc !important; border-radius: 12px !important; }
.sel-meta { display: flex; flex-direction: column; gap: 3px; background: #f8fafc;
  border: 1px solid var(--line); border-radius: 12px; padding: 10px 13px; }
.sel-name { font-weight: 700; font-size: .95rem; }
.sel-facts { color: var(--muted); font-size: .82rem; }
.sel-note { color: #8a93a5; font-size: .76rem; }

/* ---------------- result + history ---------------- */
.recorder .audio-container { height: 132px !important; min-height: 132px !important; }
.recorder button.upload-container { height: 132px !important; min-height: 132px !important; }
.recorder [data-testid="upload-text"] .or { display: none; }
.gradio-container .wrap-inner input, .gradio-container .secondary-wrap input,
.gradio-container input.border-none { padding-inline: 10px !important; }
.res-hint { color: var(--muted); font-size: .88rem; text-align: center;
  border: 1px dashed #d5dae4; border-radius: 14px; padding: 30px 14px; background: #fbfcfe; }
.hist-list { gap: 6px !important; padding-left: 2px; }
.nowrap-btn { white-space: nowrap !important; min-width: 150px !important; }
.small-audio audio, .hist-audio audio { height: 34px; }
.hist-audio { padding: 0 !important; background: transparent !important; }
.hist-audio label > span { font-size: .78rem !important; }
.hist-audio .block { padding: 0 !important; }

/* ---------------- feedback ---------------- */
.fb-panel { border-color: #dfe3ff !important;
  background: linear-gradient(180deg, #fbfbff, #ffffff) !important; margin: 12px 0 4px; }

/* ---------------- library cards ---------------- */
.avs-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(215px, 1fr));
  gap: 14px; }
.avs-card { border: 1px solid var(--line); border-radius: 16px; padding: 14px;
  background: #fff; box-shadow: var(--shadow); }
.avs-top { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.avs-ava { width: 40px; height: 40px; border-radius: 50%; flex: 0 0 auto;
  background: linear-gradient(135deg, #eef0ff, #dfe3ff); color: #4338ca;
  display: grid; place-items: center; font-weight: 700; font-size: 1.1rem;
  line-height: 1; }
.avs-name { font-weight: 700; font-size: .98rem; }
.avs-meta { color: var(--muted); font-size: .84rem; }
.avs-sub { color: #94a0b3; font-size: .78rem; margin-bottom: 9px; }
.avs-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; }
.avs-badge { color: #fff; border-radius: 999px; padding: 2px 10px; font-size: .72rem;
  font-weight: 600; }
.avs-preview { color: #94a0b3; font-size: .72rem; }
.avs-empty { color: var(--muted); padding: 18px; border: 1px dashed #d5dae4;
  border-radius: 14px; text-align: center; }

/* ---------------- notes ---------------- */
.notes-box textarea { font-size: .9rem !important; line-height: 1.8 !important;
  background: #fbfcfe !important; border-radius: 12px !important; }
.about-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
  gap: 14px; }
.about-card { border: 1px solid var(--line); border-radius: 16px; padding: 16px;
  background: #fff; box-shadow: var(--shadow); }
.about-card h3 { margin: 0 0 6px; font-size: .98rem; }
.about-card p { margin: 0; color: var(--muted); font-size: .86rem; line-height: 1.7; }
"""

# ------------------------------------------------------------------ transcription

TRANSCRIBE_MISSING = ("مكتبة faster-whisper مش متثبتة. شغّل install.bat تاني، "
                      "أو من داخل venv: pip install faster-whisper")


def _progress_cb(progress):
    def cb(done, total):
        try:
            frac = (done / total) if total else 0.5
            progress(min(0.95, 0.1 + 0.85 * frac), desc="بيفرّغ...")
        except Exception:  # noqa: BLE001
            pass
    return cb


def do_transcribe(file_path, size, language, progress=gr.Progress()):
    if not file_path:
        raise gr.Error("ارفع ملف صوت أو فيديو الأول")
    if not transcribe.available():
        raise gr.Error(TRANSCRIBE_MISSING)
    progress(0.05, desc="بيحمّل موديل التفريغ...")
    text, rows, info = transcribe.transcribe(file_path, size=size, language=language,
                                             on_progress=_progress_cb(progress))
    if not text:
        return "", None, None, status("مفيش كلام اتقرأ في الملف ده")
    stem = Path(file_path).stem
    srt_path = transcribe.write_srt(rows, stem)
    txt_path = transcribe.write_txt(text, stem)
    minutes = float(getattr(info, "duration", 0.0) or 0.0) / 60.0
    lang = getattr(info, "language", "") or ""
    return (text, srt_path, txt_path,
            status(f"خلص: {len(rows)} سطر، {minutes:.1f} دقيقة، اللغة {lang}"))


def do_transcribe_ref(ref_audio, progress=gr.Progress()):
    """Fill the reference transcript of a new voice from the clip itself."""
    if not ref_audio:
        raise gr.Error("سجّل أو ارفع المقطع الأول")
    if not transcribe.available():
        raise gr.Error(TRANSCRIBE_MISSING)
    progress(0.05, desc="بيحمّل موديل التفريغ...")
    text, _rows, _info = transcribe.transcribe(ref_audio, size="medium", language="ar",
                                              on_progress=_progress_cb(progress))
    if not text:
        raise gr.Error("مفيش كلام اتقرأ في المقطع، اكتب النص بإيدك")
    return text, status("اتفرّغ — راجعه وصلّح اللي غلط قبل ما تحفظ الصوت")


def send_to_generation(text):
    if not text or not text.strip():
        raise gr.Error("مفيش نص")
    return text, status("النص اتحط في صفحة التوليد — روح لتاب التوليد")


def send_to_reference(text):
    if not text or not text.strip():
        raise gr.Error("مفيش نص")
    return text, status("النص اتحط في «الكلام اللي اتقال» في مكتبة الأصوات")


# ------------------------------------------------------------------ studio + dialogue

def studio_info(script):
    blocks = studio.split_blocks(script)
    if not blocks:
        return status("اكتب السكربت، وسيب سطر فاضي بين كل مقطع")
    chars = sum(len(b) for b in blocks)
    return status(f"{len(blocks)} مقطع، {chars} حرف تقريبًا")


def _need_voice(voice_id):
    p = library.get(voice_id) if voice_id else None
    if not p:
        raise gr.Error("اختار صوت من المكتبة الأول")
    if not p.get("ref_wav"):
        raise gr.Error(f"الصوت '{p.get('name_ar')}' ملوش تسجيل مرجعي")
    return p


def do_render_studio(script, voice_id, engine_key, dialect, speed, seed, profile_label,
                     gap, progress=gr.Progress()):
    blocks = studio.split_blocks(script)
    if not blocks:
        raise gr.Error("اكتب السكربت الأول")
    p = _need_voice(voice_id)
    items = studio.render_blocks(blocks, engine_key, p, dialect, speed, seed, profile_label,
                                 on_progress=lambda f, d: progress(f, desc=d))
    joined = studio.join_files(items, gap_ms=int(gap or 0), name="studio")
    return (items, joined, studio.describe(items),
            status(f"خلص: {len(items)} مقطع — {Path(joined).name}"))


def do_rerender_block(items, index, voice_id, engine_key, dialect, speed, seed,
                      profile_label, gap):
    if not items:
        raise gr.Error("مفيش مقاطع متولدة لسه")
    try:
        i = int(index) - 1
    except (TypeError, ValueError):
        raise gr.Error("اكتب رقم المقطع") from None
    if i < 0 or i >= len(items):
        raise gr.Error("الرقم بره المدى")
    p = _need_voice(voice_id)
    fresh = studio.render_blocks([items[i]["text"]], engine_key, p, dialect, speed, seed,
                                 profile_label)
    updated = [dict(it) for it in items]
    updated[i]["file"] = fresh[0]["file"]
    joined = studio.join_files(updated, gap_ms=int(gap or 0), name="studio")
    return (updated, joined, studio.describe(updated), status(f"اتولّد تاني المقطع {i + 1}"))


def do_save_project(title, script, items):
    if not (title or "").strip():
        raise gr.Error("اكتب اسم للمشروع")
    path = studio.save_project(title, {"script": script, "items": items or []})
    return gr.update(choices=studio.list_projects(), value=title), status(f"اتحفظ: {Path(path).name}")


def do_open_project(name):
    if not name:
        raise gr.Error("اختار مشروع")
    data = studio.load_project(name)
    return data.get("script", ""), data.get("items", []), status("اتفتح")


def do_render_dialogue(script, voice_id, engine_key, dialect, speed, seed, profile_label,
                       gap, progress=gr.Progress()):
    lines = studio.parse_dialogue(script)
    if not lines:
        raise gr.Error("اكتب الحوار الأول")
    default_profile = library.get(voice_id) if voice_id else None
    items = studio.render_dialogue(lines, engine_key, default_profile, dialect, speed, seed,
                                   profile_label,
                                   on_progress=lambda f, d: progress(f, desc=d))
    joined = studio.join_files(items, gap_ms=int(gap or 0), name="dialogue")
    missing = sorted({r["speaker"] for r in lines
                      if r.get("speaker") and not studio.resolve_voice(r["speaker"])})
    note = f"خلص: {len(items)} سطر — {Path(joined).name}"
    if missing:
        note += f" — أسماء مش في المكتبة فاتولّدت بالصوت الافتراضي: {'، '.join(missing)}"
    return joined, studio.describe(items), status(note)


AGE_KEYS = list(library.AGE_BANDS.keys())
AGE_LABELS = [(library.AGE_BANDS[k], k) for k in AGE_KEYS]
GENDER_LABELS = [(library.GENDERS[k], k) for k in library.GENDERS]
DIALECT_LABELS = [(library.DIALECTS[k], k) for k in library.DIALECTS]
LICENCE_LABELS = [(library.LICENCES[k], k) for k in library.LICENCES]
KIND_LABELS = [(library.KINDS[k], k) for k in library.KINDS]
ENGINE_CHOICES = [(label, key) for key, (label, _) in engines.ENGINES.items()]
DEFAULT_ENGINE = "mock" if engines.MOCK else "habibi"
NOINDEX = ('<meta name="robots" content="noindex, nofollow">'
           '<meta name="referrer" content="no-referrer">')

HERO = """
<div class="hero">
  <div class="hero-logo">🎙</div>
  <div>
    <h1>استوديو الصوت العربي</h1>
    <p>حوّل أي نص عربي لصوت واضح: مصري أو فصحى، شكّل النص، اختار الصوت، واسمع النتيجة.</p>
  </div>
</div>
"""

ABOUT = """
<div class="about-grid">
  <div class="about-card">
    <h3>فين بيتحفظ كل حاجة</h3>
    <p>الأصوات في <code>voice_library.json</code> والتسجيلات في مجلد <code>library/</code>،
    وآخر التوليدات في <code>history.json</code>. كله على الجهاز، ومفيش حاجة بتطلع بره.</p>
  </div>
  <div class="about-card">
    <h3>الترخيص علامة للمعلومة</h3>
    <p>«مسموح تجاري» أو «تجارب فقط» بتوصف ترخيص المحرك أو الصوت، ومش بتمنعك من حاجة
    جوه الأداة. لو الناتج هيتنشر بره المكتب، راجع الترخيص الأول.</p>
  </div>
  <div class="about-card">
    <h3>تسجيل الأطفال</h3>
    <p>سجّل صوت طفل بموافقة أهله بس، وخلّي التسجيل على جهازك. الأداة دي للاستخدام
    الداخلي في المكتب.</p>
  </div>
  <div class="about-card">
    <h3>المحركات</h3>
    <p>Habibi وSILMA بيستنسخوا الصوت من تسجيل ١٠ لـ٦٠ ثانية. ICE-012 بيعمل صوت طفل
    من النص مباشرة من غير أي تسجيل. Habibi فيه موديل منفصل لكل لهجة: المصري
    والفصحى ترخيصهم Apache (مسموح تجاري)، والموديل الموحّد غير تجاري — الأداة
    بتختار الموديل المناسب لوحدها حسب اللهجة.</p>
  </div>
  <div class="about-card">
    <h3>المصري</h3>
    <p>الصوت المصري بيطلع من موديل EGY بتاع Habibi، وبيكون مصري حقيقي لما التسجيل
    المرجعي نفسه مصري. سجّل ١٥–٣٠ ثانية بالمصري، اختار «مصري» للصوت، وهتولّد
    كل حاجة بالمصري من غير إنترنت.</p>
  </div>
  <div class="about-card">
    <h3>التفريغ والاستوديو</h3>
    <p>التفريغ بيشتغل بموديل Whisper محلي على الجهاز (من غير API). استوديو الصوت
    بيقسّم الدرس الطويل مقاطع ويجمعهم في ملف واحد، والحوار بيولّد كل سطر بصوت
    صاحبه ويجمعهم.</p>
  </div>
</div>
"""

with gr.Blocks(title="استوديو الصوت العربي") as demo:
    with gr.Row(elem_classes="topbar"):
        gr.HTML(HERO)
        with gr.Row(scale=0, elem_classes="topbar-actions"):
            gr.HTML('<span class="pill"><span class="dot"></span> جاهز</span>')
            fb_open = gr.Button("في مشكلة؟ اكتبها لنا", elem_classes="ghost nowrap-btn", scale=0)

    # ---------------------------------------------------------- feedback panel
    with gr.Column(visible=False, elem_classes="card fb-panel") as fb_panel:
        gr.HTML('<div class="sec"><span class="sec-title">في مشكلة أو ملاحظة؟</span>'
                '<span class="sec-hint">بتوصل للمطوّر، وبتتسجل على الجهاز برضه</span></div>')
        fb_comment = gr.Textbox(label="ملاحظتك", lines=3, show_label=True,
                                placeholder="مثال: زر التوليد واقف على ٣٠٪، أو الصوت بيقطع في آخر الجملة")
        with gr.Row():
            fb_name = gr.Textbox(label="اسمك (اختياري)")
            fb_page = gr.Dropdown(choices=FEEDBACK_PAGES, value="التوليد", label="فين المشكلة")
        with gr.Row():
            fb_btn = gr.Button("ابعت الملاحظة", variant="primary")
            fb_close = gr.Button("إغلاق", elem_classes="ghost")
        fb_status = gr.Markdown("")

    with gr.Tabs(elem_classes="main-tabs"):
        # ---------------------------------------------------------- tab 1
        with gr.Tab("التوليد"):
            with gr.Row():
                with gr.Column(scale=6):
                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="sec"><span class="sec-title">النص</span>'
                                '<span class="sec-hint">اكتب أو الصق، وبعدين شكّله</span></div>')
                        raw = gr.Textbox(lines=8, show_label=False, elem_classes="big-text",
                                         placeholder="اكتب أو الصق نص الدرس هنا...")
                        raw_count = gr.HTML(count_chars(""))
                        with gr.Row():
                            tashkeel_btn = gr.Button("شكّل النص تلقائيًا", elem_classes="tashkeel-btn")
                            clear_btn = gr.Button("مسح", elem_classes="ghost", scale=0)

                    with gr.Accordion("النص بعد التشكيل — راجعه وعدّل قبل التوليد", open=True):
                        reviewed = gr.Textbox(lines=6, show_label=False, elem_classes="review-text",
                                              placeholder="هيتكتب هنا بعد التشكيل، وتقدر تعدّل عليه")
                        gr.HTML('<div class="counter">التشكيل بيفرق كتير في نطق الدروس — '
                                'راجع الكلمات الصعبة قبل التوليد.</div>')

                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="sec"><span class="sec-title">الإعدادات</span>'
                                '<span class="sec-hint">المحرك واللهجة والسرعة</span></div>')
                        with gr.Row():
                            engine = gr.Dropdown(choices=ENGINE_CHOICES, value=DEFAULT_ENGINE,
                                                 label="المحرك")
                        speed = gr.Slider(0.5, 2.0, value=1.0, step=0.05, label="السرعة")
                        with gr.Accordion("إعدادات متقدمة", open=False):
                            dialect = gr.Dropdown(choices=["EGY", "MSA", "UNK"], value="EGY",
                                                  label="لهجة المحرك (متقدم — مصري افتراضي)")
                            with gr.Row():
                                seed = gr.Number(value=-1, precision=0, scale=2,
                                                 label="البذرة — -1 = عشوائي، رقم ثابت = نفس النتيجة")
                                lock_btn = gr.Button("اقفل بذرة", elem_classes="ghost",
                                                     scale=0, min_width=120)
                            with gr.Row():
                                ice_gender = gr.Dropdown(choices=list(ICE_GENDERS.keys()),
                                                         value="بنت", label="النوع (ICE-012)")
                                ice_age = gr.Dropdown(choices=list(ICE_AGES.keys()),
                                                      value="طفل (٦-٩ سنين)",
                                                      label="العمر (ICE-012)")
                            import voice_profiles
                            profile = gr.Dropdown(choices=list(voice_profiles.PROFILES.keys()),
                                                  value="أساسي (من غير تحويل)",
                                                  label="الشخصية/العمر (تجريبي — تحويل صوتي، "
                                                        "الجودة أقل من الاستنساخ)")
                            with gr.Accordion("مقارنة A/B بين صوتين", open=False):
                                voice_b = gr.Dropdown(choices=choices(), value=first_voice(),
                                                      label="الصوت التاني")
                                ab_btn = gr.Button("ولّد النسختين", elem_classes="ghost")
                                with gr.Row():
                                    audio_a = gr.Audio(label="أ", type="filepath")
                                    audio_b = gr.Audio(label="ب", type="filepath")

                    gen_btn = gr.Button("ولّد الصوت", variant="primary", elem_classes="big-gen")

                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="sec"><span class="sec-title">النتيجة</span>'
                                '<span class="sec-hint">اسمع وحمّل الملف</span></div>')
                        res_hint = gr.HTML('<div class="res-hint">النتيجة هتظهر هنا بعد ما تضغط '
                                            '«ولّد الصوت».</div>')
                        audio = gr.Audio(show_label=False, type="filepath", interactive=False,
                                         visible=False)
                        gen_status = gr.Markdown("")

                # ------------------------------------------------ side column
                with gr.Column(scale=5):
                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="sec"><span class="sec-title">اختار الصوت</span>'
                                '<span class="sec-hint">اضغط على الكارت</span></div>')
                        vsearch = gr.Textbox(show_label=False, placeholder="دوّر بالاسم...",
                                             elem_classes="vsearch")
                        with gr.Row():
                            f_dialect = gr.Dropdown(choices=[("كل اللهجات", "")] + DIALECT_LABELS,
                                                    value="", show_label=False)
                            f_age = gr.Dropdown(choices=[("كل الأعمار", "")] + AGE_LABELS,
                                                value="", show_label=False)
                        voice = gr.Radio(choices=voice_card_choices(), value=first_voice(),
                                         show_label=False, elem_classes="voice-pick")
                        sel_meta = gr.HTML(selected_meta(first_voice()))
                        with gr.Row():
                            preview_btn = gr.Button("معاينة ٣ ثواني", elem_classes="ghost nowrap-btn")
                            refresh = gr.Button("حدّث الأصوات", elem_classes="ghost nowrap-btn", scale=0)
                        preview_audio = gr.Audio(show_label=False, type="filepath",
                                                 elem_classes="small-audio")

                    with gr.Column(elem_classes="card"):
                        gr.HTML('<div class="sec"><span class="sec-title">آخر التوليدات</span>'
                                '<span class="sec-hint">آخر ٥</span></div>')
                        with gr.Column(elem_classes="hist-list"):
                            hist_slots = []
                            for _value, _label, _visible in history.slot_values():
                                hist_slots.append(gr.Audio(value=_value, label=_label,
                                                           visible=_visible, type="filepath",
                                                           interactive=False,
                                                           elem_classes="hist-audio"))
                        restore_btn = gr.Button("رجّع آخر نص", elem_classes="ghost")

        # ---------------------------------------------------------- tab 1b: transcript
        with gr.Tab("التفريغ"):
            gr.HTML('<div class="sec"><span class="sec-title">تفريغ صوت أو فيديو</span>'
                    '<span class="sec-hint">بيشتغل على الجهاز — من غير إنترنت ولا API</span></div>')
            with gr.Row():
                with gr.Column(scale=6):
                    tr_file = gr.File(label="ملف صوت أو فيديو (mp3, wav, m4a, mp4, mov)",
                                      file_types=["audio", "video"], type="filepath")
                with gr.Column(scale=4):
                    tr_size = gr.Dropdown(choices=[(v, k) for k, v in transcribe.SIZES.items()],
                                          value="medium", label="حجم الموديل")
                    tr_lang = gr.Dropdown(choices=[(v, k) for k, v in transcribe.LANGUAGES.items()],
                                          value="ar", label="اللغة")
                    tr_btn = gr.Button("فرّغ", variant="primary", elem_classes="big-gen")
            tr_status = gr.Markdown("")
            tr_text = gr.Textbox(label="النص — تقدر تعدّل عليه", lines=12)
            with gr.Row():
                tr_srt = gr.File(label="ترجمة SRT", interactive=False)
                tr_txt = gr.File(label="نص TXT", interactive=False)
            with gr.Row():
                tr_to_gen = gr.Button("ابعت النص للتوليد", elem_classes="ghost")
                tr_to_ref = gr.Button("خليه ترجمة مرجعية لصوت جديد", elem_classes="ghost")
            gr.HTML('<div class="counter">أول مرة بيحمّل موديل التفريغ (نص جيجا) وبعد كده بيشتغل '
                    'أوفلاين. الدقة: كويس في الفصحى، أضعف في المصري.</div>')

        # ---------------------------------------------------------- tab 1c: audio studio
        with gr.Tab("استوديو الصوت"):
            gr.HTML('<div class="sec"><span class="sec-title">درس طويل في ملف واحد</span>'
                    '<span class="sec-hint">السكربت بيتقسم مقاطع، كل مقطع بيتولّد لوحده، '
                    'وبعدين بيتجمعوا</span></div>')
            st_script = gr.Textbox(label="السكربت — سيب سطر فاضي بين كل مقطع", lines=10,
                                   placeholder="المقطع الأول...\n\nالمقطع الثاني...")
            with gr.Row():
                st_voice = gr.Dropdown(choices=choices(), value=first_voice(), label="الصوت",
                                       min_width=220)
                st_engine = gr.Dropdown(choices=ENGINE_CHOICES, value=DEFAULT_ENGINE,
                                        label="المحرك")
                st_dialect = gr.Dropdown(choices=["EGY", "MSA", "UNK"], value="EGY",
                                         label="اللهجة")
                st_speed = gr.Slider(0.5, 2.0, value=1.0, step=0.05, label="السرعة")
            with gr.Row():
                st_gap = gr.Slider(0, 1500, value=350, step=50,
                                   label="وقفة بين المقاطع (مللي ثانية)")
                st_seed = gr.Number(value=-1, precision=0, label="البذرة (-1 = عشوائي)")
            st_info = gr.Markdown("")
            st_btn = gr.Button("ولّد كل المقاطع", variant="primary", elem_classes="big-gen")
            st_audio = gr.Audio(label="الملف النهائي", type="filepath", interactive=False)
            st_summary = gr.Textbox(label="المقاطع", lines=6, interactive=False)
            with gr.Row():
                st_index = gr.Number(value=1, precision=0, label="رقم المقطع")
                st_rerender = gr.Button("أعد توليد المقطع ده", elem_classes="ghost")
            with gr.Row():
                st_title = gr.Textbox(label="اسم المشروع", scale=2)
                st_save = gr.Button("احفظ المشروع", elem_classes="ghost")
                st_open_list = gr.Dropdown(choices=studio.list_projects(), label="مشروع محفوظ",
                                           scale=1)
                st_open = gr.Button("افتح", elem_classes="ghost")
            st_status = gr.Markdown("")
            st_items = gr.State([])

        # ---------------------------------------------------------- tab 1d: dialogue
        with gr.Tab("الحوار"):
            gr.HTML('<div class="sec"><span class="sec-title">حوار بين صوتين أو أكتر</span>'
                    '<span class="sec-hint">كل سطر: اسم الصوت ثم نقطتين ثم الكلام</span></div>')
            dg_script = gr.Textbox(label="الحوار", lines=10,
                                   placeholder="ملك: إزيك يا أحمد!\nأحمد: أنا كويس، إنتي عاملة إيه؟")
            gr.HTML(f'<div class="counter">الأصوات المحفوظة: {studio.voice_list_hint()}</div>')
            with gr.Row():
                dg_voice = gr.Dropdown(choices=choices(), value=first_voice(),
                                       label="الصوت الافتراضي (للسطور من غير اسم)", min_width=220)
                dg_engine = gr.Dropdown(choices=ENGINE_CHOICES, value=DEFAULT_ENGINE,
                                        label="المحرك")
                dg_dialect = gr.Dropdown(choices=["EGY", "MSA", "UNK"], value="EGY",
                                         label="اللهجة")
                dg_speed = gr.Slider(0.5, 2.0, value=1.0, step=0.05, label="السرعة")
            with gr.Row():
                dg_gap = gr.Slider(0, 1500, value=400, step=50,
                                   label="وقفة بين السطور (مللي ثانية)")
                dg_seed = gr.Number(value=-1, precision=0, label="البذرة (-1 = عشوائي)")
            dg_btn = gr.Button("ولّد الحوار", variant="primary", elem_classes="big-gen")
            dg_audio = gr.Audio(label="الحوار كامل", type="filepath", interactive=False)
            dg_summary = gr.Textbox(label="السطور", lines=8, interactive=False)
            dg_status = gr.Markdown("")

        # ---------------------------------------------------------- tab 2
        with gr.Tab("مكتبة الأصوات"):
            gr.HTML('<div class="sec"><span class="sec-title">الأصوات المحفوظة</span>'
                    '<span class="sec-hint">كل صوت بسنّه ولهجته ومحركه وترخيصه، '
                    'ومعاه عينة تسمعها قبل ما تستخدمه</span></div>')
            cards = gr.HTML(cards_md())
            with gr.Row():
                pick = gr.Dropdown(choices=choices(), value=first_voice(), label="اختار صوت",
                               min_width=260)
                preview_btn2 = gr.Button("عينة ٣ ثواني", elem_classes="ghost nowrap-btn", scale=0)
                use_btn = gr.Button("استخدمه في التوليد", variant="primary nowrap-btn", scale=0)
            preview_audio2 = gr.Audio(label="العينة", type="filepath", visible=False,
                                      elem_classes="small-audio")
            lib_status = gr.Markdown("")

            with gr.Accordion("تعديل الصوت المختار", open=False):
                with gr.Row():
                    d_name = gr.Textbox(label="الاسم")
                    d_age = gr.Dropdown(choices=AGE_LABELS, label="العمر")
                    d_gender = gr.Dropdown(choices=GENDER_LABELS, label="النوع")
                with gr.Row():
                    d_dialect = gr.Dropdown(choices=DIALECT_LABELS, label="اللهجة")
                    d_engine = gr.Dropdown(choices=ENGINE_CHOICES, value=DEFAULT_ENGINE,
                                           label="المحرك المفضّل")
                    d_licence = gr.Dropdown(choices=LICENCE_LABELS, label="الترخيص")
                d_licence_note = gr.Textbox(label="ملاحظة الترخيص")
                d_character = gr.Textbox(label="وصف الشخصية")
                d_notes = gr.Textbox(label="ملاحظات", lines=2)
                d_ref_txt = gr.Textbox(label="نص التسجيل المرجعي", lines=2)
                d_pron = gr.Textbox(label="قاموس النطق — سطر لكل كلمة بالشكل: كلمة=نُطق",
                                    lines=4, placeholder="مثال: القرآن=القُرْآن")
                with gr.Accordion("تغيير التسجيل المرجعي", open=False):
                    d_ref_audio = gr.Audio(label="تسجيل جديد", sources=["upload", "microphone"],
                                           type="filepath", elem_classes="recorder")
                with gr.Row():
                    save_btn = gr.Button("حفظ التعديلات", variant="primary")
                    del_btn = gr.Button("شيل الصوت من المكتبة", variant="stop")

            with gr.Accordion("إضافة صوت جديد", open=True):
                with gr.Row():
                    a_name = gr.Textbox(label="اسم الصوت", placeholder="مثال: بنت ٨ سنين — ملك")
                    a_kind = gr.Dropdown(choices=KIND_LABELS, value="recorded", label="النوع")
                    a_licence = gr.Dropdown(choices=LICENCE_LABELS, value="unknown", label="الترخيص")
                with gr.Row():
                    a_age = gr.Dropdown(choices=AGE_LABELS, value="10-12", label="العمر")
                    a_gender = gr.Dropdown(choices=GENDER_LABELS, value="female", label="النوع")
                    a_dialect = gr.Dropdown(choices=DIALECT_LABELS, value="EGY", label="اللهجة")
                a_engine = gr.Dropdown(choices=ENGINE_CHOICES, value=DEFAULT_ENGINE,
                                       label="المحرك المفضّل")
                a_licence_note = gr.Textbox(label="ملاحظة الترخيص (مصدر التسجيل/الموافقة)")
                a_character = gr.Textbox(label="وصف الشخصية")
                a_audio = gr.Audio(label="التسجيل (١٠ لـ٦٠ ثانية، مكان هادي)",
                                   sources=["upload", "microphone"], type="filepath",
                                   elem_classes="recorder")
                a_ref_txt = gr.Textbox(label="الكلام اللي اتقال في التسجيل بالظبط", lines=2)
                with gr.Row():
                    a_tr_btn = gr.Button("فرّغ التسجيل تلقائيًا (بدل الكتابة)",
                                         elem_classes="ghost nowrap-btn", scale=0)
                with gr.Row():
                    check_btn = gr.Button("افحص المقطع", elem_classes="ghost nowrap-btn", scale=0)
                    add_btn = gr.Button("احفظ الصوت", variant="primary")
                clip_status = gr.Markdown("")

            pick.change(on_select, inputs=pick,
                        outputs=[d_name, d_age, d_gender, d_dialect, d_engine, d_licence,
                                 d_licence_note, d_character, d_notes, d_ref_txt, d_pron,
                                 preview_audio2, d_ref_audio])
            save_btn.click(save_details,
                           inputs=[pick, d_name, d_age, d_gender, d_dialect, d_engine, d_licence,
                                   d_licence_note, d_character, d_notes, d_ref_txt, d_pron,
                                   d_ref_audio],
                           outputs=[cards, pick, lib_status]).then(
                refresh_radio, inputs=voice, outputs=voice)
            add_btn.click(add_voice,
                          inputs=[a_name, a_kind, a_age, a_gender, a_dialect, a_engine, a_licence,
                                  a_licence_note, a_character, a_audio, a_ref_txt],
                          outputs=[cards, pick, lib_status, a_audio]).then(
                refresh_radio, inputs=voice, outputs=voice)
            check_btn.click(check_clip, inputs=a_audio, outputs=clip_status)
            preview_btn2.click(make_preview, inputs=[pick, d_engine, d_ref_txt],
                               outputs=[cards, preview_audio2, lib_status])
            del_btn.click(delete_voice, inputs=pick, outputs=[cards, pick, lib_status]).then(
                refresh_radio, inputs=voice, outputs=voice)
            use_btn.click(use_voice, inputs=pick, outputs=[voice, dialect, speed, seed])

        # ---------------------------------------------------------- tab 3
        with gr.Tab("الملاحظات"):
            gr.HTML('<div class="sec"><span class="sec-title">ملاحظات المختبرين</span>'
                    '<span class="sec-hint">كل ملاحظة بتتسجل على الجهاز ده، '
                    'وبتتبعت للمطوّر أول ما النت يبقى متاح</span></div>')
            with gr.Row():
                fb_refresh = gr.Button("حدّث القائمة", elem_classes="ghost nowrap-btn", scale=0)
                fb_resend = gr.Button("أعد إرسال الكل", elem_classes="ghost nowrap-btn", scale=0)
                fb_csv = gr.DownloadButton("تنزيل CSV", elem_classes="ghost nowrap-btn", scale=0)
            fb_list = gr.Textbox(label="الملاحظات", lines=12, interactive=False,
                                 elem_classes="notes-box", value=feedback.as_text())
            fb_list_status = gr.Markdown("")
            fb_refresh.click(refresh_feedback, outputs=fb_list)
            fb_resend.click(resend_feedback, outputs=[fb_list_status, fb_list])
            fb_csv.click(download_feedback, outputs=fb_csv)

        # ---------------------------------------------------------- tab 4
        with gr.Tab("عن الأداة"):
            gr.HTML(ABOUT)

    # ---------------------------------------------------------- wiring
    fb_open.click(lambda: gr.update(visible=True), outputs=fb_panel)
    fb_close.click(lambda: gr.update(visible=False), outputs=fb_panel)
    fb_btn.click(send_feedback, inputs=[fb_comment, fb_name, fb_page, voice],
                 outputs=[fb_comment, fb_status, fb_list])

    raw.change(count_chars, inputs=raw, outputs=raw_count)
    clear_btn.click(lambda: ("", ""), outputs=[raw, reviewed])
    tashkeel_btn.click(do_tashkeel, inputs=raw, outputs=reviewed)
    vsearch.change(filter_voices, inputs=[vsearch, f_dialect, f_age, voice], outputs=voice)
    f_dialect.change(filter_voices, inputs=[vsearch, f_dialect, f_age, voice], outputs=voice)
    f_age.change(filter_voices, inputs=[vsearch, f_dialect, f_age, voice], outputs=voice)
    voice.change(selected_meta, inputs=voice, outputs=sel_meta)
    refresh.click(refresh_radio, inputs=voice, outputs=voice)
    lock_btn.click(lock_seed, outputs=[seed, reviewed])
    gen_btn.click(do_synthesize,
                  inputs=[engine, voice, reviewed, dialect, speed, seed,
                          ice_gender, ice_age, profile],
                  outputs=[audio, gen_status, res_hint]).then(
        push_history, inputs=[audio, reviewed, voice, engine], outputs=hist_slots)
    ab_btn.click(do_ab, inputs=[engine, voice, voice_b, reviewed, dialect, speed, seed],
                 outputs=[audio_a, audio_b])
    preview_btn.click(make_preview, inputs=[voice, engine, reviewed],
                      outputs=[cards, preview_audio, lib_status])
    restore_btn.click(restore_last_text, outputs=reviewed)

    # ---------------------------------------------------------- transcript / studio / dialogue
    st_script.change(studio_info, inputs=st_script, outputs=st_info)
    tr_btn.click(do_transcribe, inputs=[tr_file, tr_size, tr_lang],
                 outputs=[tr_text, tr_srt, tr_txt, tr_status])
    tr_to_gen.click(send_to_generation, inputs=tr_text, outputs=[reviewed, lib_status])
    tr_to_ref.click(send_to_reference, inputs=tr_text, outputs=[a_ref_txt, clip_status])
    a_tr_btn.click(do_transcribe_ref, inputs=a_audio, outputs=[a_ref_txt, clip_status])
    st_btn.click(do_render_studio,
                 inputs=[st_script, st_voice, st_engine, st_dialect, st_speed, st_seed,
                         profile, st_gap],
                 outputs=[st_items, st_audio, st_summary, st_status])
    st_rerender.click(do_rerender_block,
                      inputs=[st_items, st_index, st_voice, st_engine, st_dialect, st_speed,
                              st_seed, profile, st_gap],
                      outputs=[st_items, st_audio, st_summary, st_status])
    st_save.click(do_save_project, inputs=[st_title, st_script, st_items],
                  outputs=[st_open_list, st_status])
    st_open.click(do_open_project, inputs=st_open_list, outputs=[st_script, st_items, st_status])
    dg_btn.click(do_render_dialogue,
                 inputs=[dg_script, dg_voice, dg_engine, dg_dialect, dg_speed, dg_seed,
                         profile, dg_gap],
                 outputs=[dg_audio, dg_summary, dg_status])

if __name__ == "__main__":
    demo.launch(server_name="127.0.0.1", server_port=7860, inbrowser=True, css=CSS,
                head=NOINDEX)
