r"""Connect a mailbox to Jarvis with an App Password (IMAP, read-only).

Run:  & "$env:USERPROFILE\OpenJarvis\.venv\Scripts\python.exe" "$env:USERPROFILE\OpenJarvis\addons\connect_gmail.py"
Run it again to add more mailboxes. The password is typed hidden, checked
against the mail server, then saved (readable only by your Windows account).
"""
import getpass
import re
import sys
from pathlib import Path

from openjarvis.connectors.gmail_imap import GmailIMAPConnector

folder = Path.home() / ".openjarvis" / "connectors"
primary = folder / "gmail_imap.json"

email = input("Địa chỉ email: ").strip()
password = getpass.getpass("App Password (16 ký tự, sẽ không hiện khi gõ): ").replace(" ", "").strip()

if primary.exists():
    slug = re.sub(r"[^a-z0-9]+", "_", email.lower()).strip("_")
    path = folder / f"email_{slug}.json"
else:
    path = primary

print("Đang kiểm tra đăng nhập...")
try:
    GmailIMAPConnector(credentials_path=str(path)).connect_with_credentials(email, password)
except Exception as exc:
    print(f"Kết nối thất bại: {exc}")
    print("Kiểm tra lại: App Password đúng chưa, và IMAP đã bật trong cài đặt email chưa.")
    sys.exit(1)

accounts = [primary] + sorted(folder.glob("email_*.json"))
print(f"Đã kết nối {email}! Jarvis hiện đọc {sum(p.exists() for p in accounts)} hộp thư.")
print("Hãy hỏi Jarvis: 'Tóm tắt email chưa đọc của tôi.'")
