#!/usr/bin/env python3
"""Email a short status report after the daily run. Needs secrets MAIL_USERNAME, MAIL_PASSWORD (Gmail app password),
MAIL_TO. Silent no-op when they are missing."""
import json, os, smtplib, ssl, sys
from email.message import EmailMessage
from pathlib import Path

OUT = Path(__file__).parent / "output" / "latest"


def build():
    status = os.environ.get("RUN_STATUS", "unknown")
    skipped = os.environ.get("SKIPPED") == "true"
    meta = json.loads((OUT / "meta.json").read_text()) if (OUT / "meta.json").exists() else {}
    post = json.loads((OUT / "post.json").read_text()) if (OUT / "post.json").exists() else {}
    run_url = os.environ.get("RUN_URL", "")
    if (OUT / "blocked.txt").exists():
        return ("Reel NOT made: Instagram is blocking API access",
                (OUT / "blocked.txt").read_text() + "\n\nWhat to check: Meta Business Support Home, the app's alerts in "
                "developers.facebook.com, Instagram Settings > Account status. Then make a new token.\nRun: " + run_url)
    if skipped:
        return "Reel: already done today (no new reel made)", f"Today's reel was already posted.\nRun: {run_url}"
    if status == "success" and post.get("permalink"):
        subj = "Reel posted to Instagram"
    elif status == "success":
        subj = "Reel made (not posted: no Instagram link returned)"
    else:
        subj = "Reel FAILED today"
    lines = [f"Status: {status}", f"Story: {meta.get('topic', '(not created)')}",
             f"Source: {meta.get('source') or 'invented'}", f"Instagram: {post.get('permalink') or 'not posted'}",
             f"Caption:\n{meta.get('caption', '')[:600]}", "", f"Run details and video download: {run_url}"]
    st = json.loads((OUT / "stats.json").read_text()) if (OUT / "stats.json").exists() else {}
    if st.get("ok"):
        ch = st.get("follower_change")
        lines += ["", "CHANNEL GROWTH",
                  f"Followers: {st.get('followers')}" + (f" ({ch:+d} since last check)" if ch is not None else ""),
                  f"Reels on the account: {st.get('media_count')}  |  reels with insights: {st.get('posts', 0)}"]
        if st.get("days_since_post", 0) >= 2:
            lines.append(f"WARNING: no reel posted for {st['days_since_post']} days.")
    for n in st.get("notes", []):
        lines.append(f"NOTE: {n}")
    if status != "success":
        lines.insert(1, "Open the run link above and paste the red error lines to Claude to get it fixed.")
    return subj, "\n".join(lines)


def main():
    user, pwd, to = (os.environ.get(k, "").strip() for k in ("MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_TO"))
    if not (user and pwd and to):
        print("Email secrets not set: skipping status email.")
        return
    subj, body = build()
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subj, user, to
    msg.set_content(body)
    host = os.environ.get("MAIL_SERVER", "").strip() or "smtp.gmail.com"
    with smtplib.SMTP(host, 587, timeout=60) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(user, pwd.replace(" ", ""))
        s.send_message(msg)
    print("Status email sent to", to)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Status email failed:", e)
        sys.exit(0)
