r"""Jarvis on Zalo: answers messages from your own Zalo account through a Zalo Bot.

Set up once with connect_zalo.py. Runs in the background (scheduled task
"Jarvis Zalo" at logon). Only the chat id saved during setup is answered;
messages from anyone else are ignored.

Zalo Bot API (https://bot.zaloplatforms.com/docs): Telegram-like, but
getUpdates returns ONE event per call and has no offset, so messages are
de-duplicated by message_id here.
"""
from __future__ import annotations

import json
import sys
import time
from collections import deque
from pathlib import Path

import httpx

CONF = Path.home() / ".openjarvis" / "zalo.json"
LOG = Path.home() / ".openjarvis" / "zalo.log"
API = "https://bot-api.zaloplatforms.com/bot{token}/{method}"
MAX_TEXT = 2000


def count_sent(n: int = 1) -> None:
    """Count messages the bot sent this month (Zalo has a monthly bot quota)."""
    try:
        import datetime

        p = Path.home() / ".openjarvis" / "usage.json"
        u = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        month = datetime.date.today().strftime("%Y-%m")
        z = u.get("zalo") or {}
        if z.get("month") != month:
            z = {"month": month, "sent": 0}
        z["sent"] += n
        u["zalo"] = z
        p.write_text(json.dumps(u), encoding="utf-8")
    except Exception:
        pass


def api(token: str, method: str, http_timeout: float = 70, **params) -> dict:
    r = httpx.post(API.format(token=token, method=method), json=params, timeout=http_timeout)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "error_code": r.status_code}


def send(token: str, chat_id: str, text: str) -> None:
    text = text.strip() or "(trống)"
    for i in range(0, len(text), MAX_TEXT):
        api(token, "sendMessage", chat_id=chat_id, text=text[i:i + MAX_TEXT])
        count_sent()


def next_message(token: str) -> dict | None:
    """Wait for one incoming event; return its message dict or None on timeout."""
    res = api(token, "getUpdates", http_timeout=45, timeout="30")
    if not res.get("ok"):
        return None
    result = res.get("result") or {}
    if isinstance(result, list):  # be tolerant if Zalo ever returns a list
        result = result[0] if result else {}
    return result.get("message") if result.get("event_name", "").startswith("message.") else None


def ask_jarvis(question: str, history: list) -> str:
    prompt = question
    if history:
        recent = "\n".join(f"Người dùng: {q}\nJarvis: {a}" for q, a in history[-3:])
        prompt = f"(Hội thoại trước qua Zalo:\n{recent}\n)\nCâu hỏi mới: {question}"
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


def handle(token: str, owner: str, text: str, history: list, sent_at: float | None = None) -> None:
    """Answer one message from the owner."""
    text = (text or "").strip()
    if not text:
        send(token, owner, "Hiện tôi chỉ đọc được tin nhắn chữ.")
        return
    if text.lower() in ("/new", "mới"):
        history.clear()
        send(token, owner, "Đã bắt đầu cuộc trò chuyện mới.")
        return
    api(token, "sendChatAction", http_timeout=20, chat_id=owner, action="typing")
    ensure_model()
    question = text
    if sent_at and time.time() - sent_at > 90:  # sent while the PC was off or asleep
        when = time.strftime("%H:%M %d/%m", time.localtime(sent_at))
        question = (f"(Tin nhắn này được gửi lúc {when}, khi máy tính đang tắt; bây giờ là "
                    f"{time.strftime('%H:%M %d/%m')}. Nếu là việc cần làm hoặc lời nhắc thì làm ngay.)\n{text}")
    answer = ask_jarvis(question, history)
    history.append((text, answer))
    del history[:-6]
    send(token, owner, answer)


def run_direct(token: str, owner: str) -> None:
    """Long-poll Zalo directly (only works while the PC is on)."""
    api(token, "deleteWebhook", http_timeout=20)
    seen: deque = deque(maxlen=200)
    history: list = []
    while True:
        try:
            msg = next_message(token)
        except Exception:
            time.sleep(10)
            continue
        if not msg or msg.get("message_id") in seen:
            continue
        seen.append(msg.get("message_id"))
        if str((msg.get("chat") or {}).get("id", "")) == owner:
            handle(token, owner, msg.get("text") or "", history)


def run_relay(token: str, owner: str, relay: dict) -> None:
    """Pull messages from the Cloudflare relay, which keeps them while the PC is off."""
    url, headers = relay["url"].rstrip("/") + "/pull", {"Authorization": f"Bearer {relay['key']}"}
    history: list = []
    ack = 0
    while True:
        try:
            msgs = httpx.get(url, params={"ack": ack}, headers=headers, timeout=30).json().get("messages", [])
        except Exception:
            time.sleep(15)
            continue
        if not msgs:
            time.sleep(4)
            continue
        for m in msgs:
            try:
                handle(token, owner, m.get("text") or "", history, (m.get("date") or 0) / 1000 or None)
            except Exception as exc:
                LOG.write_text(f"{time.ctime()}: {exc!r}\n", encoding="utf-8")
            ack = m["id"]


def main() -> None:
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    token, owner = conf["token"], str(conf["chat_id"])
    if conf.get("relay"):
        run_relay(token, owner, conf["relay"])
    else:
        run_direct(token, owner)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        LOG.write_text(f"{time.ctime()}: {exc!r}\n", encoding="utf-8")
        raise
