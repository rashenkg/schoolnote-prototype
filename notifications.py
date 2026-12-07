"""Deliver committed note events by SMTP or to a signed-in demo inbox."""
from __future__ import annotations

import logging
import os
import smtplib
import sqlite3
import ssl
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate
from pathlib import Path

from auth import normalize_email
from common import APIError, connect

DEMO_SENDER = "notifications@schoolnote.test"
STATUS_LABELS = {
    "received": "Received",
    "resubmitted": "Resubmitted for review",
    "approved": "Approved",
    "rejected": "Rejected",
    "needs_correction": "Returned for correction",
}
EVENT_DETAILS = """
    SELECT q.notification_id, q.message_key, q.note_id, q.created_at, q.attempts,
           CASE WHEN q.resubmission_review_id IS NOT NULL THEN 'resubmitted'
                ELSE COALESCE(h.review_status, 'received') END AS status, h.comment,
           a.email, q.delivered_to
    FROM note_notifications q
    JOIN notes n ON n.note_id = q.note_id
    JOIN accounts a ON a.user_id = n.user_id
    LEFT JOIN note_review_history h ON h.review_id = q.review_id
"""
LOGGER = logging.getLogger(__name__)
CLAIM_SECONDS = 120


@dataclass(frozen=True)
class SmtpSettings:
    host: str
    port: int
    sender: str
    username: str = ""
    password: str = ""

    @classmethod
    def from_environment(cls) -> SmtpSettings:
        host = os.getenv("SCHOOLNOTE_SMTP_HOST", "").strip()
        if not host:
            raise ValueError("Set SCHOOLNOTE_SMTP_HOST for SMTP delivery.")
        try:
            port = int(os.getenv("SCHOOLNOTE_SMTP_PORT", "587"))
        except ValueError:
            port = 0
        if not 1 <= port <= 65535:
            raise ValueError("Set SCHOOLNOTE_SMTP_PORT to a port between 1 and 65535.")
        try:
            sender = normalize_email(os.getenv("SCHOOLNOTE_SMTP_FROM"))
        except APIError as exc:
            raise ValueError("Set SCHOOLNOTE_SMTP_FROM to a valid sender email.") from exc
        username = os.getenv("SCHOOLNOTE_SMTP_USERNAME", "")
        password = os.getenv("SCHOOLNOTE_SMTP_PASSWORD", "")
        if bool(username) != bool(password):
            raise ValueError("Set both SCHOOLNOTE_SMTP_USERNAME and SCHOOLNOTE_SMTP_PASSWORD, or neither.")
        return cls(host, port, sender, username, password)

    def send(self, message: EmailMessage) -> None:
        client = smtplib.SMTP(self.host, self.port, timeout=5)
        try:
            client.starttls(context=ssl.create_default_context())
            if self.username:
                client.login(self.username, self.password)
            client.send_message(message)
        finally:
            client.close()


def build_message(event: sqlite3.Row, sender: str, recipient: str) -> EmailMessage:
    status = STATUS_LABELS[event["status"]]
    body = [
        f"SchoolNote absence note #{event['note_id']}",
        f"Status: {status}",
    ]
    if event["comment"]:
        body.extend(("", "Staff comment:", event["comment"]))
    body.extend(("", "Sign in to SchoolNote to view your submission."))
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = f"SchoolNote: {status}"
    message["Date"] = formatdate(event["created_at"])
    message["Message-ID"] = f"<{event['message_key']}@schoolnote.test>"
    message.set_content("\n".join(body))
    return message


def claim_event(path: Path, token: str, now: int) -> sqlite3.Row | None:
    with connect(path) as db:
        event = db.execute(EVENT_DETAILS + """
            WHERE q.delivery_channel IS NULL AND q.deliver_after <= ?
              AND a.active = 1 AND a.role IN ('parent', 'doctor')
            ORDER BY q.deliver_after, q.notification_id LIMIT 1
        """, (now,)).fetchone()
        if event is None:
            return None
        # A second worker may have read the same row. Only the one that moves
        # its deadline can send it, with a lease so a crashed worker can be retried.
        changed = db.execute("""
            UPDATE note_notifications
            SET deliver_after = ?, claim_token = ?, attempts = attempts + 1
            WHERE notification_id = ? AND delivery_channel IS NULL AND deliver_after <= ?
        """, (now + CLAIM_SECONDS, token, event["notification_id"], now)).rowcount
        return event if changed else None


def deliver_next(path: Path, smtp: SmtpSettings | None = None) -> bool:
    token = uuid.uuid4().hex
    event = claim_event(path, token, int(time.time()))
    if event is None:
        return False
    event_id, recipient = event["notification_id"], event["email"]
    channel = "capture"
    if smtp is not None:
        try:
            smtp.send(build_message(event, smtp.sender, recipient))
            channel = "smtp"
        except (OSError, ValueError) as exc:
            retry_at = int(time.time()) + min(300, 2 ** min(event["attempts"] + 1, 9))
            with connect(path) as db:
                db.execute("""
                    UPDATE note_notifications SET deliver_after = ?, claim_token = NULL
                    WHERE notification_id = ? AND claim_token = ?
                """, (retry_at, event_id, token))
            LOGGER.warning("Notification %s will retry (%s).", event_id, type(exc).__name__)
            return True
    with connect(path) as db:
        db.execute("""
            UPDATE note_notifications
            SET delivery_channel = ?, delivered_to = ?, claim_token = NULL
            WHERE notification_id = ? AND claim_token = ?
        """, (channel, recipient, event_id, token))
    return True


def captured_messages(db: sqlite3.Connection, user_id: int) -> list[EmailMessage]:
    events = db.execute(EVENT_DETAILS + """
        WHERE n.user_id = ? AND q.delivery_channel = 'capture'
        ORDER BY q.notification_id DESC LIMIT 50
    """, (user_id,))
    return [build_message(event, DEMO_SENDER, event["delivered_to"]) for event in events]


@contextmanager
def delivery_worker(path: Path, smtp: SmtpSettings | None) -> Iterator[None]:
    stop = threading.Event()

    def run() -> None:
        while not stop.is_set():
            try:
                if deliver_next(path, smtp):
                    continue
            except sqlite3.Error:
                LOGGER.warning("The notification queue is unavailable. Delivery will retry.")
            stop.wait(0.5)

    thread = threading.Thread(target=run, name="schoolnote-notifications", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=6)
