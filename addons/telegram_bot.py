r"""Jarvis on Telegram: answers messages from your own Telegram account.

Set up once with connect_telegram.py. Runs in the background (scheduled task
"Jarvis Telegram" at logon). Only the chat id saved during setup is answered;
messages from anyone else are ignored.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

CONF = Path.home() / ".openjarvis" / "telegram.json"
JARVIS = Path(sys.executable).with_name("jarvis.exe")
LOG = Path.home() / ".openjarvis" / "telegram.log"
NO_WINDOW = 0x08000000


def load_conf() -> dict:
    return json.loads(CONF.read_text(encoding="utf-8"))


def api(token: str, method: str, **params):
    r = httpx.post(f"https://api.telegram.org/bot{token}/{method}", json=params, timeout=70)
    return r.json()


def send(token: str, chat_id: int, text: str) -> None:
    for i in range(0, len(text) or 1, 4000):
        api(token, "sendMessage", chat_id=chat_id, text=text[i:i + 4000] or "(trống)")


def ask_jarvis(question: str, history: list) -> str:
    prompt = question
    if history:
        recent = "\n".join(f"Người dùng: {q}\nJarvis: {a}" for q, a in history[-3:])
        prompt = f"(Hội thoại trước qua Telegram:\n{recent}\n)\nCâu hỏi mới: {question}"
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import jarvis_ask

    return jarvis_ask.ask(prompt)[0]


def ensure_model() -> None:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from briefing import _ensure_model
        from openjarvis.core.config import load_config

        _ensure_model(load_config().intelligence.default_model)
    except Exception:
        pass


def main() -> None:
    conf = load_conf()
    token, owner = conf["token"], int(conf["chat_id"])
    offset, history = None, []
    while True:
        try:
            upd = api(token, "getUpdates", timeout=50, offset=offset)
        except Exception:
            time.sleep(10)
            continue
        for u in upd.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            text = (msg.get("text") or "").strip()
            if msg.get("chat", {}).get("id") != owner or not text:
                continue
            if text in ("/start", "/help"):
                send(token, owner, "Chào bạn, tôi là Jarvis. Cứ nhắn câu hỏi hoặc việc cần làm cho tôi.")
                continue
            if text == "/new":
                history.clear()
                send(token, owner, "Đã bắt đầu cuộc trò chuyện mới.")
                continue
            api(token, "sendChatAction", chat_id=owner, action="typing")
            ensure_model()
            answer = ask_jarvis(text, history)
            history.append((text, answer))
            del history[:-6]
            send(token, owner, answer)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        LOG.write_text(f"{time.ctime()}: {exc!r}\n", encoding="utf-8")
        raise
