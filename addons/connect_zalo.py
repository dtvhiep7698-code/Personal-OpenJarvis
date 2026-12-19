r"""Connect Jarvis to Zalo so you can message it from your phone.

  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_zalo.py"

1. In the Zalo app, search for the official account "Zalo Bot Manager", open
   it and choose "Tạo bot". Give it a name starting with "Bot" (e.g. "Bot Jarvis").
   Zalo then sends you the bot's token in a message.
2. Run this script and paste the token (it is not shown while you type).
3. Send any message to your new bot from your own Zalo account. The script shows
   who sent it; confirm it is you. Only that account will get answers from Jarvis.
"""
from __future__ import annotations

import getpass
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

CONF = Path.home() / ".openjarvis" / "zalo.json"
HERE = Path(__file__).resolve().parent
TASK = "Jarvis Zalo"
API = "https://bot-api.zaloplatforms.com/bot{token}/{method}"


def api(token: str, method: str, http_timeout: float = 60, **params) -> dict:
    r = httpx.post(API.format(token=token, method=method), json=params, timeout=http_timeout)
    try:
        return r.json()
    except ValueError:
        return {"ok": False, "error_code": r.status_code}


def main() -> None:
    token = getpass.getpass("Token của bot Zalo (sẽ không hiện khi dán): ").strip()
    me = api(token, "getMe")
    if not me.get("ok"):
        print("Token không đúng. Hãy chép lại token mà Zalo Bot Manager gửi cho bạn.")
        return
    name = me["result"].get("account_name", "bot")
    api(token, "deleteWebhook")
    print(f"\nĐã nhận bot ({name}). Mở Zalo, vào cuộc trò chuyện với bot của bạn và gửi một tin bất kỳ.")
    print("Đang chờ tin nhắn (tối đa 5 phút)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        try:
            res = api(token, "getUpdates", http_timeout=45, timeout="30")
        except Exception:  # network hiccup or long-poll timeout: just wait again
            time.sleep(2)
            continue
        result = res.get("result") or {}
        if isinstance(result, list):
            result = result[0] if result else {}
        msg = result.get("message") or {}
        chat = msg.get("chat") or {}
        if not chat.get("id"):
            continue
        who = (msg.get("from") or {}).get("display_name", "?")
        ans = input(f"\nNhận tin từ: {who}. Đây có phải bạn không? (c/k): ").strip().lower()
        if not (ans.startswith("c") or ans.startswith("y")):
            print("Bỏ qua. Hãy gửi tin từ tài khoản Zalo của bạn.")
            continue
        CONF.write_text(json.dumps({"token": token, "chat_id": str(chat["id"]), "bot": name}), encoding="utf-8")
        api(token, "sendMessage", chat_id=str(chat["id"]), text="Đã kết nối với Jarvis trên máy tính. Hãy hỏi tôi bất cứ điều gì.")
        pyw = Path(sys.executable).with_name("pythonw.exe")
        ps = (
            f"$a = New-ScheduledTaskAction -Execute '{pyw}' -Argument '\"{HERE / 'zalo_bot.py'}\"';"
            "$t = New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"; $t.Delay = 'PT45S';"
            "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
            "-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1);"
            f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force | Out-Null;"
            f"Stop-ScheduledTask -TaskName '{TASK}'; Start-ScheduledTask -TaskName '{TASK}'"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps])
        print("\nXong! Jarvis đang chạy nền và sẽ trả lời bạn trên Zalo.")
        print("Nó tự khởi động mỗi khi bạn đăng nhập máy tính.")
        return
    print("Hết thời gian chờ. Chạy lại script và gửi tin cho bot nhé.")


if __name__ == "__main__":
    main()
