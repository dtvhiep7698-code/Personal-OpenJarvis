# Local tweaks for Jarvis, active when JARVIS_MIC is set (start-jarvis.ps1 sets it).
#
# Microphone: before EVERY recording, re-scan audio devices (so a headset that
# connects after Jarvis started is picked up) and use the first preferred mic
# from JARVIS_MIC (";"-separated name parts, in priority order). If none is
# connected, use any real microphone, never a virtual one (Steam, Voice Changer).
import os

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
