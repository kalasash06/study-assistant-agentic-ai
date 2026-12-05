"""Prove delivery by finding the message in the recipient's mailbox over IMAP."""
import email
import imaplib
import time

from app.config import env


def find_email(token: str, timeout: float = 60, interval: float = 3) -> dict:
    deadline = time.time() + timeout
    last_error = ""
    while True:
        try:
            ssl = env("IMAP_SSL", "true").lower() == "true"
            cls = imaplib.IMAP4_SSL if ssl else imaplib.IMAP4
            box = cls(env("IMAP_HOST"), int(env("IMAP_PORT", "993")), timeout=30)
            try:
                box.login(env("IMAP_USER"), env("IMAP_PASSWORD"))
                for folder in ("INBOX", '"[Gmail]/Spam"'):
                    if box.select(folder, readonly=True)[0] != "OK":
                        continue
                    _, data = box.search(None, "SUBJECT", f'"{token}"')
                    ids = data[0].split()
                    if ids:
                        _, raw = box.fetch(ids[-1], "(RFC822)")
                        msg = email.message_from_bytes(raw[0][1])
                        body = "".join((p.get_payload(decode=True) or b"").decode(errors="replace")
                                       for p in msg.walk() if p.get_content_type() == "text/plain")
                        # The body must carry the token too, not only the subject line.
                        if token in body:
                            return {"received": True, "folder": folder.strip('"'),
                                    "subject": str(msg["Subject"]), "to": str(msg["To"]),
                                    "message_id": str(msg["Message-ID"])}
            finally:
                box.logout()
        except (OSError, imaplib.IMAP4.error) as exc:
            last_error = str(exc)
        if time.time() >= deadline:
            return {"received": False, "error": last_error or "Message not found before timeout"}
        time.sleep(interval)
