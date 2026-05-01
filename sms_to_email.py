#!/usr/bin/env python3
"""
SMStoEmailConvert - Forward unread iMessages/SMS to email via Mail.app

Searches your Contacts for a person, finds their unread Messages, and
opens a composed email draft in Mail.app addressed to them.

Requirements:
  - macOS (tested on Ventura/Sonoma/Sequoia)
  - Full Disk Access granted to Terminal (or whichever app runs this):
      System Settings > Privacy & Security > Full Disk Access
  - Contacts access (will prompt on first run)
  - Mail.app configured with at least one account
"""

import sqlite3
import subprocess
import os
import re
import sys
from datetime import datetime
from typing import Optional, Union

# ── Constants ────────────────────────────────────────────────────────────────

MESSAGES_DB = os.path.expanduser("~/Library/Messages/chat.db")

# Apple Core Data / Cocoa epoch: seconds between 2001-01-01 and 1970-01-01
APPLE_EPOCH_OFFSET = 978_307_200

# If timestamp > this, it's in nanoseconds (macOS Catalina and later)
NS_THRESHOLD = 1_000_000_000_000


# ── Helpers ──────────────────────────────────────────────────────────────────

def apple_ts_to_dt(ts: int) -> datetime:
    """Convert an Apple Core Data timestamp (seconds or nanoseconds) to datetime."""
    if ts > NS_THRESHOLD:
        ts = ts / 1_000_000_000
    return datetime.fromtimestamp(ts + APPLE_EPOCH_OFFSET)


def normalize_phone(phone: str) -> str:
    """Strip non-digits and return the last 10 digits for loose comparison."""
    digits = re.sub(r"\D", "", phone)
    return digits[-10:] if len(digits) >= 10 else digits


def run_applescript(script: str) -> tuple[str, str, int]:
    """Run an AppleScript string; return (stdout, stderr, returncode)."""
    result = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
    )
    return result.stdout.strip(), result.stderr.strip(), result.returncode


def print_separator(char: str = "─", width: int = 60) -> None:
    print(char * width)


# ── Contacts ─────────────────────────────────────────────────────────────────

def search_contacts(name: str) -> list[dict]:
    """
    Query Contacts.app via AppleScript for people whose name contains `name`.
    Returns a list of dicts: {name, phones:[{label,value}], emails:[{label,value}]}
    """
    # Escape any double-quotes in the name before embedding in the script
    safe_name = name.replace('"', '\\"')

    script = f'''
tell application "Contacts"
    set matchingPeople to (every person whose name contains "{safe_name}")
    set output to ""
    repeat with p in matchingPeople
        set output to output & "PERSON:" & (name of p) & linefeed
        repeat with ph in (phones of p)
            set output to output & "PHONE:" & (label of ph) & "|" & (value of ph) & linefeed
        end repeat
        repeat with em in (emails of p)
            set output to output & "EMAIL:" & (label of em) & "|" & (value of em) & linefeed
        end repeat
    end repeat
    return output
end tell
'''
    stdout, stderr, code = run_applescript(script)

    if code != 0:
        # Common case: user denied Contacts access
        print(f"\n  Error accessing Contacts: {stderr}")
        print("  Make sure you grant Contacts access when prompted.")
        return []

    contacts: list[dict] = []
    current: Optional[dict] = None

    for line in stdout.splitlines():
        if line.startswith("PERSON:"):
            if current:
                contacts.append(current)
            current = {"name": line[7:].strip(), "phones": [], "emails": []}
        elif line.startswith("PHONE:") and current:
            parts = line[6:].split("|", 1)
            label = parts[0].strip() if len(parts) == 2 else "other"
            value = parts[1].strip() if len(parts) == 2 else parts[0].strip()
            current["phones"].append({"label": label, "value": value})
        elif line.startswith("EMAIL:") and current:
            parts = line[6:].split("|", 1)
            label = parts[0].strip() if len(parts) == 2 else "other"
            value = parts[1].strip() if len(parts) == 2 else parts[0].strip()
            current["emails"].append({"label": label, "value": value})

    if current:
        contacts.append(current)

    return contacts


def choose_one(prompt: str, items: list, display_fn) -> Optional[int]:
    """
    Generic numbered menu; returns the 0-based index of the chosen item,
    or None if the user cancels.
    """
    for i, item in enumerate(items, 1):
        print(f"  {i}. {display_fn(item)}")
    while True:
        raw = input(f"\n{prompt} (1-{len(items)}, or q to quit): ").strip().lower()
        if raw in ("q", "quit", "exit"):
            return None
        try:
            idx = int(raw)
            if 1 <= idx <= len(items):
                return idx - 1
        except ValueError:
            pass
        print("  Invalid choice — please try again.")


def select_contact(contacts: list[dict]) -> Optional[dict]:
    """If multiple contacts match, let the user pick one."""
    if not contacts:
        return None
    if len(contacts) == 1:
        return contacts[0]

    print(f"\nFound {len(contacts)} matching contacts:\n")

    def display(c: dict) -> str:
        phones = ", ".join(p["value"] for p in c["phones"]) or "no phone"
        emails = ", ".join(e["value"] for e in c["emails"]) or "no email"
        return f"{c['name']}  |  {phones}  |  {emails}"

    idx = choose_one("Select contact", contacts, display)
    return contacts[idx] if idx is not None else None


def select_phones(contact: dict) -> list[str]:
    """
    Let the user choose which phone / iMessage address(es) to search for.
    Returns a list of address strings (may be empty if user cancels).
    """
    phones = contact["phones"]

    if not phones:
        print(f"  No phone numbers on record for {contact['name']}.")
        manual = input("  Enter a phone or iMessage address manually (or press Enter to skip): ").strip()
        return [manual] if manual else []

    if len(phones) == 1:
        addr = phones[0]["value"]
        print(f"  Using phone: {addr}")
        return [addr]

    print(f"\nPhone numbers for {contact['name']}:\n")
    for i, ph in enumerate(phones, 1):
        print(f"  {i}. [{ph['label']}] {ph['value']}")
    print(f"  A. All of the above")

    while True:
        raw = input(f"\nSelect number to search (1-{len(phones)}, A for all, q to quit): ").strip().lower()
        if raw in ("q", "quit"):
            return []
        if raw == "a":
            return [ph["value"] for ph in phones]
        try:
            idx = int(raw)
            if 1 <= idx <= len(phones):
                return [phones[idx - 1]["value"]]
        except ValueError:
            pass
        print("  Invalid choice — please try again.")


def select_email(contact: dict) -> Optional[str]:
    """Let the user choose which email address to send to."""
    emails = contact["emails"]

    if not emails:
        print(f"  No email addresses on record for {contact['name']}.")
        manual = input("  Enter an email address manually (or press Enter to cancel): ").strip()
        return manual if manual else None

    if len(emails) == 1:
        addr = emails[0]["value"]
        print(f"  Sending to: {addr}")
        return addr

    print(f"\nEmail addresses for {contact['name']}:\n")

    def display(e: dict) -> str:
        return f"[{e['label']}] {e['value']}"

    idx = choose_one("Select email address to send to", emails, display)
    return emails[idx]["value"] if idx is not None else None


# ── Messages DB ───────────────────────────────────────────────────────────────

def get_recent_messages(phone_numbers: list[str], count: int) -> list[dict]:
    """
    Query ~/Library/Messages/chat.db for the most recent `count` received
    messages from any of the given phone/iMessage addresses.

    Requires Full Disk Access granted to the calling process.
    """
    if not os.path.exists(MESSAGES_DB):
        print(f"\n  Messages database not found: {MESSAGES_DB}")
        return []

    try:
        conn = sqlite3.connect(f"file:{MESSAGES_DB}?mode=ro", uri=True)
    except sqlite3.OperationalError as exc:
        _report_db_error(exc)
        return []

    conn.row_factory = sqlite3.Row

    try:
        cur = conn.cursor()

        # ── Step 1: find matching handle rowids ─────────────────────────────
        cur.execute("SELECT rowid, id FROM handle")
        all_handles = cur.fetchall()

        normalized_targets = {normalize_phone(p) for p in phone_numbers}

        matching_ids: list[int] = []
        handle_map: dict[int, str] = {}

        for h in all_handles:
            h_addr: str = h["id"]
            h_norm = normalize_phone(h_addr)
            if h_norm in normalized_targets or h_addr in phone_numbers:
                matching_ids.append(h["rowid"])
                handle_map[h["rowid"]] = h_addr

        if not matching_ids:
            return []

        # ── Step 2: fetch the last `count` received messages ────────────────
        placeholders = ",".join("?" * len(matching_ids))
        cur.execute(
            f"""
            SELECT
                m.rowid,
                m.text,
                m.date,
                m.handle_id,
                COALESCE(a.filename, '') AS attachment
            FROM message m
            LEFT JOIN message_attachment_join maj ON m.rowid = maj.message_id
            LEFT JOIN attachment a ON maj.attachment_id = a.rowid
            WHERE m.handle_id IN ({placeholders})
              AND m.is_from_me = 0
              AND m.text IS NOT NULL
              AND m.text != ''
            ORDER BY m.date DESC
            LIMIT ?
            """,
            (*matching_ids, count),
        )

        messages: list[dict] = []
        seen: set[int] = set()

        for row in cur.fetchall():
            if row["rowid"] in seen:
                continue
            seen.add(row["rowid"])
            messages.append(
                {
                    "text": row["text"],
                    "date": apple_ts_to_dt(row["date"]),
                    "from": handle_map.get(row["handle_id"], "Unknown"),
                    "attachment": row["attachment"] or None,
                }
            )

        # Reverse so oldest is first in the email
        messages.reverse()
        return messages

    except sqlite3.OperationalError as exc:
        _report_db_error(exc)
        return []
    finally:
        conn.close()


def _report_db_error(exc: sqlite3.OperationalError) -> None:
    msg = str(exc).lower()
    if "unable to open" in msg or "disk i/o" in msg or "authorization" in msg:
        print("\n  Cannot open Messages database.")
        print("  Grant Full Disk Access to Terminal in:")
        print("  System Settings › Privacy & Security › Full Disk Access")
    else:
        print(f"\n  Messages database error: {exc}")


# ── Email composition ─────────────────────────────────────────────────────────

def generate_subject(messages: list[dict], contact_name: str) -> str:
    """Build a descriptive subject line."""
    count = len(messages)
    if not messages:
        return f"Messages from {contact_name}"

    latest = messages[-1]["date"]
    earliest = messages[0]["date"]

    if count == 1:
        return f"Message from {contact_name} ({latest.strftime('%b %-d')})"

    if earliest.date() == latest.date():
        return f"{count} messages from {contact_name} ({latest.strftime('%b %-d')})"

    return (
        f"{count} messages from {contact_name} "
        f"({earliest.strftime('%b %-d')} – {latest.strftime('%b %-d')})"
    )


def format_email_body(messages: list[dict], contact_name: str) -> str:
    """Build the plain-text email body."""
    lines = [
        f"Messages from {contact_name}",
        "=" * 50,
        "",
    ]

    for msg in messages:
        date_str = msg["date"].strftime("%A, %B %-d %Y at %-I:%M %p")
        lines.append(f"[{date_str}]")
        lines.append(msg["text"])
        if msg.get("attachment"):
            lines.append(f"  ⊕ Attachment: {os.path.basename(msg['attachment'])}")
        lines.append("")

    lines += [
        "─" * 50,
        f"Total: {len(messages)} message(s)",
        f"Forwarded by SMStoEmailConvert · {datetime.now().strftime('%B %-d, %Y at %-I:%M %p')}",
    ]

    return "\n".join(lines)


def open_mail_draft(to_address: str, contact_name: str, subject: str, body: str) -> bool:
    """
    Save a draft to Mail.app's Drafts folder and bring Mail to the front.
    The user opens the draft and sends manually.
    """
    def esc(s: str) -> str:
        s = s.replace("\\", "\\\\")
        s = s.replace('"', '\\"')
        s = s.replace("\r\n", "\n").replace("\r", "\n")
        s = s.replace("\n", '" & linefeed & "')
        return s

    script = f'''
tell application "Mail"
    set newMsg to make new outgoing message with properties {{subject:"{esc(subject)}", content:"{esc(body)}", visible:false}}
    tell newMsg
        make new to recipient with properties {{name:"{esc(contact_name)}", address:"{esc(to_address)}"}}
    end tell
    save newMsg
    activate
end tell
'''
    # DEBUG: snapshot drafts count before saving
    count_script = '''
tell application "Mail"
    set total to 0
    set output to ""
    repeat with acct in (every account)
        set acctName to name of acct
        set dboxes to (every mailbox of acct whose name is "Drafts")
        repeat with dbox in dboxes
            set n to count of (every message of dbox)
            set total to total + n
            set output to output & acctName & ": " & n & " draft(s)" & linefeed
        end repeat
    end repeat
    if output is "" then
        return "NO DRAFTS MAILBOXES FOUND"
    end if
    return output
end tell
'''
    before_out, before_err, before_code = run_applescript(count_script)
    print(f"  [DEBUG] Mail drafts BEFORE save:")
    if before_code != 0:
        print(f"    AppleScript error: {before_err}")
    else:
        for line in before_out.splitlines():
            print(f"    {line}")

    _, stderr, code = run_applescript(script)
    if code != 0:
        print(f"\n  Error saving draft in Mail.app: {stderr}")
        return False

    # DEBUG: snapshot drafts count after saving
    after_out, after_err, after_code = run_applescript(count_script)
    print(f"  [DEBUG] Mail drafts AFTER save:")
    if after_code != 0:
        print(f"    AppleScript error: {after_err}")
    else:
        for line in after_out.splitlines():
            print(f"    {line}")

    return True


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> None:
    print()
    print_separator("═")
    print("  SMStoEmailConvert — Forward Unread Messages to Email")
    print_separator("═")
    print()

    # ── 1. Get search name ────────────────────────────────────────────────────
    if len(sys.argv) > 1:
        name = " ".join(sys.argv[1:])
        print(f"Searching for: {name}")
    else:
        name = input("Enter contact name to search: ").strip()

    if not name:
        print("No name provided. Exiting.")
        sys.exit(1)

    # ── 2. Look up contacts ───────────────────────────────────────────────────
    print(f'\nSearching Contacts for \u201c{name}\u201d \u2026')
    contacts = search_contacts(name)

    if not contacts:
        print(f'  No contacts found matching \u201c{name}\u201d.')
        sys.exit(1)

    contact = select_contact(contacts)
    if not contact:
        print("  No contact selected. Exiting.")
        sys.exit(0)

    print(f"\nSelected contact: {contact['name']}")

    # ── 3. Select phone(s) to search ─────────────────────────────────────────
    phones = select_phones(contact)
    if not phones:
        print("  No phone address selected. Exiting.")
        sys.exit(0)

    # ── 4. Select destination email ───────────────────────────────────────────
    email = select_email(contact)
    if not email:
        print("  No email address selected. Exiting.")
        sys.exit(0)

    # ── 5. How many messages to include ──────────────────────────────────────
    raw_count = input("\nHow many recent messages to include? [default: 10]: ").strip()
    try:
        msg_count = int(raw_count) if raw_count else 10
        if msg_count < 1:
            raise ValueError
    except ValueError:
        print("  Invalid number — using 10.")
        msg_count = 10

    # ── 6. Fetch messages ─────────────────────────────────────────────────────
    print(f"\nQuerying Messages for the last {msg_count} from {', '.join(phones)} …")
    messages = get_recent_messages(phones, msg_count)

    if not messages:
        print(f"  No messages found from {contact['name']}.")
        print("  (If you expected messages, check Full Disk Access — see README.md)")
        sys.exit(0)

    # ── 7. Preview ────────────────────────────────────────────────────────────
    print(f"\nFound {len(messages)} message(s):\n")
    print_separator()
    for msg in messages:
        ts = msg["date"].strftime("%m/%d  %I:%M %p")
        preview = msg["text"]
        if len(preview) > 70:
            preview = preview[:67] + "…"
        print(f"  {ts}  {preview}")
    print_separator()

    # ── 8. Confirm ────────────────────────────────────────────────────────────
    print(f"\n  To:      {contact['name']} <{email}>")
    subject = generate_subject(messages, contact["name"])
    print(f"  Subject: {subject}")
    print()

    confirm = input(f"Open this draft in Mail.app? [y/N]: ").strip().lower()
    if confirm not in ("y", "yes"):
        print("Cancelled.")
        sys.exit(0)

    # ── 9. Compose & open draft ───────────────────────────────────────────────
    body = format_email_body(messages, contact["name"])

    if open_mail_draft(email, contact["name"], subject, body):
        print("\n  Draft saved to Mail.app — check your Drafts folder, then review and send.")
    else:
        # Fallback: dump to stdout so nothing is lost
        print("\n  Could not open Mail.app. Here is the email content:\n")
        print_separator()
        print(f"To: {contact['name']} <{email}>")
        print(f"Subject: {subject}")
        print()
        print(body)
        print_separator()


if __name__ == "__main__":
    main()
