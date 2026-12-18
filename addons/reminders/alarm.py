"""Ring one Jarvis alarm: looping alarm sound + a box to turn it off, then speak.

Run by the alarm's scheduled task:  pythonw alarm.py <alarm_id>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from fire import TOAST, _ps, _speak

ALARMS = Path.home() / ".openjarvis" / "alarms.json"
NO_WINDOW = 0x08000000

# Loop the Windows alarm sound until the box is closed or 3 minutes pass.
RING = r"""
$p = New-Object System.Media.SoundPlayer 'C:\Windows\Media\Alarm01.wav'
if (-not (Test-Path 'C:\Windows\Media\Alarm01.wav')) { $p = New-Object System.Media.SoundPlayer 'C:\Windows\Media\Ring01.wav' }
$p.PlayLooping()
$w = New-Object -ComObject WScript.Shell
$w.Popup($env:JARVIS_REMINDER + "`n`nBấm OK để tắt báo thức.", 180, 'Jarvis - Báo thức', 0x40030) | Out-Null
$p.Stop()
"""


def main() -> None:
    aid = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        data = json.loads(ALARMS.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        data = {}
    alarm = data.get(aid)
    if alarm is None:
        return
    label = alarm.get("label") or ""
    now = datetime.now().strftime("%H:%M")
    text = f"Báo thức {now}" + (f": {label}" if label else "")
    env = dict(os.environ, JARVIS_REMINDER=text)
    _ps(TOAST.replace("Jarvis - Nhắc nhở", "Jarvis - Báo thức"), env)
    subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", RING], env=env,
                   creationflags=NO_WINDOW, timeout=240)
    _speak(f"Bây giờ là {now}." + (f" {label}." if label else ""), env)
    if alarm.get("repeat") == "once":
        data.pop(aid, None)
        ALARMS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        _ps(f"Unregister-ScheduledTask -TaskName 'JarvisAlarm-{aid}' -Confirm:$false", env)


if __name__ == "__main__":
    main()
