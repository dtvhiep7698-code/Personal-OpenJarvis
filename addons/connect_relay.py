r"""Put a free always-on mailbox for Zalo on Cloudflare, so messages sent while the
PC is off or asleep are kept and answered when it comes back.

  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_relay.py"

Needs: Zalo already connected (connect_zalo.py), Node.js, and a free Cloudflare
account (https://dash.cloudflare.com/sign-up). A browser opens once so you can
let Wrangler (Cloudflare's official tool) use your account.

Turn it off again (back to direct Zalo polling):  connect_relay.py --off
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

HOME = Path.home() / ".openjarvis"
CONF = HOME / "zalo.json"
WORK = HOME / "relay"
SRC = Path(__file__).resolve().parent / "relay"
ZALO = "https://bot-api.zaloplatforms.com/bot{token}/{method}"


def relay_name(conf: dict) -> str:
    """One relay per computer: jarvis-zalo-<computer name>. The first PC keeps 'jarvis-zalo'."""
    relay = conf.get("relay") or {}
    if relay.get("name"):
        return relay["name"]
    if relay.get("url", "").startswith("https://jarvis-zalo."):
        return "jarvis-zalo"
    host = re.sub(r"[^a-z0-9]+", "-", os.environ.get("COMPUTERNAME", "pc").lower()).strip("-")[:40] or "pc"
    return f"jarvis-zalo-{host}"


NAME = "jarvis-zalo"


def wrangler(*args: str, capture: bool = False) -> subprocess.CompletedProcess:
    npx = shutil.which("npx") or shutil.which("npx.cmd")
    if not npx:
        sys.exit("Chưa có Node.js. Cài từ https://nodejs.org rồi chạy lại.")
    cmd = [npx, "--yes", "wrangler@4", *args]
    if capture:
        return subprocess.run(cmd, cwd=WORK, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return subprocess.run(cmd, cwd=WORK)


def zalo(token: str, method: str, **params) -> dict:
    return httpx.post(ZALO.format(token=token, method=method), json=params, timeout=60).json()


def restart_bot() -> None:
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Stop-ScheduledTask -TaskName 'Jarvis Zalo' -ErrorAction SilentlyContinue;"
                    "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'zalo_bot\\.py' } |"
                    " ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue };"
                    "Start-ScheduledTask -TaskName 'Jarvis Zalo'"])


def turn_off(conf: dict) -> None:
    name = relay_name(conf)
    zalo(conf["token"], "deleteWebhook")
    conf.pop("relay", None)
    CONF.write_text(json.dumps(conf), encoding="utf-8")
    restart_bot()
    print("Đã tắt trạm. Bot Zalo quay lại nhận tin trực tiếp (chỉ khi máy bật).")
    print(f"Trạm vẫn nằm trên Cloudflare; xóa hẳn bằng: npx wrangler delete {name}")


def main() -> None:
    if not CONF.exists():
        sys.exit("Hãy kết nối Zalo trước bằng connect_zalo.py.")
    conf = json.loads(CONF.read_text(encoding="utf-8"))
    if "--off" in sys.argv:
        return turn_off(conf)

    global NAME
    NAME = relay_name(conf)
    WORK.mkdir(parents=True, exist_ok=True)
    for f in ("worker.js", "schema.sql"):
        shutil.copy(SRC / f, WORK / f)

    print("[1/6] Đăng nhập Cloudflare...")
    if "You are logged in" not in wrangler("whoami", capture=True).stdout:
        print("     Trình duyệt sẽ mở. Đăng nhập Cloudflare và bấm Allow để cho Wrangler dùng tài khoản.")
        wrangler("login")
        if "You are logged in" not in wrangler("whoami", capture=True).stdout:
            sys.exit("Chưa đăng nhập được Cloudflare. Chạy lại script nhé.")

    print("[2/6] Tạo cơ sở dữ liệu D1...")
    find = lambda: next((d for d in json.loads(wrangler("d1", "list", "--json", capture=True).stdout or "[]")
                         if d.get("name") == NAME), None)
    db = find()
    if not db:
        wrangler("d1", "create", NAME, capture=True)
        db = find()
    if not db:
        sys.exit("Không tạo được cơ sở dữ liệu D1.")
    (WORK / "wrangler.toml").write_text(
        f'name = "{NAME}"\nmain = "worker.js"\ncompatibility_date = "2026-01-01"\nworkers_dev = true\n\n'
        f'[[d1_databases]]\nbinding = "DB"\ndatabase_name = "{NAME}"\ndatabase_id = "{db.get("uuid") or db.get("id")}"\n',
        encoding="utf-8")
    r = wrangler("d1", "execute", NAME, "--remote", "--file", "schema.sql", "--yes", capture=True)
    if r.returncode:
        print(r.stdout[-800:], r.stderr[-800:])
        sys.exit("Không tạo được bảng dữ liệu.")

    print("[3/6] Đưa trạm lên Cloudflare...")
    r = wrangler("deploy", capture=True)
    out = r.stdout + r.stderr
    m = re.search(r"https://[\w.-]+\.workers\.dev", out)
    if r.returncode or not m:
        print(out[-1500:])
        print("\nNếu lỗi nói chưa có 'workers.dev subdomain': mở https://dash.cloudflare.com → Workers & Pages "
              "một lần (Cloudflare sẽ tạo tên miền con), rồi chạy lại script.")
        sys.exit(1)
    url = m.group(0)

    print("[4/6] Cài khóa bí mật cho trạm...")
    keys = {"BOT_TOKEN": conf["token"], "OWNER_CHAT": str(conf["chat_id"]),
            "ZALO_SECRET": secrets.token_hex(24), "PC_KEY": secrets.token_hex(24)}
    tmp = WORK / "secrets.tmp.json"
    tmp.write_text(json.dumps(keys), encoding="utf-8")
    try:
        r = wrangler("secret", "bulk", str(tmp), capture=True)
    finally:
        tmp.unlink(missing_ok=True)
    if r.returncode:
        print(r.stderr[-800:])
        sys.exit("Không cài được khóa bí mật.")

    print("[5/6] Kiểm tra trạm (lần đầu có thể mất vài phút)...")
    import time

    for _ in range(50):  # a new workers.dev name and new secrets can take a few minutes
        try:
            if httpx.get(url + "/pull", headers={"Authorization": f"Bearer {keys['PC_KEY']}"}, timeout=20).status_code == 200:
                break
        except Exception:
            pass
        time.sleep(3)
    else:
        sys.exit(f"Trạm chưa trả lời đúng tại {url}. Thử chạy lại sau một phút.")

    print("[6/6] Chuyển tin Zalo về trạm...")
    res = zalo(conf["token"], "setWebhook", url=url + "/zalo", secret_token=keys["ZALO_SECRET"])
    if not res.get("ok"):
        sys.exit(f"Zalo không nhận địa chỉ trạm: {res.get('description') or res}")
    conf["relay"] = {"url": url, "key": keys["PC_KEY"], "name": NAME}
    CONF.write_text(json.dumps(conf), encoding="utf-8")
    restart_bot()
    print(f"\nXong! Trạm đang chạy tại {url}")
    print("Tin Zalo gửi lúc máy tắt sẽ được giữ lại và Jarvis trả lời khi máy bật.")
    print("Tắt trạm: chạy lại script này với --off")


if __name__ == "__main__":
    main()
