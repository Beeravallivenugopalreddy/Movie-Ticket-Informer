#!/usr/bin/env python3
"""
Avengers: Doomsday show watcher (Hyderabad).

Runs once per invocation (GitHub Actions calls it every hour):
  1. Downloads the showtimes page.
  2. Extracts showtimes and compares with the last run (state.json).
  3. Emails you if new shows appeared.

Standard library only. Config comes from environment variables
(set as GitHub "Secrets" / "Variables", see README.md).
"""

import html
import json
import os
import re
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage

URL = os.getenv("WATCH_URL",
                "https://www.district.in/movies/avengers-doomsday-movie-tickets-in-hyderabad-MV176735")
LABEL = os.getenv("WATCH_LABEL", "Avengers: Doomsday (Hyderabad)")
STATE_FILE = os.getenv("STATE_FILE", "state.json")

SMTP_USER = os.getenv("SMTP_USER", "")          # your Gmail address
SMTP_PASS = os.getenv("SMTP_PASS", "")          # Gmail App Password
MAIL_TO = os.getenv("MAIL_TO", "") or SMTP_USER
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))

SEND_TEST = os.getenv("SEND_TEST", "").lower() in ("1", "true", "yes")
FAIL_ALERT_AFTER = 3   # email once after this many consecutive failed checks

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
SHOW_RE = re.compile(r"(?<!\d)(\d{1,2}:\d{2}\s?(?:AM|PM))", re.I)


def log(msg):
    print(f"[{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%S}Z] {msg}", flush=True)


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-IN,en;q=0.9",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode(r.headers.get_content_charset() or "utf-8", errors="replace")


def page_text(page):
    page = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", page)
    page = re.sub(r"(?s)<[^>]+>", " ", page)
    return re.sub(r"\s+", " ", html.unescape(page))


def show_counts(text):
    """How many times each showtime (e.g. '07:05 PM') appears on the page."""
    counts = {}
    for m in SHOW_RE.finditer(text):
        t = re.sub(r"\s+", " ", m.group(1).upper())
        counts[t] = counts.get(t, 0) + 1
    return counts


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)


def send_mail(subject, body):
    if not (SMTP_USER and SMTP_PASS):
        log("Email NOT sent: SMTP_USER / SMTP_PASS secrets are not set.")
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = SMTP_USER
    msg["To"] = MAIL_TO
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(),
                              timeout=30) as s:
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
        log(f"Email sent to {MAIL_TO}: {subject}")
        return True
    except Exception as e:
        log(f"Email FAILED: {e}")
        return False


def main():
    state = load_state()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    if SEND_TEST:
        ok = send_mail(f"[Test] {LABEL} watcher is working",
                       f"This is a test email from your ticket watcher.\nWatching: {URL}")
        sys.exit(0 if ok else 1)

    try:
        text = page_text(fetch(URL))
    except Exception as e:
        fails = state.get("fails", 0) + 1
        state["fails"] = fails
        log(f"Fetch failed ({fails} in a row): {e}")
        if fails == FAIL_ALERT_AFTER:
            send_mail(f"⚠️ {LABEL} watcher can't read the page",
                      f"{fails} checks in a row failed ({e}).\nThe site may be blocking GitHub's "
                      f"servers. Page: {URL}")
        save_state(state)
        return

    counts = show_counts(text)
    total = sum(counts.values())
    log(f"Found {total} showtimes ({len(counts)} distinct).")

    prev = state.get("counts")
    state["fails"] = 0
    state["last_checked"] = now

    if prev is None:
        # First successful run: save baseline and confirm by email.
        state["counts"] = counts
        save_state(state)
        send_mail(f"✅ {LABEL} watcher started",
                  f"Baseline saved: {total} showtimes on the page right now.\n"
                  f"You'll get an email when more are added.\n\n{URL}")
        return

    added = {t: c - prev.get(t, 0) for t, c in counts.items() if c > prev.get(t, 0)}
    if added:
        n = sum(added.values())
        detail = "\n".join(f"  {t}  (+{c})" for t, c in sorted(added.items()))
        send_mail(f"🎬 {LABEL}: {n} new show(s) added",
                  f"New showtimes detected as of {now}:\n\n{detail}\n\n"
                  f"Total on page now: {total} (was {sum(prev.values())}).\nBook here: {URL}")
        state["counts"] = counts
    else:
        log("No new shows.")
        # Keep the higher count per time, so a temporary dip (sold-out / hidden show)
        # doesn't cause a false alert when it comes back.
        state["counts"] = {t: max(counts.get(t, 0), prev.get(t, 0))
                           for t in set(counts) | set(prev)}
    save_state(state)


if __name__ == "__main__":
    main()
