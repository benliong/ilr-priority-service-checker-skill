#!/usr/bin/env python3
"""Local-only notifications for monitor events."""

from __future__ import annotations

import json
import os
import smtplib
import subprocess
import urllib.request
from email.message import EmailMessage


def terminal_bell() -> None:
    print("\a", end="", flush=True)


def macos_notification(title: str, message: str) -> None:
    esc_title = title.replace('"', '\\"')
    esc_message = message.replace('"', '\\"')
    script = (
        "display notification "
        f"\"{esc_message}\" "
        f"with title \"{esc_title}\""
    )
    try:
        subprocess.run(["osascript", "-e", script], check=False, capture_output=True)
    except FileNotFoundError:
        # Non-macOS host; ignore silently because other channels still notify.
        pass


def webhook_notification(url: str, payload: dict[str, str]) -> None:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=10) as _:
        return


def email_notification(subject: str, body: str) -> None:
    to_addr = os.getenv("ALERT_EMAIL_TO", "").strip()
    from_addr = os.getenv("ALERT_EMAIL_FROM", "").strip()
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "587"))
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "")
    use_tls = os.getenv("SMTP_TLS", "true").lower() == "true"

    if not (to_addr and from_addr and host):
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg.set_content(body)

    with smtplib.SMTP(host, port, timeout=15) as server:
        if use_tls:
            server.starttls()
        if user:
            server.login(user, password)
        server.send_message(msg)


def send_alert(event: str, message: str) -> None:
    title = f"ILR Monitor: {event}"
    terminal_bell()
    print(f"[ALERT] {title} - {message}")

    macos_notification(title, message)

    webhook = os.getenv("WEBHOOK_URL", "").strip()
    if webhook:
        try:
            webhook_notification(webhook, {"event": event, "message": message})
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] Webhook notification failed: {exc}")

    try:
        email_notification(title, message)
    except Exception as exc:  # noqa: BLE001
        print(f"[WARN] Email notification failed: {exc}")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Send alert notification")
    parser.add_argument("--event", required=True)
    parser.add_argument("--message", required=True)
    args = parser.parse_args()

    send_alert(args.event, args.message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
