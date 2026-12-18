"""Fire one Jarvis reminder: Windows notification + spoken message.

Run by the reminder's scheduled task:  pythonw fire.py <reminder_id>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

STORE = Path.home() / ".openjarvis" / "reminders.json"
NO_WINDOW = 0x08000000

TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $xml.GetElementsByTagName('text')
$t.Item(0).AppendChild($xml.CreateTextNode('Jarvis - Nhắc nhở')) | Out-Null
$t.Item(1).AppendChild($xml.CreateTextNode($env:JARVIS_REMINDER)) | Out-Null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def _ps(script: str, env: dict) -> None:
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        env=env, creationflags=NO_WINDOW, timeout=60,
    )


def _speak(text: str, env: dict) -> None:
    try:
        from openjarvis.core.config import load_config
        from openjarvis.speech._tts_discovery import get_tts_backend
        from openjarvis.speech.voice_io import play_audio_file

        cfg = load_config()
        backend = get_tts_backend(cfg.speech.tts_backend)
        result = backend.synthesize(text, voice_id=cfg.speech.voice_id)
        path = Path(tempfile.gettempdir()) / "jarvis-reminder.mp3"
        path.write_bytes(result.audio)
        for _ in range(2):  # say it twice
            play_audio_file(path)
    except Exception:
        # Fallback: built-in Windows voice.
        _ps(
            "Add-Type -AssemblyName System.Speech;"
            "(New-Object System.Speech.Synthesis.SpeechSynthesizer).Speak($env:JARVIS_REMINDER)",
            env,
        )


def main() -> None:
    rid = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        data = {}
    reminder = data.pop(rid, None)
    if reminder is None:
        return
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    message = reminder["message"]
    env = dict(os.environ, JARVIS_REMINDER=message)
    _ps(TOAST, env)
    _speak(f"Nhắc nhở: {message}", env)
    _ps(f"Unregister-ScheduledTask -TaskName 'JarvisReminder-{rid}' -Confirm:$false", env)


if __name__ == "__main__":
    main()
