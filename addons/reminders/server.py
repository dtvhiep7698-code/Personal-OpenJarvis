"""Jarvis reminders: a minimal MCP server (stdio, newline-delimited JSON-RPC).

Tools: set_reminder, list_reminders, cancel_reminder.
Each reminder is a one-time Windows scheduled task that runs fire.py, so it
fires even when Jarvis is closed (and catches up after a reboot).
Reminders are stored in ~/.openjarvis/reminders.json.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import uuid
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
STORE = Path.home() / ".openjarvis" / "reminders.json"
PYTHONW = Path(sys.executable).with_name("pythonw.exe")
TASK_PREFIX = "JarvisReminder-"
NO_WINDOW = 0x08000000


def _load() -> dict:
    try:
        return json.loads(STORE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _ps(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        capture_output=True, text=True, creationflags=NO_WINDOW,
    )


def _parse_when(minutes, time_str) -> datetime:
    now = datetime.now()
    if minutes not in (None, ""):
        m = float(minutes)
        if m <= 0:
            raise ValueError("minutes must be greater than 0")
        return now + timedelta(minutes=m)
    if not time_str:
        raise ValueError("give either 'minutes' or 'time'")
    s = str(time_str).strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y %H:%M"):
        try:
            when = datetime.strptime(s, fmt)
            break
        except ValueError:
            continue
    else:
        hm = s.lower().replace("h", ":").rstrip(":")
        parts = hm.split(":")
        hour, minute = int(parts[0]), int(parts[1]) if len(parts) > 1 and parts[1] else 0
        when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
    if when <= now:
        raise ValueError("that time is already in the past")
    return when


def set_reminder(message: str, minutes=None, time=None) -> str:
    when = _parse_when(minutes, time)
    rid = uuid.uuid4().hex[:6]
    task = TASK_PREFIX + rid
    script = (
        f"$a = New-ScheduledTaskAction -Execute '{PYTHONW}' "
        f"-Argument '\"{HERE / 'fire.py'}\" {rid}';"
        f"$t = New-ScheduledTaskTrigger -Once -At (Get-Date '{when.isoformat(timespec='seconds')}');"
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries "
        "-DontStopIfGoingOnBatteries;"
        f"Register-ScheduledTask -TaskName '{task}' -Action $a -Trigger $t -Settings $s "
        "-Description 'Jarvis reminder' -Force | Out-Null"
    )
    res = _ps(script)
    if res.returncode != 0:
        raise RuntimeError("could not schedule reminder: " + res.stderr.strip()[:300])
    data = _load()
    data[rid] = {"message": message, "when": when.isoformat(timespec="seconds")}
    _save(data)
    return f"Reminder {rid} set for {when.strftime('%H:%M:%S %d/%m/%Y')}: {message}"


def list_reminders() -> str:
    data = _load()
    now = datetime.now()
    items = [
        f"{rid}: {r['when'].replace('T', ' ')} - {r['message']}"
        for rid, r in sorted(data.items(), key=lambda kv: kv[1]["when"])
        if datetime.fromisoformat(r["when"]) > now - timedelta(minutes=1)
    ]
    return "\n".join(items) if items else "No upcoming reminders."


def cancel_reminder(reminder_id: str) -> str:
    data = _load()
    rid = str(reminder_id).strip()
    if rid not in data:
        return f"No reminder with id {rid}."
    _ps(f"Unregister-ScheduledTask -TaskName '{TASK_PREFIX}{rid}' -Confirm:$false")
    msg = data.pop(rid)["message"]
    _save(data)
    return f"Cancelled reminder {rid}: {msg}"


ALARMS = Path.home() / ".openjarvis" / "alarms.json"
ALARM_PREFIX = "JarvisAlarm-"
_DAY_NAMES = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday",
              "fri": "Friday", "sat": "Saturday", "sun": "Sunday"}
_DAY_VI = {"Monday": "Thứ Hai", "Tuesday": "Thứ Ba", "Wednesday": "Thứ Tư", "Thursday": "Thứ Năm",
           "Friday": "Thứ Sáu", "Saturday": "Thứ Bảy", "Sunday": "Chủ Nhật"}


def _alarms_load() -> dict:
    try:
        return json.loads(ALARMS.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _alarms_save(data: dict) -> None:
    ALARMS.parent.mkdir(parents=True, exist_ok=True)
    ALARMS.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def set_alarm(time: str, repeat: str = "once", label: str = "") -> str:
    """Real alarm clock: Windows scheduled task that wakes the PC and rings."""
    hm = str(time).strip().lower().replace("h", ":").rstrip(":")
    parts = hm.split(":")
    hour, minute = int(parts[0]), int(parts[1]) if len(parts) > 1 and parts[1] else 0
    if not (0 <= hour < 24 and 0 <= minute < 60):
        raise ValueError("time must be HH:MM in 24h format")
    at = f"{hour:02d}:{minute:02d}"
    rep = (repeat or "once").strip().lower()
    if rep in ("once", "", "một lần"):
        when = _parse_when(None, at)
        trigger = f"New-ScheduledTaskTrigger -Once -At (Get-Date '{when.isoformat(timespec='seconds')}')"
        desc = f"một lần lúc {at} ngày {when.strftime('%d/%m')}"
        rep = "once"
    elif rep in ("daily", "every day", "hằng ngày", "mỗi ngày"):
        trigger, desc, rep = f"New-ScheduledTaskTrigger -Daily -At '{at}'", f"{at} mỗi ngày", "daily"
    else:
        if rep in ("weekdays", "ngày thường"):
            days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
        elif rep in ("weekends", "cuối tuần"):
            days = ["Saturday", "Sunday"]
        else:
            days = [_DAY_NAMES[d.strip()[:3]] for d in rep.split(",") if d.strip()[:3] in _DAY_NAMES]
            if not days:
                raise ValueError("repeat must be once, daily, weekdays, weekends or days like 'mon,wed,fri'")
        trigger = f"New-ScheduledTaskTrigger -Weekly -DaysOfWeek {','.join(days)} -At '{at}'"
        desc = f"{at} vào " + ", ".join(_DAY_VI[d] for d in days)
    aid = uuid.uuid4().hex[:6]
    script = (
        f"$a = New-ScheduledTaskAction -Execute '{PYTHONW}' -Argument '\"{HERE / 'alarm.py'}\" {aid}';"
        f"$t = {trigger};"
        "$s = New-ScheduledTaskSettingsSet -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries "
        "-ExecutionTimeLimit (New-TimeSpan -Minutes 10);"
        f"Register-ScheduledTask -TaskName '{ALARM_PREFIX}{aid}' -Action $a -Trigger $t -Settings $s "
        "-Description 'Jarvis alarm' -Force | Out-Null"
    )
    res = _ps(script)
    if res.returncode != 0:
        raise RuntimeError("could not create alarm: " + res.stderr.strip()[:300])
    data = _alarms_load()
    data[aid] = {"time": at, "repeat": rep, "label": label.strip(), "desc": desc}
    _alarms_save(data)
    return f"Đã đặt báo thức {aid}: {desc}" + (f" ({label.strip()})" if label.strip() else "") + \
        ". Báo thức nằm trong Windows Task Scheduler, vẫn kêu kể cả khi Jarvis tắt hoặc máy khởi động lại."


def list_alarms() -> str:
    data = _alarms_load()
    if not data:
        return "Chưa có báo thức nào."
    return "\n".join(f"{aid}: {a['desc']}" + (f" - {a['label']}" if a["label"] else "")
                     for aid, a in sorted(data.items(), key=lambda kv: kv[1]["time"]))


def cancel_alarm(alarm_id: str = "", time: str = "") -> str:
    data = _alarms_load()
    aid = str(alarm_id).strip()
    if aid not in data and time:
        t = str(time).strip().replace("h", ":")
        aid = next((k for k, a in data.items() if a["time"].lstrip("0") == t.lstrip("0") or a["time"] == t), "")
    if aid not in data:
        return "Không tìm thấy báo thức đó. Hãy gọi list_alarms để xem danh sách."
    _ps(f"Unregister-ScheduledTask -TaskName '{ALARM_PREFIX}{aid}' -Confirm:$false")
    a = data.pop(aid)
    _alarms_save(data)
    return f"Đã hủy báo thức {a['desc']}."


_WMO = {
    0: "trời quang", 1: "ít mây", 2: "có mây", 3: "nhiều mây", 45: "sương mù", 48: "sương mù",
    51: "mưa phùn nhẹ", 53: "mưa phùn", 55: "mưa phùn dày", 61: "mưa nhẹ", 63: "mưa vừa",
    65: "mưa to", 80: "mưa rào nhẹ", 81: "mưa rào", 82: "mưa rào rất to", 95: "dông",
    96: "dông kèm mưa đá", 99: "dông kèm mưa đá",
}


def weather(city: str = "Ho Chi Minh City", days: int = 1) -> str:
    """Current weather + short forecast from Open-Meteo (free, no API key)."""
    import httpx

    city = city or "Ho Chi Minh City"
    geo = httpx.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city, "count": 1, "language": "vi"}, timeout=15,
    ).json()
    if not geo.get("results"):
        return f"Không tìm thấy địa điểm '{city}'."
    place = geo["results"][0]
    days = max(1, min(int(days or 1), 7))
    data = httpx.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": place["latitude"], "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": "auto", "forecast_days": days,
        }, timeout=15,
    ).json()
    cur = data["current"]
    lines = [
        f"{place['name']}, {place.get('country', '')} (giờ địa phương {cur['time'].replace('T', ' ')}): "
        f"{_WMO.get(cur['weather_code'], 'không rõ')}, {cur['temperature_2m']}°C "
        f"(cảm giác {cur['apparent_temperature']}°C), độ ẩm {cur['relative_humidity_2m']}%, "
        f"gió {cur['wind_speed_10m']} km/h."
    ]
    d = data["daily"]
    for i, day in enumerate(d["time"]):
        lines.append(
            f"{day}: {_WMO.get(d['weather_code'][i], 'không rõ')}, {d['temperature_2m_min'][i]}-"
            f"{d['temperature_2m_max'][i]}°C, khả năng mưa {d['precipitation_probability_max'][i]}%."
        )
    return "\n".join(lines)


def news(topic: str = "", limit: int = 8) -> str:
    """Latest news headlines from Google News (Vietnamese edition), newest first."""
    import xml.etree.ElementTree as ET
    from email.utils import parsedate_to_datetime

    import httpx

    params = {"hl": "vi", "gl": "VN", "ceid": "VN:vi"}
    if topic:
        url = "https://news.google.com/rss/search"
        params["q"] = f"{topic} when:3d"
    else:
        url = "https://news.google.com/rss"
    resp = httpx.get(url, params=params, timeout=15, follow_redirects=True)
    items = []
    for it in ET.fromstring(resp.content).iter("item"):
        try:
            when = parsedate_to_datetime(it.findtext("pubDate")).astimezone()
        except Exception:
            continue
        items.append((when, it.findtext("title") or ""))
    if not items:
        return f"Không tìm thấy tin mới về '{topic}'." if topic else "Không lấy được tin tức."
    items.sort(key=lambda x: x[0], reverse=True)
    lines = [f"- {w.strftime('%H:%M %d/%m')}: {t}" for w, t in items[: max(1, min(int(limit or 8), 20))]]
    head = f"Tin mới nhất về '{topic}'" if topic else "Tin nổi bật mới nhất"
    return head + f" (bây giờ là {datetime.now().strftime('%H:%M %d/%m/%Y')}):\n" + "\n".join(lines)


def _email_accounts() -> list:
    from openjarvis.connectors.oauth import load_tokens

    folder = Path.home() / ".openjarvis" / "connectors"
    files = [folder / "gmail_imap.json"] + sorted(folder.glob("email_*.json"))
    accounts = []
    for f in files:
        tok = load_tokens(str(f)) if f.exists() else None
        if tok and tok.get("email") and tok.get("password"):
            accounts.append(tok)
    return accounts


def unread_emails(hours: float = 24, limit: int = 10) -> str:
    """Unread emails from every connected mailbox (read-only, stays unread)."""
    import email as email_lib
    import imaplib
    from email.utils import parsedate_to_datetime

    from openjarvis.connectors.gmail_imap import _decode_header, _extract_text_body

    accounts = _email_accounts()
    if not accounts:
        return "Chưa kết nối hộp thư nào."
    since = (datetime.now() - timedelta(hours=float(hours or 24))).strftime("%d-%b-%Y")
    limit = max(1, min(int(limit or 10), 30))
    out = []
    for acc in accounts:
        addr = acc["email"]
        try:
            imap = imaplib.IMAP4_SSL(acc.get("imap_host") or "imap.gmail.com", int(acc.get("imap_port") or 993))
            imap.login(addr, acc["password"])
            imap.select("INBOX", readonly=True)
            _, data = imap.search(None, "UNSEEN", "SINCE", since)
            ids = data[0].split()
            out.append(f"Hộp thư {addr}: {len(ids)} thư chưa đọc trong {hours:g} giờ qua.")
            for mid in reversed(ids[-limit:]):
                _, msg_data = imap.fetch(mid, "(BODY.PEEK[])")
                msg = email_lib.message_from_bytes(msg_data[0][1])
                try:
                    when = parsedate_to_datetime(msg.get("Date")).astimezone().strftime("%H:%M %d/%m")
                except Exception:
                    when = ""
                body = " ".join((_extract_text_body(msg) or "").split())[:300]
                out.append(
                    f"- [{when}] Từ: {_decode_header(msg.get('From'))} | Tiêu đề: "
                    f"{_decode_header(msg.get('Subject'))} | Nội dung: {body}"
                )
            imap.logout()
        except Exception as exc:
            out.append(f"Hộp thư {addr}: lỗi khi đọc ({type(exc).__name__}).")
    return "\n".join(out)


CAL_TOKENS = Path.home() / ".openjarvis" / "connectors" / "jarvis_calendar.json"
CAL_API = "https://www.googleapis.com/calendar/v3"


def _cal_request(method: str, path: str, **kwargs):
    import httpx

    from openjarvis.connectors.oauth import load_tokens, refresh_google_token

    tok = load_tokens(str(CAL_TOKENS))
    if not tok:
        raise RuntimeError("Google Calendar chưa được kết nối.")
    for attempt in range(2):
        resp = httpx.request(
            method, CAL_API + path, timeout=20,
            headers={"Authorization": f"Bearer {tok['access_token']}"}, **kwargs,
        )
        if resp.status_code == 401 and attempt == 0:
            new = refresh_google_token(str(CAL_TOKENS))
            if not new:
                raise RuntimeError("Phiên Google Calendar hết hạn, cần kết nối lại.")
            tok["access_token"] = new
            continue
        resp.raise_for_status()
        return resp.json() if resp.content else {}


def _cal_tz() -> str:
    try:
        return _cal_request("GET", "/users/me/settings/timezone")["value"]
    except Exception:
        return "UTC"


def _fmt_event(ev: dict, tz) -> str:
    start = ev.get("start", {})
    if "dateTime" in start:
        when = datetime.fromisoformat(start["dateTime"]).astimezone(tz).strftime("%a %d/%m %H:%M")
    else:
        when = start.get("date", "") + " (cả ngày)"
    loc = f" @ {ev['location']}" if ev.get("location") else ""
    return f"- {when}: {ev.get('summary', '(không tiêu đề)')}{loc}"


def calendar_events(days: int = 7, query: str = "") -> str:
    from zoneinfo import ZoneInfo

    tz = ZoneInfo(_cal_tz())
    now = datetime.now(tz)
    params = {
        "timeMin": now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),
        "timeMax": (now + timedelta(days=max(1, min(int(days or 7), 60)))).isoformat(),
        "singleEvents": "true", "orderBy": "startTime", "maxResults": 50,
    }
    if query:
        params["q"] = query
    items = _cal_request("GET", "/calendars/primary/events", params=params).get("items", [])
    head = f"Lịch (múi giờ {tz.key}, bây giờ {now.strftime('%H:%M %a %d/%m/%Y')}):"
    if not items:
        return head + " không có sự kiện nào."
    return head + "\n" + "\n".join(_fmt_event(e, tz) for e in items)


def add_event(title: str, start: str, duration_minutes: float = 60, location: str = "",
              description: str = "", all_day: bool = False) -> str:
    from zoneinfo import ZoneInfo

    tzname = _cal_tz()
    tz = ZoneInfo(tzname)
    s = str(start).strip().replace("T", " ")
    if all_day:
        day = datetime.strptime(s[:10], "%Y-%m-%d").date()
        body = {"start": {"date": day.isoformat()},
                "end": {"date": (day + timedelta(days=1)).isoformat()}}
    else:
        st = datetime.strptime(s[:16], "%Y-%m-%d %H:%M")
        en = st + timedelta(minutes=float(duration_minutes or 60))
        body = {"start": {"dateTime": st.isoformat(), "timeZone": tzname},
                "end": {"dateTime": en.isoformat(), "timeZone": tzname}}
    body["summary"] = title
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    ev = _cal_request("POST", "/calendars/primary/events", json=body)
    return "Đã thêm vào Google Calendar:\n" + _fmt_event(ev, tz)


def exchange_rate(base: str = "USD", target: str = "VND", amount: float = 1) -> str:
    """Live currency exchange rate from open.er-api.com (free, no API key)."""
    import httpx

    base, target = (base or "USD").upper().strip(), (target or "VND").upper().strip()
    data = httpx.get(f"https://open.er-api.com/v6/latest/{base}", timeout=15).json()
    if data.get("result") != "success" or target not in data.get("rates", {}):
        return f"Không lấy được tỷ giá {base}/{target}."
    rate = data["rates"][target]
    amount = float(amount or 1)
    return (
        f"{amount:g} {base} = {amount * rate:,.2f} {target} (1 {base} = {rate:,.4f} {target}). "
        f"Tỷ giá tham khảo thị trường, cập nhật lúc {data.get('time_last_update_utc', '')}. "
        "Giá mua/bán tại ngân hàng có thể chênh lệch."
    )


NOTES = Path.home() / ".openjarvis" / "notes.json"


def _notes_load() -> list:
    try:
        return json.loads(NOTES.read_text(encoding="utf-8"))
    except Exception:
        return []


def _notes_save(items: list) -> None:
    NOTES.parent.mkdir(parents=True, exist_ok=True)
    NOTES.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")


def add_note(text: str, kind: str = "todo") -> str:
    items = _notes_load()
    nid = max([n["id"] for n in items] + [0]) + 1
    kind = "note" if str(kind).lower().startswith("note") else "todo"
    items.append({"id": nid, "text": text.strip(), "kind": kind, "done": False,
                  "created": datetime.now().strftime("%Y-%m-%d %H:%M")})
    _notes_save(items)
    return f"Đã ghi lại ({'việc cần làm' if kind == 'todo' else 'ghi chú'} số {nid}): {text.strip()}"


def list_notes(kind: str = "all", include_done: bool = False) -> str:
    items = [n for n in _notes_load() if include_done or not n["done"]]
    if kind in ("todo", "note"):
        items = [n for n in items if n["kind"] == kind]
    if not items:
        return "Danh sách trống."
    lines = []
    for n in items:
        mark = "[xong] " if n["done"] else ""
        label = "Việc" if n["kind"] == "todo" else "Ghi chú"
        lines.append(f"- {label} số {n['id']} ({n['created']}): {mark}{n['text']}")
    return "\n".join(lines)


def complete_note(note_id: int = 0, text: str = "", delete: bool = False) -> str:
    items = _notes_load()
    target = None
    for n in items:
        if (note_id and n["id"] == int(note_id)) or (text and text.lower() in n["text"].lower()):
            target = n
            break
    if target is None:
        return "Không tìm thấy mục đó trong danh sách."
    if delete:
        items.remove(target)
        msg = f"Đã xóa: {target['text']}"
    else:
        target["done"] = True
        msg = f"Đã đánh dấu xong: {target['text']}"
    _notes_save(items)
    return msg


SITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "gmail": "https://mail.google.com", "lịch": "https://calendar.google.com",
    "calendar": "https://calendar.google.com", "facebook": "https://www.facebook.com",
    "messenger": "https://www.messenger.com", "zalo": "https://chat.zalo.me",
    "maps": "https://maps.google.com", "bản đồ": "https://maps.google.com",
    "drive": "https://drive.google.com", "chatgpt": "https://chatgpt.com",
    "claude": "https://claude.ai", "netflix": "https://www.netflix.com",
    "tiktok": "https://www.tiktok.com", "shopee": "https://shopee.vn",
    "vnexpress": "https://vnexpress.net",
    "spotify web": "https://open.spotify.com",
}


def open_app(name: str, query: str = "") -> str:
    """Open an installed app, a known website or a URL on this PC."""
    import urllib.parse
    import webbrowser

    key = name.strip().lower()
    if key.startswith("http") or ("." in key and " " not in key):
        url = key if key.startswith("http") else "https://" + key
        webbrowser.open(url)
        return f"Đã mở {url}."
    if query and key in ("youtube", "google"):
        q = urllib.parse.quote_plus(query)
        url = (f"https://www.youtube.com/results?search_query={q}" if key == "youtube"
               else f"https://www.google.com/search?q={q}")
        webbrowser.open(url)
        return f"Đã tìm '{query}' trên {name}."
    # Installed apps first (Start menu, includes Store apps like Spotify)
    script = (
        "$n = $env:JARVIS_APP; $a = Get-StartApps | Where-Object { $_.Name -like \"*$n*\" } | "
        "Sort-Object { $_.Name.Length } | Select-Object -First 1; "
        "if ($a) { Start-Process ('shell:AppsFolder\\' + $a.AppID); $a.Name }"
    )
    env = dict(os.environ, JARVIS_APP=name.strip())
    res = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                         text=True, encoding="utf-8", env=env, creationflags=NO_WINDOW, timeout=30)
    opened = (res.stdout or "").strip()
    if opened:
        return f"Đã mở ứng dụng {opened}."
    if key in SITES:
        webbrowser.open(SITES[key])
        return f"Đã mở {name} trên trình duyệt."
    return f"Không tìm thấy ứng dụng hay trang web tên '{name}' trên máy."


def remember(fact: str) -> str:
    """Save a fact about the user to Jarvis's long-term memory."""
    from openjarvis.core.config import load_config
    from openjarvis.memory.store import create_fact_store

    mem = load_config().memory
    store = create_fact_store(mem.backend, path=mem.facts_path, max_facts=mem.max_facts)
    store.add(fact.strip(), source="user")
    return f"Đã ghi nhớ: {fact.strip()}"


def daily_briefing() -> str:
    """Gather today's weather, calendar, unread email and top news (in parallel)."""
    from concurrent.futures import ThreadPoolExecutor

    jobs = (("THỜI TIẾT", lambda: weather()),
            ("LỊCH HÔM NAY", lambda: calendar_events(days=1)),
            ("VIỆC CẦN LÀM", lambda: list_notes(kind="todo")),
            ("EMAIL CHƯA ĐỌC", lambda: unread_emails(hours=16, limit=6)),
            ("TIN TỨC", lambda: news(limit=5)))

    def run(job):
        label, fn = job
        try:
            return f"{label}:\n{fn()}"
        except RuntimeError as exc:
            return f"{label}: {exc}"
        except Exception as exc:
            return f"{label}: không lấy được ({type(exc).__name__})."

    with ThreadPoolExecutor(len(jobs)) as ex:
        parts = list(ex.map(run, jobs))
    return f"Bây giờ là {datetime.now().strftime('%H:%M, %A %d/%m/%Y')}.\n\n" + "\n\n".join(parts)


TOOLS = [
    {
        "name": "set_alarm",
        "description": (
            "Set a real alarm clock (báo thức) that rings with sound at a clock time, can "
            "repeat, wakes the PC from sleep and survives restarts. Use for 'đặt báo thức', "
            "'gọi tôi dậy'. For 'remind me in N minutes' use set_reminder instead."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "time": {"type": "string", "description": "24h clock time HH:MM, e.g. '06:30'."},
                "repeat": {"type": "string", "description": (
                    "'once' (default), 'daily', 'weekdays', 'weekends', or days like 'mon,wed,fri'.")},
                "label": {"type": "string", "description": "Optional label, e.g. 'Đi học'."},
            },
            "required": ["time"],
        },
    },
    {
        "name": "list_alarms",
        "description": "List all alarm clocks (báo thức) with their ids.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "cancel_alarm",
        "description": "Turn off / delete an alarm clock by id or by its time (HH:MM).",
        "inputSchema": {
            "type": "object",
            "properties": {"alarm_id": {"type": "string"}, "time": {"type": "string"}},
        },
    },
    {
        "name": "add_note",
        "description": (
            "Save a to-do item or a note (ghi lại, ghi chú, thêm việc cần làm). "
            "kind='todo' for tasks, kind='note' for information to keep. TASK REMINDERS go here: "
            "'nhắc tôi mua sữa', 'nhớ gửi báo cáo', 'việc cần làm: gọi thợ sửa ống nước' -> kind='todo' "
            "(keep any deadline in the text). Not for appointments with a date/time (use add_event)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "The note or task, in the user's language."},
                "kind": {"type": "string", "enum": ["todo", "note"]},
            },
            "required": ["text"],
        },
    },
    {
        "name": "list_notes",
        "description": "List saved to-do items and notes (việc cần làm, ghi chú) with their numbers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["all", "todo", "note"]},
                "include_done": {"type": "boolean"},
            },
        },
    },
    {
        "name": "complete_note",
        "description": (
            "Mark a to-do item as done, or delete it (delete=true). Identify it by "
            "number (note_id) or by a few words of its text."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "note_id": {"type": "integer"},
                "text": {"type": "string"},
                "delete": {"type": "boolean"},
            },
        },
    },
    {
        "name": "open_app",
        "description": (
            "Open an application or website on the user's computer (mở ứng dụng, mở "
            "trang web), e.g. Spotify, Zalo, YouTube, Word, Chrome, or a URL. For "
            "'play X on YouTube' or 'search X on Google' set name and query."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "App or site name, or a URL."},
                "query": {"type": "string", "description": "Optional search terms for YouTube/Google."},
            },
            "required": ["name"],
        },
    },
    {
        "name": "remember",
        "description": (
            "Save a lasting fact about the user to long-term memory when they ask you "
            "to remember something (hãy nhớ rằng...), e.g. a relative's name or birthday, "
            "a preference, or an ongoing project."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {"fact": {"type": "string", "description": (
                "The fact as a short sentence about 'người dùng' (third person), "
                "e.g. 'Mẹ của người dùng tên là Lan, sinh nhật ngày 5/3'.")}},
            "required": ["fact"],
        },
    },
    {
        "name": "daily_briefing",
        "description": (
            "Get everything for a morning briefing or daily summary (bản tin, tóm tắt "
            "hôm nay): weather, today's calendar, to-dos, unread email and top news."
        ),
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "calendar_events",
        "description": (
            "List the user's Google Calendar events (lịch, sự kiện, cuộc hẹn) from today "
            "for the next N days. Optional keyword filter."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {"type": "integer", "description": "Days ahead from today, default 7 (1 = today only)."},
                "query": {"type": "string", "description": "Optional keyword to search."},
            },
        },
    },
    {
        "name": "add_event",
        "description": (
            "Add an event to the user's Google Calendar (thêm lịch/sự kiện/cuộc hẹn). EVENT REMINDERS go "
            "here: anything happening at a date or time such as a meeting, class, exam, appointment, "
            "birthday, flight ('nhắc tôi họp lúc 3 giờ chiều mai', 'thứ Sáu khám răng 9h'). "
            "Google Calendar then notifies the user's phone even when the PC is off. "
            "start is local calendar time 'YYYY-MM-DD HH:MM' (24h) or 'YYYY-MM-DD' with "
            "all_day=true. Work out the exact date from today's date yourself."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string"},
                "start": {"type": "string", "description": "'YYYY-MM-DD HH:MM' or 'YYYY-MM-DD'."},
                "duration_minutes": {"type": "number", "description": "Default 60."},
                "location": {"type": "string"},
                "description": {"type": "string"},
                "all_day": {"type": "boolean"},
            },
            "required": ["title", "start"],
        },
    },
    {
        "name": "news",
        "description": (
            "Get the LATEST news headlines (tin tức mới nhất) from Google News, with "
            "publish times. Leave topic empty for today's top stories, or give a topic "
            "(e.g. 'bóng đá Việt Nam', 'giá xăng', 'công nghệ'). Use this for anything "
            "about news, current events or what happened recently."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "Topic to search; empty = top stories."},
                "limit": {"type": "integer", "description": "Number of headlines, default 8."},
            },
        },
    },
    {
        "name": "unread_emails",
        "description": (
            "Read the user's UNREAD emails from all connected mailboxes (email chưa đọc), "
            "with sender, subject, time and a short excerpt, so you can summarise them. "
            "Emails stay unread."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "hours": {"type": "number", "description": "How many hours back, default 24."},
                "limit": {"type": "integer", "description": "Max emails per mailbox, default 10."},
            },
        },
    },
    {
        "name": "exchange_rate",
        "description": (
            "Get the live exchange rate between two currencies (tỷ giá ngoại tệ), e.g. "
            "USD to VND, and convert an amount. Use 3-letter currency codes."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "base": {"type": "string", "description": "From currency, e.g. USD."},
                "target": {"type": "string", "description": "To currency, e.g. VND."},
                "amount": {"type": "number", "description": "Amount to convert. Default 1."},
            },
        },
    },
    {
        "name": "weather",
        "description": (
            "Get current weather and a forecast (thời tiết) for any city. Free, always "
            "available. Use the city name in English or Vietnamese."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "City name. Default: Ho Chi Minh City."},
                "days": {"type": "integer", "description": "Forecast days 1-7. Default 1."},
            },
        },
    },
    {
        "name": "set_reminder",
        "description": (
            "Set a short timer on THIS computer (hẹn giờ: 'sau 10 phút', 'trong 1 tiếng nữa'). "
            "Only for alerts within the next few hours; tasks go to add_note(kind='todo') and "
            "appointments go to add_event. At the chosen time the "
            "computer shows a notification and Jarvis speaks the message aloud. Use "
            "'minutes' for relative times (e.g. 'in 10 minutes' -> 10, 'in 2 hours' -> "
            "120) or 'time' for a clock time in 24h local time, 'HH:MM' (today, or "
            "tomorrow if already past) or 'YYYY-MM-DD HH:MM'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "message": {"type": "string", "description": "What to remind the user about, in the user's language."},
                "minutes": {"type": "number", "description": "Minutes from now."},
                "time": {"type": "string", "description": "Clock time 'HH:MM' or 'YYYY-MM-DD HH:MM'."},
            },
            "required": ["message"],
        },
    },
    {
        "name": "list_reminders",
        "description": "List upcoming reminders and timers with their ids.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "cancel_reminder",
        "description": "Cancel a reminder or timer by its id (from list_reminders).",
        "inputSchema": {
            "type": "object",
            "properties": {"reminder_id": {"type": "string"}},
            "required": ["reminder_id"],
        },
    },
]
HANDLERS = {"set_alarm": set_alarm, "list_alarms": list_alarms, "cancel_alarm": cancel_alarm, "add_note": add_note, "list_notes": list_notes, "complete_note": complete_note, "open_app": open_app, "remember": remember, "daily_briefing": daily_briefing, "calendar_events": calendar_events, "add_event": add_event, "news": news, "unread_emails": unread_emails, "exchange_rate": exchange_rate, "weather": weather, "set_reminder": set_reminder, "list_reminders": list_reminders, "cancel_reminder": cancel_reminder}


def _reply(msg_id, result=None, error=None) -> None:
    out = {"jsonrpc": "2.0", "id": msg_id}
    if error is not None:
        out["error"] = error
    else:
        out["result"] = result
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        msg_id, method = req.get("id"), req.get("method", "")
        if msg_id is None:  # notification
            continue
        params = req.get("params") or {}
        if method == "initialize":
            _reply(msg_id, {
                "protocolVersion": params.get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "jarvis-reminders", "version": "1.0"},
            })
        elif method == "tools/list":
            _reply(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            try:
                text = HANDLERS[name](**args)
                _reply(msg_id, {"content": [{"type": "text", "text": text}], "isError": False})
            except Exception as exc:  # report tool errors to the model
                _reply(msg_id, {"content": [{"type": "text", "text": f"Error: {exc}"}], "isError": True})
        elif method == "ping":
            _reply(msg_id, {})
        else:
            _reply(msg_id, error={"code": -32601, "message": f"Unknown method {method}"})


if __name__ == "__main__":
    main()
