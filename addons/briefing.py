r"""Jarvis morning briefing: gathers weather, calendar, to-dos, email and news,
asks the local model to turn it into a short spoken summary, shows it as a
notification and reads it aloud.

Run by the "Jarvis Morning Briefing" scheduled task, or by hand:
  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\briefing.py"
Pass --print to only print the text (no sound).
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "reminders"))

import server  # noqa: E402  (the add-on tools)
from fire import TOAST, _ps  # noqa: E402

LMS = Path.home() / ".lmstudio" / "bin" / "lms.exe"
NO_WINDOW = 0x08000000

PROMPT = (
    "Bạn là Jarvis, trợ lý của người dùng. Dựa vào dữ liệu dưới đây, viết bản tin buổi "
    "sáng bằng tiếng Việt để ĐỌC THÀNH TIẾNG: chào buổi sáng, thời tiết, lịch hôm nay, "
    "việc cần làm, các email đáng chú ý (bỏ qua quảng cáo và thư tự động), và 3 tin chính. "
    "Tối đa 170 từ, câu ngắn, không dùng markdown, ký hiệu hay đường link. Mục nào không "
    "có dữ liệu thì bỏ qua."
)


def _ensure_model(model: str) -> None:
    if not LMS.exists():
        return
    run = lambda *a: subprocess.run([str(LMS), *a], capture_output=True, text=True,
                                    encoding="utf-8", creationflags=NO_WINDOW, timeout=300)
    run("server", "start")
    if model not in (run("ps").stdout or ""):
        run("load", model, "--gpu", "max", "--context-length", "8192", "-y")


def compose(data: str) -> str:
    import httpx
    from openjarvis.core.config import load_config

    cfg = load_config()
    model = cfg.intelligence.default_model
    _ensure_model(model)
    host = cfg.engine.lmstudio.host.rstrip("/")
    resp = httpx.post(f"{host}/v1/chat/completions", timeout=300, json={
        "model": model, "temperature": 0.5, "max_tokens": 700, "reasoning_effort": "none",
        "messages": [{"role": "system", "content": PROMPT},
                     {"role": "user", "content": data}],
    })
    resp.raise_for_status()
    return resp.json()["choices"][0]["message"]["content"].strip()


def speak(text: str) -> None:
    from openjarvis.core.config import load_config
    from openjarvis.speech._tts_discovery import get_tts_backend
    from openjarvis.speech.voice_io import play_audio_file

    cfg = load_config()
    result = get_tts_backend(cfg.speech.tts_backend).synthesize(text, voice_id=cfg.speech.voice_id)
    path = Path(tempfile.gettempdir()) / "jarvis-briefing.mp3"
    path.write_bytes(result.audio)
    play_audio_file(path)


def main() -> None:
    data = server.daily_briefing()
    try:
        text = compose(data)
    except Exception as exc:  # model unavailable: read the raw headlines instead
        text = "Chào buổi sáng. Tôi chưa tóm tắt được hôm nay. " + type(exc).__name__
    if "--print" in sys.argv:
        print(text)
        return
    out = Path.home() / ".openjarvis" / "last_briefing.txt"
    out.write_text(text, encoding="utf-8")
    zl = Path.home() / ".openjarvis" / "zalo.json"
    if zl.exists():  # also send it to the phone via Zalo
        try:
            import json

            import httpx

            c = json.loads(zl.read_text(encoding="utf-8"))
            httpx.post(f"https://bot-api.zaloplatforms.com/bot{c['token']}/sendMessage",
                       json={"chat_id": c["chat_id"], "text": ("☀️ Bản tin sáng\n\n" + text)[:2000]}, timeout=30)
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from zalo_bot import count_sent

            count_sent()
        except Exception:
            pass
    env = dict(os.environ, JARVIS_REMINDER=text[:250] + ("…" if len(text) > 250 else ""))
    _ps(TOAST.replace("Jarvis - Nhắc nhở", "Jarvis - Bản tin sáng"), env)
    try:
        speak(text)
    except Exception:
        _ps("Add-Type -AssemblyName System.Speech;"
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:JARVIS_REMINDER)", env)


if __name__ == "__main__":
    main()
