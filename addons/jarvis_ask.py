"""Ask Jarvis one question through the OpenJarvis CLI (shared by the HUD and the Zalo bridge).

Thinking is off by default for speed (see patches/sitecustomize.py). A small model
without thinking sometimes writes a tool call as plain text, e.g. "news(limit=3)",
instead of calling the tool. When that happens, ask once more with thinking on.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

JARVIS = Path(sys.executable).with_name("jarvis.exe")
NO_WINDOW = 0x08000000
_FAKE_CALL = re.compile(r"^\s*`*\s*(call:)?\s*([a-z]+_[a-z_]+|[a-z_]+\s*(\(.*\)|\{.*\}))\s*`*\s*$", re.S)
_HINT = ("\n(Hãy thực sự GỌI công cụ phù hợp bằng function calling rồi trả lời dựa trên kết quả. "
         "Không viết tên công cụ thành chữ.)")


LOG = Path.home() / ".openjarvis" / "ask.log"


def _run(prompt: str, think: bool) -> dict:
    import time

    t0 = time.time()
    env = dict(os.environ, PYTHONUTF8="1", JARVIS_SKIP_MODEL_PICK="1")
    if think:
        env["JARVIS_THINK"] = "1"
    res = subprocess.run([str(JARVIS), "ask", "--json", "--no-stream", "-y", prompt],
                         capture_output=True, text=True, encoding="utf-8", env=env,
                         cwd=str(Path.home()), creationflags=NO_WINDOW, timeout=600)
    out = res.stdout or ""
    data = json.loads(out[out.find("{"):])
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} think={think} {time.time() - t0:.1f}s "
                    f"tools={[t.get('tool_name') for t in data.get('tool_results', [])]} "
                    f"reply={(data.get('content') or '')[:80]!r}\n")
    except Exception:
        pass
    return data


def ask(prompt: str) -> tuple[str, list[str]]:
    """Return (reply, tool names used). Never raises."""
    try:
        data = _run(prompt, think=False)
        reply = (data.get("content") or "").strip()
        if not reply or _FAKE_CALL.match(reply):  # retry fast with a nudge, then with thinking
            data = _run(prompt + _HINT, think=False)
            reply = (data.get("content") or "").strip()
        if not reply or _FAKE_CALL.match(reply):
            data = _run(prompt, think=True)
            reply = (data.get("content") or "").strip()
        tools = [t.get("tool_name") for t in data.get("tool_results", [])]
        return reply or "(Không có câu trả lời.)", tools
    except Exception:
        return "Xin lỗi, tôi gặp lỗi khi trả lời. Hãy kiểm tra LM Studio đang chạy trên máy tính.", []
