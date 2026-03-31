"""
Gmail API client for Cloud Gmail Assistant.

Wraps the Gmail API with high-level methods for reading, drafting,
sending, archiving, and labeling emails. Reuses OAuth credentials
from the existing transcript_filer setup.
"""

import base64
import json
import logging
import re
from email.mime.text import MIMEText
from pathlib import Path

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

log = logging.getLogger("gmail-assistant")

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
CREDENTIALS_FILE = Path.home() / "scripts" / "transcript_filer" / "credentials.json"
TOKEN_FILE = Path(__file__).parent / "token.json"

# Jerry's known email addresses — used to avoid replying to self
OWN_ADDRESSES = {
    "jerryshi@synergiscap.com",
    "jerry@synergiscap.com",
    "jerryshi@gmail.com",
    "cloud@synergiscap.com",
    "cloud@currentequities.com",
}

_service = None


def get_service():
    """Get or create a cached Gmail API service."""
    global _service
    if _service:
        return _service

    creds = None
    if TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            log.info("Refreshing expired token...")
            creds.refresh(Request())
        else:
            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(f"No credentials.json at {CREDENTIALS_FILE}")
            log.info("Launching OAuth flow...")
            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "w") as f:
            f.write(creds.to_json())
        log.info(f"Token saved to {TOKEN_FILE}")

    _service = build("gmail", "v1", credentials=creds)
    return _service


def _get_header(msg, name):
    """Extract a header value from a Gmail message."""
    headers = msg.get("payload", {}).get("headers", [])
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _safe_b64decode(data):
    """Decode base64url data, adding padding if needed (Gmail often omits it)."""
    padding = 4 - len(data) % 4
    if padding != 4:
        data += "=" * padding
    return base64.urlsafe_b64decode(data).decode("utf-8", errors="replace")


def _extract_body(payload):
    """Recursively extract text body from MIME parts."""
    if payload.get("mimeType", "").startswith("text/plain"):
        data = payload.get("body", {}).get("data", "")
        if data:
            return _safe_b64decode(data)

    for part in payload.get("parts", []):
        text = _extract_body(part)
        if text:
            return text

    # Fallback to HTML if no plain text
    if payload.get("mimeType", "").startswith("text/html"):
        data = payload.get("body", {}).get("data", "")
        if data:
            html = _safe_b64decode(data)
            # Strip HTML tags for a rough plain text version
            return re.sub(r"<[^>]+>", "", html)

    return ""


def _parse_message(msg):
    """Parse a Gmail message into a clean dict."""
    payload = msg.get("payload", {})
    return {
        "id": msg["id"],
        "threadId": msg["threadId"],
        "labelIds": msg.get("labelIds", []),
        "date": _get_header(msg, "Date"),
        "from": _get_header(msg, "From"),
        "to": _get_header(msg, "To"),
        "cc": _get_header(msg, "Cc"),
        "subject": _get_header(msg, "Subject"),
        "body": _extract_body(payload),
        "snippet": msg.get("snippet", ""),
    }


def fetch_emails(query="is:unread", max_results=20):
    """Fetch emails matching a Gmail search query."""
    service = get_service()
    results = (
        service.users()
        .messages()
        .list(userId="me", q=query, maxResults=max_results)
        .execute()
    )

    messages = results.get("messages", [])
    if not messages:
        return []

    parsed = []
    for msg_ref in messages:
        msg = (
            service.users()
            .messages()
            .get(userId="me", id=msg_ref["id"], format="full")
            .execute()
        )
        parsed.append(_parse_message(msg))

    return parsed


def read_email(message_id):
    """Read a single email by ID with full content."""
    service = get_service()
    msg = (
        service.users()
        .messages()
        .get(userId="me", id=message_id, format="full")
        .execute()
    )
    return _parse_message(msg)


def read_thread(thread_id):
    """Read a full email thread in chronological order."""
    service = get_service()
    thread = (
        service.users()
        .threads()
        .get(userId="me", id=thread_id, format="full")
        .execute()
    )
    messages = thread.get("messages", [])
    return [_parse_message(m) for m in messages]


def _extract_email(addr):
    """Extract bare email address from 'Name <email>' format."""
    match = re.search(r'<([^>]+)>', addr)
    return match.group(1).strip().lower() if match else addr.strip().lower()


def _is_own_address(addr):
    """Check if an email address belongs to Jerry."""
    return _extract_email(addr) in OWN_ADDRESSES


def _parse_recipients(header_value):
    """Parse a comma-separated header into individual addresses."""
    if not header_value:
        return []
    return [a.strip() for a in header_value.split(",") if a.strip()]


def _build_reply_recipients(thread_messages):
    """Determine reply-to and CC from thread, handling:
    - Reply-To header takes priority
    - Skip Jerry's own addresses
    - If last message is from Jerry, reply to the previous external sender
    - Reconstruct reply-all (To + CC minus own addresses)
    """
    # Walk backwards to find the last message NOT from Jerry
    target_msg = None
    for msg in reversed(thread_messages):
        sender = _get_header(msg, "From")
        if not _is_own_address(sender):
            target_msg = msg
            break

    # Fallback to last message if all are from Jerry
    if target_msg is None:
        target_msg = thread_messages[-1]

    # Reply-To takes priority over From
    reply_to = _get_header(target_msg, "Reply-To")
    sender = reply_to if reply_to else _get_header(target_msg, "From")

    # Build CC: original To + CC minus our own addresses
    original_to = _parse_recipients(_get_header(target_msg, "To"))
    original_cc = _parse_recipients(_get_header(target_msg, "Cc"))
    all_recipients = original_to + original_cc

    cc_list = [
        addr for addr in all_recipients
        if not _is_own_address(addr) and _extract_email(addr) != _extract_email(sender)
    ]

    return sender, ", ".join(cc_list) if cc_list else None


def draft_reply(thread_id, body, to=None, cc=None, content_type="text/plain"):
    """Create a Gmail draft reply in an existing thread.

    Handles reply targeting correctly:
    - Honors Reply-To header when present
    - Skips Jerry's own addresses (won't reply to self)
    - Reconstructs reply-all recipients
    """
    service = get_service()

    # Get the thread to extract reply context
    thread = (
        service.users()
        .threads()
        .get(userId="me", id=thread_id, format="metadata")
        .execute()
    )
    messages = thread["messages"]
    last_msg = messages[-1]

    subject = _get_header(last_msg, "Subject")
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"

    if to is None:
        # Smart reply targeting
        to, auto_cc = _build_reply_recipients(messages)
        if cc is None:
            cc = auto_cc

    # Get Message-ID for threading (from the actual last message)
    message_id_header = _get_header(last_msg, "Message-ID") or _get_header(
        last_msg, "Message-Id"
    )

    msg = MIMEText(body, "plain" if content_type == "text/plain" else "html")
    msg["to"] = to
    msg["subject"] = subject
    if cc:
        msg["cc"] = cc
    if message_id_header:
        msg["In-Reply-To"] = message_id_header
        msg["References"] = message_id_header

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")

    draft = (
        service.users()
        .drafts()
        .create(
            userId="me",
            body={
                "message": {
                    "raw": raw,
                    "threadId": thread_id,
                }
            },
        )
        .execute()
    )

    return {
        "draft_id": draft["id"],
        "thread_id": thread_id,
        "to": to,
        "cc": cc,
        "subject": subject,
    }


def send_email(to, subject, body, cc=None, thread_id=None):
    """Send an email (new or reply)."""
    service = get_service()

    msg = MIMEText(body)
    msg["to"] = to
    msg["subject"] = subject
    if cc:
        msg["cc"] = cc

    if thread_id:
        # Get Message-ID for threading
        thread = (
            service.users()
            .threads()
            .get(userId="me", id=thread_id, format="metadata")
            .execute()
        )
        last_msg = thread["messages"][-1]
        message_id_header = _get_header(last_msg, "Message-ID") or _get_header(
            last_msg, "Message-Id"
        )
        if message_id_header:
            msg["In-Reply-To"] = message_id_header
            msg["References"] = message_id_header

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("ascii")
    body_dict = {"raw": raw}
    if thread_id:
        body_dict["threadId"] = thread_id

    sent = (
        service.users()
        .messages()
        .send(userId="me", body=body_dict)
        .execute()
    )
    return {"message_id": sent["id"], "thread_id": sent.get("threadId")}


def archive_emails(message_ids):
    """Archive emails by removing INBOX label."""
    service = get_service()
    results = []
    for mid in message_ids:
        try:
            service.users().messages().modify(
                userId="me",
                id=mid,
                body={"removeLabelIds": ["INBOX"]},
            ).execute()
            results.append({"id": mid, "status": "archived"})
        except Exception as e:
            results.append({"id": mid, "status": "error", "error": str(e)})
    return results


def trash_emails(message_ids):
    """Move emails to trash."""
    service = get_service()
    results = []
    for mid in message_ids:
        try:
            service.users().messages().trash(userId="me", id=mid).execute()
            results.append({"id": mid, "status": "trashed"})
        except Exception as e:
            results.append({"id": mid, "status": "error", "error": str(e)})
    return results


def mark_read(message_ids):
    """Mark emails as read."""
    service = get_service()
    results = []
    for mid in message_ids:
        try:
            service.users().messages().modify(
                userId="me",
                id=mid,
                body={"removeLabelIds": ["UNREAD"]},
            ).execute()
            results.append({"id": mid, "status": "read"})
        except Exception as e:
            results.append({"id": mid, "status": "error", "error": str(e)})
    return results


def search_emails(query, max_results=20):
    """Search emails with full Gmail search syntax."""
    return fetch_emails(query=query, max_results=max_results)


def get_or_create_label(label_name):
    """Get a label ID by name, creating it if it doesn't exist."""
    service = get_service()
    results = service.users().labels().list(userId="me").execute()
    labels = results.get("labels", [])

    for label in labels:
        if label["name"] == label_name:
            return label["id"]

    # Create the label
    label = (
        service.users()
        .labels()
        .create(
            userId="me",
            body={
                "name": label_name,
                "labelListVisibility": "labelHide",
                "messageListVisibility": "hide",
            },
        )
        .execute()
    )
    return label["id"]


def apply_label(message_id, label_name):
    """Apply a label to a message."""
    service = get_service()
    label_id = get_or_create_label(label_name)
    service.users().messages().modify(
        userId="me",
        id=message_id,
        body={"addLabelIds": [label_id]},
    ).execute()


def has_label(message, label_name):
    """Check if a message has a specific label (by name lookup)."""
    service = get_service()
    label_id = get_or_create_label(label_name)
    return label_id in message.get("labelIds", [])
