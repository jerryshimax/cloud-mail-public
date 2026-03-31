# Cloud Mail

AI email assistant powered by [Superhuman MCP](https://www.npmjs.com/package/@superhuman/mcp-mail) + [Claude Code](https://claude.ai/code). Star an email, get an auto-drafted reply in your voice.

## How It Works

```
Star email in Superhuman
    → Daemon detects star (30s polling via Gmail API)
    → Claude Code drafts reply via Superhuman MCP
    → Draft appears in Superhuman for review & send
```

Superhuman's AI uses your **Personalization** settings and **Knowledge Base** files to match your writing style, know your team, and understand your business context.

## Quick Start

### 1. Add Superhuman MCP to Claude Code

Add to `~/.claude.json`:

```json
{
  "mcpServers": {
    "superhuman": {
      "command": "npx",
      "args": ["-y", "@superhuman/mcp-mail"]
    }
  }
}
```

Restart Claude Code. Complete the OAuth flow in your browser.

### 2. Load Your Personalization

In Superhuman → Settings → Personalization, fill in all 6 tabs:

| Tab | What to set |
|-----|------------|
| **Greeting & Signoff** | Your preferred greeting and signoff |
| **Job Title & Company** | Title, company, company description |
| **Writing** | Your writing style rules (see examples below) |
| **Scheduling** | Default meeting length, preferred times, timezone |
| **Events** | Meeting title format |
| **About Me** | Key facts about you, your team, CC conventions |

You can also push these programmatically via Claude Code:

```
Use the Superhuman MCP update_preferences_email_and_calendar tool with:
"My name is [Name]. I am [Title] at [Company]. Always open with 'Hi [Name],'..."
```

### 3. Upload Knowledge Base Files

Create MD files with your business context and upload them in Superhuman → Settings → Knowledge Base.

We recommend 5 files:

| File | Purpose |
|------|---------|
| `tone-and-style.md` | Writing style with real examples from your sent emails |
| `reply-templates.md` | 15-25+ reply templates organized by scenario |
| `team-and-contacts.md` | Team members, emails, CC conventions, key contacts |
| `entities-and-deals.md` | Business context, active projects, terminology |
| `email-scenarios.md` | Routing rules, escalation triggers, decision logic |

See `templates/` for starter templates you can customize.

### 4. Star-to-Draft Daemon (Optional)

Automatically draft replies to starred emails. The daemon polls Gmail for stars and dispatches Claude Code to draft via Superhuman MCP.

```bash
# Install Python dependencies
pip install google-auth google-auth-oauthlib google-api-python-client pyyaml

# Get Gmail API credentials from Google Cloud Console
# Save as credentials.json

# Initial OAuth setup
python processor.py --setup

# Install as macOS LaunchAgent for auto-start
cp com.cloud.gmail-commands.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.cloud.gmail-commands.plist
```

The daemon runs two loops:
- **Loop A:** Watches for emails forwarded to your Cloud alias with commands ("Log this", "Draft a response")
- **Loop B:** Auto-drafts replies to newly starred emails via Superhuman MCP

### 5. Test It

In Claude Code:
```
# Draft a reply to a specific thread
Use superhuman draft_email with thread_id "..." and instructions "Reply confirming the meeting for next week"

# Search your email
Use superhuman list_email to find recent emails from [sender]

# Check if someone read your email
Use superhuman get_read_statuses for message_id "..."
```

In Superhuman:
- **Cmd+J** — Write with AI (uses your KB + personalization)
- **Instant Reply** — 3 pre-generated replies at the bottom of each email

## Writing Your Knowledge Base

The KB files are the highest-leverage part. Tips:

1. **Scan your sent emails first.** Run `list_email` in Claude Code filtered to your address over the past 2-3 months. Study your actual patterns — greetings, signoffs, sentence length, common phrases.

2. **Use real examples, not rules.** "Got it, thanks." and "Sure that works!" teach the AI more than "be concise."

3. **Cover your common scenarios.** If you send 50+ emails/week, you probably have 15-20 recurring patterns. Write a template for each.

4. **Include CC conventions.** "CC Sarah on anything involving contracts" saves you from manually adding CCs.

5. **Add business context.** Deal names, project codenames, client names — so the AI knows what "the Acme deal" refers to.

## Superhuman MCP Tools

| Tool | What it does |
|------|-------------|
| `draft_email` | Compose in your voice, replies or new. Returns draft_id. |
| `send_email` | Send with optional smart_send timing |
| `list_email` | Structured search (from, to, subject, date range) |
| `get_email_thread` | Full thread as markdown |
| `query_email_and_calendar` | Natural language search across email + calendar + KB |
| `update_email` | Label, star, trash, mark done/read |
| `get_read_statuses` | Who opened your email, when, what device |
| `create_or_update_event` | Calendar CRUD |
| `get_availability_calendar` | Find free slots |
| `update_preferences_email_and_calendar` | Push personalization via natural language |

## Requirements

- [Superhuman](https://superhuman.com) Business plan ($30/mo)
- [Claude Code](https://claude.ai/code)
- macOS (for LaunchAgent daemon — optional)
- Python 3.10+ (for daemon — optional)
- Gmail API credentials (for daemon — optional)

## License

MIT
