# Local tweaks for Jarvis.
#
# Always on:
#   * Speed: Gemma 4 "thinks" silently before every answer, which took most of
#     the response time. Ask LM Studio to skip it (set JARVIS_THINK=1 to keep it).
#   * Voice: free Microsoft Edge neural voices by default (~/.openjarvis/voice.json
#     picks the engine and one voice per language). With engine "elevenlabs",
#     Edge is the fallback when ElevenLabs fails (e.g. monthly quota used up).
# When JARVIS_MIC is set (start-jarvis.ps1 sets it):
#   * Microphone: before EVERY recording, re-scan audio devices (so a headset that
#     connects after Jarvis started is picked up) and use the first preferred mic
#     from JARVIS_MIC (";"-separated name parts, in priority order). If none is
#     connected, use any real microphone, never a virtual one (Steam, Voice Changer).
import os
import re as _re

EDGE_VOICES = {"vi": "vi-VN-NamMinhNeural", "en": "en-US-AndrewNeural", "es": "es-ES-AlvaroNeural"}


def voice_settings() -> dict:
    """{"engine": "edge"|"elevenlabs", "vi": voice, "en": voice, "es": voice, "rate": "+0%"}"""
    s = {"engine": "edge", **EDGE_VOICES, "rate": "+0%"}
    try:
        import json
        from pathlib import Path

        s.update(json.loads((Path.home() / ".openjarvis" / "voice.json").read_text(encoding="utf-8")))
    except Exception:
        pass
    return s
_VI_CHARS = _re.compile(r"[ăâđêôơưảãạằẳẵặắầẩẫậấẻẽẹềểễệếỉĩịỏõọồổỗộốờởỡợớủũụừửữựứỳỷỹỵ]", _re.I)
_ES_HINT = _re.compile(r"[ñ¿¡]|\b(el|la|los|las|que|qué|para|usted|hola|gracias|está|también|hoy|tiempo|cómo|dónde)\b", _re.I)


def guess_lang(text: str) -> str:
    text = text or ""
    if _VI_CHARS.search(text):
        return "vi"
    if _re.search(r"[ñ¿¡]", text) or len(_ES_HINT.findall(text)) >= 2:
        return "es"
    return "en"


def edge_tts_bytes(text: str, lang: str = "") -> bytes:
    import asyncio

    import edge_tts

    vs = voice_settings()
    lang = lang or guess_lang(text)
    voice = vs.get(lang) or EDGE_VOICES.get(lang, EDGE_VOICES["en"])

    async def run():
        out = []
        async for ch in edge_tts.Communicate(text, voice, rate=vs.get("rate", "+0%")).stream():
            if ch["type"] == "audio":
                out.append(ch["data"])
        return b"".join(out)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(run())
    import concurrent.futures  # called from inside an event loop: use a thread

    with concurrent.futures.ThreadPoolExecutor(1) as ex:
        return ex.submit(asyncio.run, run()).result()


def _patch_engine(mod):
    if os.environ.get("JARVIS_THINK") == "1":
        return
    cls = getattr(mod, "_OpenAICompatibleEngine", None)
    if cls is None or getattr(cls, "_jarvis_patched", False):
        return
    for name in ("generate", "stream", "stream_full"):
        orig = getattr(cls, name, None)
        if orig is None:
            continue

        def wrap(orig):
            def inner(self, *a, **kw):
                kw.setdefault("reasoning_effort", "none")
                return orig(self, *a, **kw)
            return inner

        setattr(cls, name, wrap(orig))
    cls._jarvis_patched = True


def _usage_el(used_add=0, remaining=None, limit=None):
    """Track ElevenLabs credits in ~/.openjarvis/usage.json (the API key cannot read them)."""
    try:
        import datetime
        import json
        from pathlib import Path

        p = Path.home() / ".openjarvis" / "usage.json"
        u = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        month = datetime.date.today().strftime("%Y-%m")
        el = u.get("elevenlabs") or {}
        if el.get("month") != month:
            el = {"month": month, "used": 0, "limit": el.get("limit", 10000)}
        if limit:
            el["limit"] = limit
        if remaining is not None:
            el["used"] = max(0, el["limit"] - remaining)
        el["used"] = min(el["limit"], el["used"] + used_add)
        u["elevenlabs"] = el
        p.write_text(json.dumps(u), encoding="utf-8")
    except Exception:
        pass


def _patch_tts(mod):
    cls = getattr(mod, "ElevenLabsTTSBackend", None) or next(
        (v for k, v in vars(mod).items() if k.endswith("Backend") and hasattr(v, "synthesize")), None)
    if cls is None or getattr(cls, "_jarvis_patched", False):
        return
    orig = cls.synthesize

    def synthesize(self, text, *a, **kw):
        try:
            if voice_settings().get("engine", "edge") != "elevenlabs":
                raise RuntimeError("Edge voice selected")
            res = orig(self, text, *a, **kw)
            _usage_el(used_add=len(text))
            return res
        except Exception as exc:
            m_left = _re.search(r"(\d+) credits remaining", str(exc))
            m_lim = _re.search(r"quota of (\d+)", str(exc))
            if m_left:
                _usage_el(remaining=int(m_left.group(1)), limit=int(m_lim.group(1)) if m_lim else None)
            from openjarvis.speech.tts import TTSResult

            return TTSResult(audio=edge_tts_bytes(text), format="mp3", voice_id="edge",
                             sample_rate=24000, metadata={"backend": "edge-tts"})

    cls.synthesize = synthesize
    orig_health = getattr(cls, "health", None)

    def health(self, *a, **kw):  # Edge needs no ElevenLabs key
        if voice_settings().get("engine", "edge") != "elevenlabs":
            return True
        return orig_health(self, *a, **kw) if orig_health else True

    cls.health = health
    cls._jarvis_patched = True


_PATCHES = {"openjarvis.engine._openai_compat": _patch_engine,
            "openjarvis.speech.elevenlabs_tts": _patch_tts}

try:
    import importlib.abc
    import importlib.util
    import sys as _sys

    class _Hook(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            patch = _PATCHES.get(fullname)
            if patch is None or getattr(self, "_busy", False):
                return None
            self._busy = True
            try:
                spec = importlib.util.find_spec(fullname)
            finally:
                self._busy = False
            if spec is None or spec.loader is None:
                return spec
            orig_exec = spec.loader.exec_module

            def exec_module(module, _orig=orig_exec, _patch=patch):
                _orig(module)
                try:
                    _patch(module)
                except Exception:
                    pass

            spec.loader.exec_module = exec_module
            return spec

    _sys.meta_path.insert(0, _Hook())
except Exception:
    pass

_mic = os.environ.get("JARVIS_MIC", "").strip()
if _mic:
    _PREFERRED = [p.strip().lower() for p in _mic.split(";") if p.strip()]
    _VIRTUAL = ("steam", "voice changer", "sound mapper", "virtual", "stereo mix")

    def _pick_mic():
        import sounddevice as sd

        try:  # refresh PortAudio's cached device list
            sd._terminate()
            sd._initialize()
        except Exception:
            pass
        mics = [
            (i, d["name"]) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0
            and sd.query_hostapis(d["hostapi"])["name"] == "MME"
        ]
        choice = None
        for part in _PREFERRED:
            choice = next((m for m in mics if part in m[1].lower()), None)
            if choice:
                break
        if choice is None:
            choice = next(
                (m for m in mics if not any(v in m[1].lower() for v in _VIRTUAL)), None
            )
        if choice is not None:
            sd.default.device = (choice[0], sd.default.device[1])
        return choice

    try:
        import openjarvis.speech.voice_io as _vio

        _orig_record = _vio.record_until_silence
        _last = {"name": None}

        def _record_until_silence(*args, **kwargs):
            choice = _pick_mic()
            name = choice[1] if choice else "Windows default"
            if name != _last["name"]:
                print(f"[Mic: {name}]", flush=True)
                _last["name"] = name
            return _orig_record(*args, **kwargs)

        _vio.record_until_silence = _record_until_silence
    except Exception:
        pass

    # Stop Whisper "hallucinating" YouTube-subtitle phrases on silence/noise:
    # always use the voice-activity filter, and drop segments that are likely
    # not speech or match well-known hallucination phrases.
    try:
        import faster_whisper as _fw

        _orig_transcribe = _fw.WhisperModel.transcribe
        _BAD = (
            "subscribe", "đăng ký kênh", "ghiền mì gõ", "like và share",
            "bỏ lỡ những video", "cảm ơn các bạn đã theo dõi", "hẹn gặp lại các bạn",
            "các bạn đã xem video", "la la school", "nhấn chuông", "thanks for watching",
        )

        def _transcribe(self, audio, *args, **kwargs):
            kwargs.setdefault("vad_filter", True)
            kwargs.setdefault("condition_on_previous_text", False)
            # Vocabulary hint: helps Whisper spell "Jarvis" and common commands.
            kwargs.setdefault(
                "initial_prompt",
                "Jarvis ơi, nhắc tôi, hẹn giờ, thời tiết, tỷ giá, giá vàng, email, tin tức.",
            )
            segments, info = _orig_transcribe(self, audio, *args, **kwargs)
            kept = [
                s for s in segments
                if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)
                and not any(b in s.text.lower() for b in _BAD)
            ]
            return iter(kept), info

        _fw.WhisperModel.transcribe = _transcribe
    except Exception:
        pass
