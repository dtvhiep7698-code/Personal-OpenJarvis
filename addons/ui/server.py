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
from fastapi import FastAPI, File, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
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
class ChatIn(BaseModel):
    text: str


@app.post("/api/chat")
def chat(body: ChatIn):
    question = body.text.strip()
    if not question:
        return {"reply": "", "tools": []}
    prompt = question
    if _history:
        recent = "\n".join(f"Người dùng: {q}\nJarvis: {a}" for q, a in _history[-3:])
        prompt = f"(Hội thoại trước:\n{recent}\n)\nCâu hỏi mới: {question}"
    env = dict(os.environ, PYTHONUTF8="1", JARVIS_SKIP_MODEL_PICK="1")
    t0 = time.time()
    res = subprocess.run([str(JARVIS), "ask", "--json", "--no-stream", "-y", prompt],
                         capture_output=True, text=True, encoding="utf-8", env=env,
                         cwd=str(Path.home()), creationflags=NO_WINDOW, timeout=600)
    out = res.stdout or ""
    try:
        data = json.loads(out[out.find("{"):])
        reply = (data.get("content") or "").strip() or "(Không có câu trả lời.)"
        tools = [t.get("tool_name") for t in data.get("tool_results", [])]
    except Exception:
        reply = "Xin lỗi, tôi gặp lỗi khi trả lời. Hãy kiểm tra LM Studio đang chạy."
        tools = []
    _history.append((question, reply))
    del _history[:-6]
    return {"reply": reply, "tools": tools, "seconds": round(time.time() - t0, 1)}


@app.post("/api/reset")
def reset():
    _history.clear()
    return {"ok": True}


# ---------------------------------------------------------------- speech
@app.post("/api/stt")
async def stt(audio: UploadFile = File(...)):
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
        segments, _ = _whisper.transcribe(str(path), language=cfg.language or "vi",
                                          beam_size=5)
        text = " ".join(s.text.strip() for s in segments).strip()
    return {"text": text}


class TtsIn(BaseModel):
    text: str


@app.post("/api/tts")
def tts(body: TtsIn):
    from openjarvis.speech._tts_discovery import get_tts_backend

    cfg = _config().speech
    try:
        result = get_tts_backend(cfg.tts_backend).synthesize(body.text[:2500], voice_id=cfg.voice_id)
    except Exception as exc:
        return JSONResponse({"error": type(exc).__name__}, status_code=502)
    return Response(result.audio, media_type="audio/mpeg")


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
        "telegram": (HOME / "telegram.json").exists(),
        "memory_facts": facts,
        "alarms": _count_json("alarms.json"),
        "reminders": _count_json("reminders.json"),
        "todos": notes,
        "voice": cfg.speech.tts_backend,
        "uptime": int(time.time() - _started),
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
