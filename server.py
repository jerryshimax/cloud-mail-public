#!/usr/bin/env python3
"""
Cloud Gmail Assistant — MCP Server

Exposes Gmail tools to Claude Code for intelligent email management:
- Fetch, read, search emails
- Draft replies (visible in Superhuman)
- Send emails
- Archive, trash, mark as read
- Classify inbox
- Process forwarded commands

Runs as an MCP server registered in ~/.claude.json.
"""

import json
import logging
from pathlib import Path

import yaml
from mcp.server.fastmcp import FastMCP

import gmail_client

log = logging.getLogger("gmail-assistant")
logging.basicConfig(level=logging.INFO)

PROJECT_DIR = Path(__file__).parent
KB_DIR = PROJECT_DIR / "knowledge_base"
CONFIG_FILE = PROJECT_DIR / "config.yaml"

mcp = FastMCP("gmail-assistant")


def _load_config():
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE) as f:
            return yaml.safe_load(f) or {}
    return {}


def _load_kb(filename):
    """Load a knowledge base file."""
    path = KB_DIR / filename
    if path.exists():
        return path.read_text()
    return ""


# ── MCP Tools ────────────────────────────────────────────────────────────────


@mcp.tool()
def fetch_unread(max_results: int = 20, query: str = "") -> str:
    """Fetch unread inbox emails. Returns list of emails with id, threadId,
    from, to, subject, date, snippet, and body.

    Args:
        max_results: Maximum number of emails to fetch (default 20)
        query: Additional Gmail search query to append (e.g., 'from:someone@example.com')
    """
    q = "is:unread in:inbox"
    if query:
        q += f" {query}"
    emails = gmail_client.fetch_emails(query=q, max_results=max_results)
    return json.dumps(emails, indent=2, default=str)


@mcp.tool()
def read_email(message_id: str) -> str:
    """Read a single email by message ID with full body content.

    Args:
        message_id: The Gmail message ID
    """
    email = gmail_client.read_email(message_id)
    return json.dumps(email, indent=2, default=str)


@mcp.tool()
def read_thread(thread_id: str) -> str:
    """Read a full email thread in chronological order with all messages.

    Args:
        thread_id: The Gmail thread ID
    """
    messages = gmail_client.read_thread(thread_id)
    return json.dumps(messages, indent=2, default=str)


@mcp.tool()
def search_emails(query: str, max_results: int = 20) -> str:
    """Search emails using full Gmail search syntax.

    Args:
        query: Gmail search query (e.g., 'is:starred', 'from:someone subject:deal')
        max_results: Maximum results to return (default 20)
    """
    emails = gmail_client.search_emails(query=query, max_results=max_results)
    return json.dumps(emails, indent=2, default=str)


@mcp.tool()
def draft_reply(thread_id: str, body: str, to: str = "", cc: str = "") -> str:
    """Create a Gmail draft reply in an existing thread. The draft appears
    in Gmail (web and mobile) for Jerry to review and send.

    Args:
        thread_id: The Gmail thread ID to reply to
        body: The reply body text
        to: Override recipient (defaults to sender of last message in thread)
        cc: CC recipients (comma-separated)
    """
    result = gmail_client.draft_reply(
        thread_id=thread_id,
        body=body,
        to=to if to else None,
        cc=cc if cc else None,
    )
    return json.dumps(result, indent=2)


@mcp.tool()
def draft_batch_replies(query: str = "is:starred") -> str:
    """Find emails matching a query and return them for drafting replies.
    This fetches the emails with full thread context so Claude can compose
    intelligent replies for each.

    Args:
        query: Gmail search query for emails needing replies (default: 'is:starred')
    """
    emails = gmail_client.fetch_emails(query=query, max_results=50)

    # Enrich with full thread context
    enriched = []
    for email in emails:
        thread = gmail_client.read_thread(email["threadId"])
        enriched.append(
            {
                "email": email,
                "thread": thread,
                "thread_length": len(thread),
            }
        )

    # Include knowledge base for tone/style
    tone = _load_kb("tone.md")
    contacts = _load_kb("contacts.md")

    return json.dumps(
        {
            "emails": enriched,
            "knowledge_base": {
                "tone": tone,
                "contacts": contacts,
            },
        },
        indent=2,
        default=str,
    )


@mcp.tool()
def send_email(to: str, subject: str, body: str, cc: str = "", thread_id: str = "") -> str:
    """Send an email (new or reply in thread).

    Args:
        to: Recipient email address
        subject: Email subject line
        body: Email body text
        cc: CC recipients (comma-separated, optional)
        thread_id: Thread ID if replying to existing thread (optional)
    """
    result = gmail_client.send_email(
        to=to,
        subject=subject,
        body=body,
        cc=cc if cc else None,
        thread_id=thread_id if thread_id else None,
    )
    return json.dumps(result, indent=2)


@mcp.tool()
def archive_emails(message_ids: str) -> str:
    """Archive one or more emails by removing from inbox.

    Args:
        message_ids: JSON array of message IDs, or a single message ID string
    """
    ids = _parse_ids(message_ids)
    results = gmail_client.archive_emails(ids)
    return json.dumps(results, indent=2)


@mcp.tool()
def trash_emails(message_ids: str) -> str:
    """Move one or more emails to trash.

    Args:
        message_ids: JSON array of message IDs, or a single message ID string
    """
    ids = _parse_ids(message_ids)
    results = gmail_client.trash_emails(ids)
    return json.dumps(results, indent=2)


@mcp.tool()
def mark_read(message_ids: str) -> str:
    """Mark one or more emails as read.

    Args:
        message_ids: JSON array of message IDs, or a single message ID string
    """
    ids = _parse_ids(message_ids)
    results = gmail_client.mark_read(ids)
    return json.dumps(results, indent=2)


@mcp.tool()
def apply_label(message_id: str, label_name: str) -> str:
    """Apply a Gmail label to a message. Creates the label if it doesn't exist.

    Args:
        message_id: The Gmail message ID
        label_name: Label name (e.g., 'Cloud/Drafted', 'Cloud/Processed')
    """
    gmail_client.apply_label(message_id, label_name)
    return json.dumps({"status": "labeled", "id": message_id, "label": label_name})


@mcp.tool()
def classify_emails(max_results: int = 30) -> str:
    """Classify unread inbox emails into categories: action_needed, fyi,
    newsletters, and auto_archive. Uses configuration rules and email content analysis.

    Args:
        max_results: Maximum emails to classify (default 30)
    """
    config = _load_config()
    auto_archive = config.get("auto_archive_senders", [])
    escalation_kw = config.get("escalation_keywords", [])
    category_kw = config.get("category_keywords", {})

    emails = gmail_client.fetch_emails(query="is:unread in:inbox", max_results=max_results)

    classified = {
        "action_needed": [],
        "fyi": [],
        "newsletters": [],
        "auto_archive": [],
    }

    for email in emails:
        sender = email.get("from", "").lower()
        subject = email.get("subject", "").lower()
        body = email.get("body", "").lower()
        combined = f"{subject} {body}"

        # Auto-archive known senders
        if any(pattern.lower() in sender for pattern in auto_archive):
            classified["auto_archive"].append(email)
            continue

        # Newsletter detection
        if any(
            kw in sender
            for kw in ["newsletter", "noreply", "no-reply", "digest", "weekly"]
        ):
            classified["newsletters"].append(email)
            continue

        # Escalation / action needed
        if any(kw.lower() in combined for kw in escalation_kw):
            email["_escalation_match"] = [
                kw for kw in escalation_kw if kw.lower() in combined
            ]
            classified["action_needed"].append(email)
            continue

        # Category detection
        matched_category = "general"
        for cat, keywords in category_kw.items():
            if any(kw.lower() in combined for kw in keywords):
                matched_category = cat
                break
        email["_category"] = matched_category

        # Simple FYI detection
        body_len = len(email.get("body", ""))
        is_simple = body_len < 200 or any(
            phrase in combined
            for phrase in ["thank you", "thanks", "received", "noted", "confirmed"]
        )

        if is_simple:
            classified["fyi"].append(email)
        else:
            classified["action_needed"].append(email)

    summary = {k: len(v) for k, v in classified.items()}
    return json.dumps(
        {"summary": summary, "classified": classified}, indent=2, default=str
    )


@mcp.tool()
def get_knowledge_base() -> str:
    """Get the full knowledge base (tone, rules, contacts, templates)
    for composing emails in Jerry's voice."""
    return json.dumps(
        {
            "tone": _load_kb("tone.md"),
            "rules": _load_kb("rules.md"),
            "contacts": _load_kb("contacts.md"),
            "templates": _load_kb("templates.md"),
        },
        indent=2,
    )


# ── Helpers ──────────────────────────────────────────────────────────────────


def _parse_ids(ids_input):
    """Parse message IDs from JSON array string or single string."""
    if isinstance(ids_input, list):
        return ids_input
    try:
        parsed = json.loads(ids_input)
        if isinstance(parsed, list):
            return parsed
        return [str(parsed)]
    except (json.JSONDecodeError, TypeError):
        return [str(ids_input)]


# ── Entry Point ──────────────────────────────────────────────────────────────

if __name__ == "__main__":
    mcp.run()
