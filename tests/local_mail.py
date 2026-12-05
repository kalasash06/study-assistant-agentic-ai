"""Local test inbox for rehearsals: SMTP on 1025 delivers into an IMAP mailbox on 1143.
Needs:  pip install pymap aiosmtpd   (a separate virtualenv is fine). Login: demouser / demopass.
This is NOT real internet email; use a real SMTP account and inbox for the submission demo."""
import imaplib
import subprocess
import sys
import time
from pathlib import Path

from aiosmtpd.controller import Controller


class Deliver:
    async def handle_DATA(self, server, session, envelope):
        box = imaplib.IMAP4("127.0.0.1", 1143)
        box.login("demouser", "demopass")
        status, _ = box.append("INBOX", None, None, envelope.original_content)
        box.logout()
        return "250 OK" if status == "OK" else "451 delivery failed"


imap = subprocess.Popen([str(Path(sys.executable).parent / "pymap"), "--host", "127.0.0.1", "--port", "1143",
                         "dict", "--demo-data"])
time.sleep(2)
smtp = Controller(Deliver(), hostname="127.0.0.1", port=1025)
smtp.start()
try:
    imap.wait()
finally:
    smtp.stop()
    imap.terminate()
