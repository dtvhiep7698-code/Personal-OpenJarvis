"""Jarvis HUD: a local web interface for OpenJarvis (chat, voice in, voice out).

Started by start-jarvis-ui.ps1, which opens it in a frameless browser window.
Listens on 127.0.0.1 only, so nothing outside this PC can reach it.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

import psutil
from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import jarvis_ask  # noqa: E402
JARVIS = Path(sys.executable).with_name("jarvis.exe")
HOME = Path.home() / ".openjarvis"
NO_WINDOW = 0x08000000
PORT = int(os.environ.get("JARVIS_UI_PORT", "8765"))

app = FastAPI(title="Jarvis HUD")
_history: list[tuple[str, str]] = []
_whisper = None
_whisper_lock = threading.Lock()
_started = time.time()


def _config():
    from openjarvis.core.config import load_config

    return load_config()


# ---------------------------------------------------------------- chat
LANG_NAMES = {"vi": "tiếng Việt", "en": "English", "es": "español"}


def _guess_lang(text: str) -> str:
    try:
        import sitecustomize

        return sitecustomize.guess_lang(text)
    except Exception:
        return "vi"


_EN_HINT = __import__("re").compile(r"\b(the|what|what's|is|are|how|my|you|i|today|weather|please|can|do|does|tell|me|show|any|have)\b", 2)


def _question_lang(text: str) -> str:
    """Language of the user's question in AUTO mode ('' = let the model decide)."""
    g = _guess_lang(text)
    if g == "vi" or g == "es":
        return g
    return "en" if len(_EN_HINT.findall(text)) >= 2 else ""


class ChatIn(BaseModel):
    text: str
    lang: str = "auto"


@app.post("/api/chat")
def chat(body: ChatIn):
    question = body.text.strip()
    if not question:
        return {"reply": "", "tools": []}
    prompt = question
    if _history:
        recent = "\n".join(f"Người dùng: {q}\nJarvis: {a}" for q, a in _history[-3:])
        prompt = f"(Hội thoại trước:\n{recent}\n)\nCâu hỏi mới: {question}"
    want = body.lang if body.lang in LANG_NAMES else _question_lang(question)
    if want:
        prompt += f"\n[Ngôn ngữ: {LANG_NAMES[want]}]"
    t0 = time.time()
    reply, tools = jarvis_ask.ask(prompt)
    _history.append((question, reply))
    del _history[:-6]
    lang = body.lang if body.lang in LANG_NAMES else _guess_lang(reply)
    return {"reply": reply, "tools": tools, "lang": lang, "seconds": round(time.time() - t0, 1)}


@app.post("/api/reset")
def reset():
    _history.clear()
    return {"ok": True}


# ---------------------------------------------------------------- speech
@app.post("/api/stt")
async def stt(audio: UploadFile = File(...), lang: str = Form("auto")):
    global _whisper
    data = await audio.read()
    path = Path(tempfile.gettempdir()) / "jarvis-ui-input.webm"
    path.write_bytes(data)
    cfg = _config().speech
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel

            _whisper = WhisperModel(cfg.model or "small", device=cfg.device or "cpu",
                                    compute_type=cfg.compute_type or "int8")
        if lang in LANG_NAMES:
            kw = {"language": lang}
            if lang != "vi":
                kw["initial_prompt"] = None
        else:  # auto-detect; no Vietnamese hint so English/Spanish are recognised
            kw = {"language": None, "initial_prompt": None}
        segments, info = _whisper.transcribe(str(path), beam_size=5, **kw)
        text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text, "lang": getattr(info, "language", "")}


class TtsIn(BaseModel):
    text: str
    lang: str = ""


VOICE_CHOICES = {
    "vi": ["vi-VN-NamMinhNeural", "vi-VN-HoaiMyNeural", "en-US-AndrewMultilingualNeural",
           "en-US-AvaMultilingualNeural", "en-US-BrianMultilingualNeural", "en-US-EmmaMultilingualNeural"],
    "en": ["en-US-AndrewNeural", "en-US-BrianNeural", "en-US-ChristopherNeural", "en-US-GuyNeural",
           "en-US-EricNeural", "en-GB-OliverNeural", "en-US-AvaNeural", "en-US-EmmaNeural",
           "en-US-JennyNeural", "en-US-AriaNeural", "en-GB-HollieNeural"],
    "es": ["es-ES-AlvaroNeural", "es-MX-JorgeNeural", "es-ES-ElviraNeural", "es-ES-XimenaNeural", "es-MX-DaliaNeural"],
}


class VoiceIn(BaseModel):
    engine: str | None = None
    vi: str | None = None
    en: str | None = None
    es: str | None = None
    rate: str | None = None


@app.get("/api/voice")
def voice_get():
    import sitecustomize

    return {"settings": sitecustomize.voice_settings(), "choices": VOICE_CHOICES}


@app.post("/api/voice")
def voice_set(body: VoiceIn):
    import sitecustomize

    s = sitecustomize.voice_settings()
    for k, v in body.model_dump(exclude_none=True).items():
        if k == "engine" and v in ("edge", "elevenlabs"):
            s[k] = v
        elif k in VOICE_CHOICES and v in VOICE_CHOICES[k]:
            s[k] = v
        elif k == "rate" and v in ("-10%", "+0%", "+10%", "+20%"):
            s[k] = v
    (HOME / "voice.json").write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


@app.post("/api/tts")
def tts(body: TtsIn):
    from openjarvis.speech._tts_discovery import get_tts_backend

    import sitecustomize

    cfg = _config().speech
    text = body.text[:2500]
    if sitecustomize.voice_settings().get("engine", "edge") != "elevenlabs":  # Edge: direct, no detour
        try:
            return Response(sitecustomize.edge_tts_bytes(text, body.lang if body.lang in LANG_NAMES else ""),
                            media_type="audio/mpeg", headers={"X-TTS-Engine": "edge-tts"})
        except Exception as exc:
            return JSONResponse({"error": type(exc).__name__}, status_code=502)
    try:
        result = get_tts_backend(cfg.tts_backend).synthesize(text, voice_id=cfg.voice_id)
        audio, engine = result.audio, (result.metadata or {}).get("backend", cfg.tts_backend)
        if engine == "edge-tts" and body.lang in LANG_NAMES:  # fallback: honour chosen language
            import sitecustomize

            audio = sitecustomize.edge_tts_bytes(text, body.lang)
    except Exception as exc:
        return JSONResponse({"error": type(exc).__name__}, status_code=502)
    return Response(audio, media_type="audio/mpeg", headers={"X-TTS-Engine": engine})


# ---------------------------------------------------------------- floating orb
_ui = {"mode": "idle", "orb": False, "orb_proc": None}


class StateIn(BaseModel):
    mode: str = ""
    orb: bool | None = None


@app.post("/api/state")
def set_state(body: StateIn):
    if body.mode:
        _ui["mode"] = body.mode
    if body.orb is not None:
        _ui["orb"] = body.orb
        proc = _ui["orb_proc"]
        if body.orb and (proc is None or proc.poll() is not None):
            pyw = Path(sys.executable).with_name("pythonw.exe")
            _ui["orb_proc"] = subprocess.Popen([str(pyw), str(HERE / "orb.py")], cwd=str(HERE),
                                               creationflags=NO_WINDOW)
    return {"mode": _ui["mode"], "orb": _ui["orb"]}


@app.get("/api/state")
def get_state():
    return {"mode": _ui["mode"], "orb": _ui["orb"]}


# ---------------------------------------------------------------- status
def _gpu():
    try:
        import pynvml

        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        util = pynvml.nvmlDeviceGetUtilizationRates(h).gpu
        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
        temp = pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
        name = pynvml.nvmlDeviceGetName(h)
        return {"name": name if isinstance(name, str) else name.decode(), "util": util,
                "mem_used": round(mem.used / 2**30, 1), "mem_total": round(mem.total / 2**30, 1),
                "temp": temp}
    except Exception:
        return None


def _count_json(name: str) -> int:
    try:
        return len(json.loads((HOME / name).read_text(encoding="utf-8")))
    except Exception:
        return 0


@app.get("/api/status")
def status():
    import httpx

    cfg = _config()
    try:
        httpx.get(cfg.engine.lmstudio.host.rstrip("/") + "/v1/models", timeout=2)
        engine_ok = True
    except Exception:
        engine_ok = False
    enabled = cfg.tools.enabled
    tools = [t for t in (enabled.split(",") if isinstance(enabled, str) else enabled) if t.strip()]
    mailboxes = len([p for p in (HOME / "connectors").glob("*.json")
                     if p.name == "gmail_imap.json" or p.name.startswith("email_")])
    try:
        facts = sum(1 for _ in open(cfg.memory.facts_path, encoding="utf-8"))
    except Exception:
        facts = 0
    notes = 0
    try:
        notes = sum(1 for n in json.loads((HOME / "notes.json").read_text(encoding="utf-8")) if not n["done"])
    except Exception:
        pass
    vm = psutil.virtual_memory()
    return {
        "time": datetime.now().isoformat(timespec="seconds"),
        "cpu": psutil.cpu_percent(interval=None),
        "ram_used": round(vm.used / 2**30, 1), "ram_total": round(vm.total / 2**30, 1),
        "gpu": _gpu(),
        "model": cfg.intelligence.default_model,
        "engine_online": engine_ok,
        "tools": len(tools),
        "mailboxes": mailboxes,
        "calendar": (HOME / "connectors" / "jarvis_calendar.json").exists(),
        "zalo": (HOME / "zalo.json").exists(),
        "memory_facts": facts,
        "alarms": _count_json("alarms.json"),
        "reminders": _count_json("reminders.json"),
        "todos": notes,
        "voice": cfg.speech.tts_backend,
        "uptime": int(time.time() - _started),
        "usage": _usage(),
        "voice_engine": __import__("sitecustomize").voice_settings().get("engine", "edge"),
    }


def _usage() -> dict:
    month = datetime.now().strftime("%Y-%m")
    try:
        u = json.loads((HOME / "usage.json").read_text(encoding="utf-8"))
    except Exception:
        u = {}
    el = u.get("elevenlabs") or {}
    z = u.get("zalo") or {}
    return {
        "elevenlabs": {"used": el.get("used", 0) if el.get("month") == month else 0, "limit": el.get("limit", 10000)},
        "zalo": {"sent": z.get("sent", 0) if z.get("month") == month else 0},
    }


# ---------------------------------------------------------------- page
@app.get("/")
def index():
    return FileResponse(HERE / "index.html")


if __name__ == "__main__":
    import uvicorn

    if sys.stdout is None or sys.stderr is None:  # pythonw: no console, log to a file
        sys.stdout = sys.stderr = open(HOME / "ui.log", "a", encoding="utf-8", buffering=1)
    psutil.cpu_percent(interval=None)
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
