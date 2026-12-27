# Arabic Voice Studio

A free Arabic text-to-speech studio that runs on your own Windows machine. Paste Arabic text, review the automatic diacritics (تشكيل), pick a voice, and get a WAV for lessons or videos. It also transcribes audio and video locally, builds a long script from segments into one file, and generates a dialogue between voices.

- No account, no credits, no API keys: after install everything runs offline.
- Egyptian Arabic and MSA, adult and child voices, voice cloning from a 15-30 second recording.
- ElevenLabs-style web UI in Gradio, in Arabic, right to left.

[العربية](README.ar.md)

![Generation tab](screenshots/01-generate.png)

## Install on Windows (once)

1. Install **Python 3.11 or 3.12** from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Install **Git for Windows** from [git-scm.com](https://git-scm.com/download/win); the Habibi engine is fetched from git on first use.
3. Open this folder and double-click **install.bat**. It creates a venv, installs CUDA PyTorch (falling back to CPU), then the engines and the app.
4. From then on double-click **run.bat** and your browser opens on <http://127.0.0.1:7860>.

An NVIDIA card is used automatically if present (built and tested on a 6 GB GTX 1660 SUPER). Without one it runs on the CPU.

## Models it downloads

Nothing model-sized is in this repo; the first run fetches it:

| Model | Used for | Download |
| --- | --- | --- |
| Habibi-TTS per-dialect checkpoint (MSA or EGY) | the main TTS engine, voice cloning | about 2-3 GB the first time you generate in that dialect |
| ICE-012 | the bundled child voices and age control | about 1.4 GB plus the audio tokenizer |
| faster-whisper Whisper model | the transcription tab | small ~0.5 GB, medium ~1.5 GB, large-v3 ~3 GB |
| SILMA (optional second engine) | alternative cloning engine | its own download |

**GPU vs CPU.** On the 6 GB GTX 1660 SUPER this was built on, a sentence takes a few seconds. On a CPU it works but takes much longer, and a full lesson script is generated sentence by sentence, so expect minutes rather than seconds. I have not measured a CPU baseline, so treat that as "works, slow" rather than a number.

## Voices and dialects

- Choosing **Egyptian** loads Habibi's `Specialized/EGY` checkpoint, **MSA** loads `Specialized/MSA`. Both are Apache-2.0, so commercial use is allowed. The Unified checkpoint (CC-BY-NC-SA, non-commercial) is only used when you pick the "unspecified" dialect.
- The dialect also comes from the reference recording: the model copies the rhythm and pronunciation of the reference. A reference recorded in MSA with the Egyptian checkpoint still sounds mostly MSA. For real Egyptian, record 15-30 seconds of natural Egyptian speech and add it in the voice library.
- The two bundled child voices (a 10-year-old girl and a 15-year-old boy) are English recordings from SpeechOcean762. They are used for timbre only; the output language comes from the text and the model, so they do not make an Egyptian child.

![Voice library](screenshots/02-voice-library.png)

## What it does not do

Being blunt about the parts that disappoint people:

- **A natural Arabic child voice from text alone.** No free model does this. The only route that works is cloning a real recording of a child (with the parents' consent), and even then the result is only as good as the recording.
- **Age conversion is a filter, not a child.** The ICE-012 age control shifts the base voice; quality is well below cloning.
- **Dialect switching without a reference.** The model follows the reference recording more than the checkpoint.
- **Egyptian transcription is weak.** Published Whisper error rates for Egyptian Arabic are around 38%, and around 24% for dialect-tuned models. Review it by eye; don't publish it unreviewed.
- **Dialogue is line by line**, so it sounds like a clean edit, not a conversation: no overlap, no interruptions.
- **Automatic diacritics are a helper**, not final. The review box exists because the review is what decides correct pronunciation.

![Audio studio](screenshots/03-audio-studio.png)

## Licence of the models (matters if you publish the audio)

- Habibi-TTS per-dialect checkpoints (MSA, EGY, ALG, IRQ, MAR, SAU, UAE): **Apache-2.0**, commercial use allowed.
- Habibi Unified, and the unified SAU/UAE checkpoints: **CC-BY-NC-SA**, non-commercial.
- SILMA: Apache-2.0.
- ICE-012: **CC-BY-NC**, experiments only, not for published work.
- Bundled child voice samples (SpeechOcean762): **CC BY 4.0**, credit required, see [voices/ATTRIBUTION.md](voices/ATTRIBUTION.md).
- Bundled font: IBM Plex Sans Arabic, SIL Open Font License 1.1, see [assets/NOTICE.txt](assets/NOTICE.txt).

The licence badge on each voice card is information, not a lock: "commercial OK" means you may use the output in work you sell.

## Tester feedback box

Testers can leave a note in the app. Notes are always written to `feedback.jsonl` on the machine. To also receive them remotely, set `AVS_FEEDBACK_TOPIC` to any [ntfy.sh](https://ntfy.sh) topic you choose (free, no account) or put it in `feedback_config.json`; see `feedback_config.example.json`. With no topic set, nothing leaves the machine.

## Where things are stored

- `voice_library.json`: every saved voice and its settings
- `library/`: voice recordings and previews (`library/_deleted` for removed ones)
- `voices/`: the voices shipped with the app
- `outputs/`: generated audio (`outputs/studio/` for the studio and dialogue), plus SRT/TXT from transcription
- `projects/`: saved audio-studio projects
- `history.json`: the last five generations

## Running it online for a small team

See [TAILSCALE-ONLINE.md](TAILSCALE-ONLINE.md): one machine with a GPU runs the app, the others open it through a private Tailscale link. Generation still happens on that machine, and nothing is exposed publicly.

## Licence

MIT for the code, see [LICENSE](LICENSE). Bundled third-party assets keep their own licences, listed above.

## Credits

[Habibi-TTS](https://github.com/SWivid/Habibi-TTS), [SILMA TTS](https://github.com/silma-ai/silma-tts), [mishkal](https://github.com/linuxscout/mishkal) for diacritics, [faster-whisper](https://github.com/SYSTRAN/faster-whisper) for transcription.
