r"""Connect Jarvis to your Telegram so you can message it from your phone.

  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_telegram.py"

1. In Telegram, open @BotFather, send /newbot, pick a name and a username
   ending in "bot". BotFather replies with a token.
2. Run this script and paste the token (it is not shown while you type).
3. Send any message to your new bot. The script shows who sent it; confirm
   it is you. Only that account will ever get answers from Jarvis.
"""
from __future__ import annotations

import getpass
import json
import subprocess
import sys
import time
from pathlib import Path

import httpx

CONF = Path.home() / ".openjarvis" / "telegram.json"
HERE = Path(__file__).resolve().parent
TASK = "Jarvis Telegram"


def api(token: str, method: str, **params):
    return httpx.post(f"https://api.telegram.org/bot{token}/{method}", json=params, timeout=70).json()


def main() -> None:
    token = getpass.getpass("Token của bot (từ BotFather, sẽ không hiện khi dán): ").strip()
    me = api(token, "getMe")
    if not me.get("ok"):
        print("Token không đúng. Hãy chép lại token từ BotFather.")
        return
    bot = me["result"]["username"]
    api(token, "deleteWebhook")
    old = api(token, "getUpdates", timeout=0).get("result", [])
    offset = old[-1]["update_id"] + 1 if old else None
    print(f"\nĐã nhận bot @{bot}. Bây giờ mở Telegram, tìm @{bot}, bấm Start rồi gửi một tin bất kỳ.")
    print("Đang chờ tin nhắn (tối đa 5 phút)...")
    deadline = time.time() + 300
    while time.time() < deadline:
        for u in api(token, "getUpdates", timeout=30, offset=offset).get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or {}
            chat = msg.get("chat", {})
            if chat.get("type") != "private":
                continue
            who = " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
            uname = f" (@{chat['username']})" if chat.get("username") else ""
            ans = input(f"\nNhận tin từ: {who}{uname}. Đây có phải bạn không? (c/k): ").strip().lower()
            if not ans.startswith("c") and not ans.startswith("y"):
                print("Bỏ qua. Hãy gửi tin từ tài khoản Telegram của bạn.")
                continue
            CONF.write_text(json.dumps({"token": token, "chat_id": chat["id"], "bot": bot}), encoding="utf-8")
            api(token, "sendMessage", chat_id=chat["id"], text="Đã kết nối với Jarvis trên máy tính. Hãy hỏi tôi bất cứ điều gì.")
            pyw = Path(sys.executable).with_name("pythonw.exe")
            ps = (
                f"$a = New-ScheduledTaskAction -Execute '{pyw}' -Argument '\"{HERE / 'telegram_bot.py'}\"';"
                "$t = New-ScheduledTaskTrigger -AtLogOn -User \"$env:USERDOMAIN\\$env:USERNAME\"; $t.Delay = 'PT45S';"
                "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
                "-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1);"
                f"Register-ScheduledTask -TaskName '{TASK}' -Action $a -Trigger $t -Settings $s -Force | Out-Null;"
                f"Stop-ScheduledTask -TaskName '{TASK}'; Start-ScheduledTask -TaskName '{TASK}'"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", ps])
            print(f"\nXong! Jarvis đang chạy nền và sẽ trả lời bạn trên Telegram (@{bot}).")
            print("Nó tự khởi động mỗi khi bạn đăng nhập máy tính.")
            return
    print("Hết thời gian chờ. Chạy lại script và gửi tin cho bot nhé.")


if __name__ == "__main__":
    main()
