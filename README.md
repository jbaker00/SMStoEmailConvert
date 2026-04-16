# SMStoEmailConvert

Forward unread iMessages / SMS texts to email — automatically addressed to the same contact, composed and opened as a draft in Mail.app.

## What it does

1. You provide a person's name.
2. The script looks them up in **Contacts.app** and shows their phone numbers and email addresses.
3. You choose which phone/iMessage address to search and which email to send to (with guided prompts when there are multiple choices).
4. The script reads **Messages.app**'s local database and collects every unread, received message from that person.
5. It opens a pre-filled draft in **Mail.app** — with a smart subject line — ready for you to review and send.

## Requirements

| Requirement | Notes |
|---|---|
| macOS Ventura 13+ | May work on Monterey/Catalina too |
| Python 3.9+ | Ships with macOS; check with `python3 --version` |
| Mail.app configured | At least one outgoing account set up |
| **Full Disk Access** for Terminal | See setup below — one-time step |
| Contacts access | macOS will prompt automatically on first run |

## One-time setup: Full Disk Access

The Messages database lives at `~/Library/Messages/chat.db` and is protected by macOS's privacy controls. You must grant **Full Disk Access** to Terminal (or whichever app you use to run the script):

1. Open **System Settings → Privacy & Security → Full Disk Access**
2. Click **+** and add **Terminal** (or iTerm2, VS Code, etc.)
3. You may need to restart Terminal after granting access.

> If you run the script from a different launcher (e.g. a compiled app or another shell), grant Full Disk Access to that app instead.

## Usage

```bash
# Interactive mode (recommended)
python3 sms_to_email.py

# Pass a name directly
python3 sms_to_email.py John Smith
```

### Example session

```
══════════════════════════════════════════════════════════
  SMStoEmailConvert — Forward Unread Messages to Email
══════════════════════════════════════════════════════════

Enter contact name to search: John

Searching Contacts for "John" …

Found 2 matching contacts:

  1. John Smith  |  +1 (555) 123-4567  |  john@example.com
  2. Johnny Appleseed  |  +1 (555) 987-6543  |  johnny@icloud.com

Select contact (1-2, or q to quit): 1

Selected contact: John Smith
  Using phone: +1 (555) 123-4567
  Sending to: john@example.com

Querying Messages for unread texts from +1 (555) 123-4567 …

Found 3 unread message(s):

────────────────────────────────────────────────────────────
  04/15  09:12 AM  Hey, are we still on for lunch tomorrow?
  04/15  02:34 PM  Just checking in — let me know!
  04/16  08:01 AM  Good morning, any update?
────────────────────────────────────────────────────────────

  To:      John Smith <john@example.com>
  Subject: 3 unread messages from John Smith (Apr 15 – Apr 16)

Open this draft in Mail.app? [y/N]: y

  Draft opened in Mail.app — review and send when ready.
```

## How it works

### Messages database
Messages.app stores all messages in a SQLite database at `~/Library/Messages/chat.db`. The script queries this file in **read-only mode** — it never modifies anything. It filters for:
- `is_read = 0` (unread)
- `is_from_me = 0` (received, not sent)
- messages matching the contact's phone number(s)

Phone numbers are **normalized** (digits only, last 10) to handle format differences between Contacts and Messages (e.g. `(555) 123-4567` vs `+15551234567`).

### Contacts lookup
The script queries Contacts.app via AppleScript, which triggers macOS's standard privacy permission prompt if needed. No third-party library required.

### Email draft
The draft is created in Mail.app via AppleScript — no SMTP credentials needed. You review the message before sending.

## Troubleshooting

**"No unread messages found" when you expect some**
- Ensure Full Disk Access is granted (see setup above).
- Open Messages.app and check — the badge count and `is_read` flag in the DB should agree after Messages.app syncs.
- If the contact uses both iMessage and SMS, try selecting "All of the above" at the phone-selection prompt.

**"Error accessing Contacts"**
- Go to System Settings → Privacy & Security → Contacts and make sure Terminal (or your runner) is allowed.

**Mail.app draft shows garbled text**
- This can happen if the messages contain unusual Unicode. Open an issue with a sample (with personal info removed).

## Project structure

```
SMStoEmailConvert/
├── sms_to_email.py   # Main script — all logic lives here
└── README.md         # This file
```

## Roadmap / future ideas

- [ ] iOS companion app / Shortcuts integration
- [ ] Remote trigger: run on Mac from iPhone via SSH or a small local server
- [ ] Mark messages as read after forwarding (optional flag)
- [ ] HTML email formatting
- [ ] Support for group chats
- [ ] Attachment handling (inline images)
- [ ] Configurable "since date" instead of just unread

## License

MIT
