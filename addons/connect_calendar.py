r"""Connect Google Calendar to Jarvis (view + add events only).

Run:  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_calendar.py"
Needs an OAuth Client ID/Secret ("Desktop app") from Google Cloud Console.
Your browser opens Google's sign-in page; you approve access there yourself.
"""
import getpass
import sys
from pathlib import Path

from openjarvis.connectors.oauth import run_oauth_flow

TOKENS = Path.home() / ".openjarvis" / "connectors" / "jarvis_calendar.json"
SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",            # xem + thêm sự kiện
    "https://www.googleapis.com/auth/calendar.settings.readonly",  # đọc múi giờ của lịch
]

client_id = input("Client ID: ").strip()
client_secret = getpass.getpass("Client Secret (không hiện khi gõ): ").strip()
print("Trình duyệt sẽ mở trang đăng nhập Google. Chọn tài khoản có lịch bạn muốn dùng và bấm Cho phép.")
print("Nếu thấy 'Google chưa xác minh ứng dụng này': bấm Nâng cao > Đi tới ... (không an toàn) - đây là app của chính bạn.")
try:
    tokens = run_oauth_flow(client_id, client_secret, SCOPES, str(TOKENS))
except Exception as exc:
    print(f"Kết nối thất bại: {exc}")
    sys.exit(1)
if not tokens.get("refresh_token"):
    print("Cảnh báo: Google không trả về refresh token; có thể phải kết nối lại sau 1 giờ.")
print("Đã kết nối Google Calendar! Hãy hỏi Jarvis: 'Tuần này tôi có lịch gì?'")
