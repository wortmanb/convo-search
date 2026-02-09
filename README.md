# convo-search

A CLI tool to search through OpenClaw/Clawdbot session logs. Find past conversations by keyword, date, or role with highlighted matches and context.

## Features

- **Keyword search** — Regex-powered search across all session logs
- **Date filtering** — `today`, `yesterday`, `week`, `month`, or specific dates
- **Role filtering** — Search only user or assistant messages
- **Context lines** — Show surrounding lines for each match
- **Session stats** — View message counts, costs, and activity by date
- **Multiple outputs** — Terminal (colorful), JSON (pipeable)
- **Zero dependencies** — Python stdlib only

## Installation

```bash
# Clone and symlink
cd ~/git
git clone https://github.com/wortmanb/convo-search.git
ln -sf ~/git/convo-search/convo-search.py ~/bin/convo-search

# Or just run directly
~/git/convo-search/convo-search.py "query"
```

## Usage

```bash
# Basic search
convo-search "kubernetes"

# Case-insensitive search
convo-search "Error" -i

# Search only user messages
convo-search "please" --role user

# Search only assistant responses
convo-search "I recommend" --role assistant

# Today's sessions only
convo-search "fix" --date today

# This week's sessions
convo-search "deploy" --date week

# Specific date
convo-search "bug" --date 2026-02-07

# Date range
convo-search "friday" --date 2026-02-01:2026-02-09

# Show context around matches
convo-search "error" -C 3

# More results (default: 50)
convo-search "the" -n 100

# JSON output for scripting
convo-search "kubernetes" --json | jq '.[].text'

# List sessions
convo-search --list

# Session statistics
convo-search --stats

# Stats for a specific date range
convo-search --stats --date week
```

## Output Examples

### Search Results

```
Found 3 matches

[2026-02-07 14:23:45] [user]
  How do I deploy this to kubernetes?

[2026-02-07 14:24:12] [assistant]
  You can deploy to kubernetes using kubectl apply or through ArgoCD.
  Here's the recommended approach...

[2026-02-06 09:15:30] [user]
  kubernetes cluster is showing unhealthy nodes
```

### Statistics

```
Session Statistics
────────────────────────────────────────
Sessions:  42
Messages:  1248
  User:      110
  Assistant: 621
  Tools:     517
Total Cost: $49.84

Sessions by Date
────────────────────────────────────────
2026-02-07  ████ 4
2026-02-06  ██████ 6
2026-02-05  ██ 2
```

## Session Location

The tool automatically finds OpenClaw session logs at:
- `~/.openclaw/agents/<agentId>/sessions/`

Override with `--sessions-dir /path/to/sessions` if needed.

## Session Format

Sessions are stored as JSONL files (one JSON object per line). Each message contains:
- `timestamp` — ISO timestamp
- `message.role` — `user`, `assistant`, or `toolResult`
- `message.content` — Array of content blocks (text, tool calls, etc.)
- `message.usage.cost.total` — API cost for the response

## Tech

- Python 3.8+
- Zero external dependencies (stdlib only)
- ~450 lines

## License

MIT
