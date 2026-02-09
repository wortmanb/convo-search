#!/usr/bin/env python3
"""
convo-search — Search through OpenClaw/Clawdbot session logs.

A CLI tool to search past conversations by keyword, date, or role.
Finds matches across all session JSONL files with context and highlighting.

Usage:
    convo-search "keyword"              # Search all sessions
    convo-search "fix" --role user      # Only user messages
    convo-search "error" --date today   # Today's sessions only
    convo-search "friday" -C 2          # 2 lines of context
    convo-search --stats                # Session statistics
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Iterator, NamedTuple


# ANSI colors
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    WHITE = "\033[37m"
    BG_YELLOW = "\033[43m"
    BG_RED = "\033[41m"

    @classmethod
    def disable(cls):
        for attr in dir(cls):
            if not attr.startswith("_") and attr != "disable":
                setattr(cls, attr, "")


class Match(NamedTuple):
    session_id: str
    session_date: str
    timestamp: str
    role: str
    text: str
    line_num: int
    match_spans: list[tuple[int, int]]


def get_sessions_dir() -> Path:
    """Find the OpenClaw sessions directory."""
    # Check common locations
    home = Path.home()
    candidates = [
        home / ".openclaw" / "agents" / "main" / "sessions",
        home / ".openclaw" / "agents" / "default" / "sessions",
        home / ".clawd" / "sessions",
    ]
    
    # Also check for any agent directories
    openclaw_agents = home / ".openclaw" / "agents"
    if openclaw_agents.exists():
        for agent_dir in openclaw_agents.iterdir():
            if agent_dir.is_dir():
                sessions_dir = agent_dir / "sessions"
                if sessions_dir.exists() and any(sessions_dir.glob("*.jsonl")):
                    candidates.insert(0, sessions_dir)
    
    for path in candidates:
        if path.exists() and any(path.glob("*.jsonl")):
            return path
    
    # Fallback - return first candidate for error message
    return candidates[0]


def parse_date_filter(date_str: str) -> tuple[datetime, datetime]:
    """Parse date filter string into start/end datetime."""
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    
    if date_str == "today":
        return today, today + timedelta(days=1)
    elif date_str == "yesterday":
        return today - timedelta(days=1), today
    elif date_str == "week":
        return today - timedelta(days=7), today + timedelta(days=1)
    elif date_str == "month":
        return today - timedelta(days=30), today + timedelta(days=1)
    else:
        # Try parsing as YYYY-MM-DD
        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
            return dt, dt + timedelta(days=1)
        except ValueError:
            # Try parsing as date range YYYY-MM-DD:YYYY-MM-DD
            if ":" in date_str:
                start, end = date_str.split(":", 1)
                start_dt = datetime.strptime(start, "%Y-%m-%d")
                end_dt = datetime.strptime(end, "%Y-%m-%d") + timedelta(days=1)
                return start_dt, end_dt
            raise ValueError(f"Invalid date format: {date_str}")


def get_session_date(session_path: Path) -> Optional[datetime]:
    """Get the start date of a session from its first message."""
    try:
        with open(session_path, 'r', encoding='utf-8') as f:
            first_line = f.readline()
            if first_line:
                data = json.loads(first_line)
                ts = data.get("timestamp", "")
                if ts:
                    return datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
    except (json.JSONDecodeError, IOError, KeyError):
        pass
    return None


def iter_session_messages(session_path: Path) -> Iterator[tuple[int, dict]]:
    """Iterate over messages in a session file."""
    try:
        with open(session_path, 'r', encoding='utf-8') as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                    if data.get("type") == "message":
                        yield line_num, data
                except json.JSONDecodeError:
                    continue
    except IOError:
        pass


def extract_text_content(message: dict) -> list[str]:
    """Extract text content from a message."""
    texts = []
    content = message.get("message", {}).get("content", [])
    if isinstance(content, list):
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text", "")
                if text:
                    texts.append(text)
    elif isinstance(content, str):
        texts.append(content)
    return texts


def find_matches(pattern: re.Pattern, text: str) -> list[tuple[int, int]]:
    """Find all pattern matches in text, return spans."""
    return [(m.start(), m.end()) for m in pattern.finditer(text)]


def highlight_text(text: str, spans: list[tuple[int, int]], use_color: bool) -> str:
    """Highlight matched spans in text."""
    if not spans or not use_color:
        return text
    
    # Sort and merge overlapping spans
    spans = sorted(spans)
    merged = []
    for start, end in spans:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    
    # Build highlighted string
    result = []
    pos = 0
    for start, end in merged:
        result.append(text[pos:start])
        result.append(f"{Colors.BG_YELLOW}{Colors.BOLD}{text[start:end]}{Colors.RESET}")
        pos = end
    result.append(text[pos:])
    return "".join(result)


def format_role(role: str, use_color: bool) -> str:
    """Format role with color."""
    if not use_color:
        return f"[{role}]"
    
    colors = {
        "user": Colors.GREEN,
        "assistant": Colors.CYAN,
        "toolResult": Colors.YELLOW,
    }
    color = colors.get(role, Colors.WHITE)
    return f"{color}[{role}]{Colors.RESET}"


def search_sessions(
    sessions_dir: Path,
    pattern: re.Pattern,
    date_filter: Optional[tuple[datetime, datetime]] = None,
    role_filter: Optional[str] = None,
    max_results: int = 100,
) -> Iterator[Match]:
    """Search all sessions for pattern matches."""
    result_count = 0
    
    session_files = sorted(sessions_dir.glob("*.jsonl"), reverse=True)
    
    for session_path in session_files:
        # Skip deleted sessions
        if ".deleted." in session_path.name:
            continue
        
        # Check date filter
        session_date = get_session_date(session_path)
        if date_filter and session_date:
            start, end = date_filter
            if not (start <= session_date < end):
                continue
        
        session_id = session_path.stem
        date_str = session_date.strftime("%Y-%m-%d") if session_date else "unknown"
        
        for line_num, data in iter_session_messages(session_path):
            msg = data.get("message", {})
            role = msg.get("role", "")
            
            # Apply role filter
            if role_filter and role != role_filter:
                continue
            
            timestamp = data.get("timestamp", "")
            
            for text in extract_text_content(data):
                spans = find_matches(pattern, text)
                if spans:
                    yield Match(
                        session_id=session_id,
                        session_date=date_str,
                        timestamp=timestamp,
                        role=role,
                        text=text,
                        line_num=line_num,
                        match_spans=spans,
                    )
                    result_count += 1
                    if result_count >= max_results:
                        return


def print_match(match: Match, use_color: bool, context_lines: int = 0):
    """Print a single match with formatting."""
    # Header
    ts_short = match.timestamp[11:19] if len(match.timestamp) >= 19 else match.timestamp
    header = f"{Colors.DIM if use_color else ''}[{match.session_date} {ts_short}]{Colors.RESET if use_color else ''}"
    role = format_role(match.role, use_color)
    
    print(f"{header} {role}")
    
    # Text with highlighting
    lines = match.text.split("\n")
    
    # Find which lines have matches
    match_lines = set()
    pos = 0
    for i, line in enumerate(lines):
        line_end = pos + len(line)
        for start, end in match.match_spans:
            if start < line_end and end > pos:
                match_lines.add(i)
        pos = line_end + 1  # +1 for newline
    
    # Print lines with context
    printed = set()
    for i in match_lines:
        start = max(0, i - context_lines)
        end = min(len(lines), i + context_lines + 1)
        for j in range(start, end):
            if j not in printed:
                printed.add(j)
                line = lines[j]
                # Calculate spans for this line
                line_start = sum(len(lines[k]) + 1 for k in range(j))
                line_spans = []
                for s, e in match.match_spans:
                    if s < line_start + len(line) and e > line_start:
                        ls = max(0, s - line_start)
                        le = min(len(line), e - line_start)
                        line_spans.append((ls, le))
                
                highlighted = highlight_text(line, line_spans, use_color)
                prefix = "  " if j in match_lines else f"{Colors.DIM if use_color else ''}  {Colors.RESET if use_color else ''}"
                print(f"{prefix}{highlighted}")
    
    print()


def print_stats(sessions_dir: Path, date_filter: Optional[tuple[datetime, datetime]] = None):
    """Print session statistics."""
    session_files = sorted(sessions_dir.glob("*.jsonl"), reverse=True)
    
    total_sessions = 0
    total_messages = 0
    total_cost = 0.0
    role_counts = {"user": 0, "assistant": 0, "toolResult": 0}
    dates = {}
    
    for session_path in session_files:
        if ".deleted." in session_path.name:
            continue
        
        session_date = get_session_date(session_path)
        if date_filter and session_date:
            start, end = date_filter
            if not (start <= session_date < end):
                continue
        
        total_sessions += 1
        date_str = session_date.strftime("%Y-%m-%d") if session_date else "unknown"
        dates[date_str] = dates.get(date_str, 0) + 1
        
        for _, data in iter_session_messages(session_path):
            total_messages += 1
            msg = data.get("message", {})
            role = msg.get("role", "")
            if role in role_counts:
                role_counts[role] += 1
            
            cost = msg.get("usage", {}).get("cost", {}).get("total", 0)
            if cost:
                total_cost += cost
    
    print(f"{Colors.BOLD}Session Statistics{Colors.RESET}")
    print(f"{'─' * 40}")
    print(f"Sessions:  {total_sessions}")
    print(f"Messages:  {total_messages}")
    print(f"  User:      {role_counts['user']}")
    print(f"  Assistant: {role_counts['assistant']}")
    print(f"  Tools:     {role_counts['toolResult']}")
    print(f"Total Cost: ${total_cost:.2f}")
    print()
    
    if dates:
        print(f"{Colors.BOLD}Sessions by Date{Colors.RESET}")
        print(f"{'─' * 40}")
        for date in sorted(dates.keys(), reverse=True)[:10]:
            bar = "█" * min(dates[date], 20)
            print(f"{date}  {bar} {dates[date]}")


def main():
    parser = argparse.ArgumentParser(
        description="Search through OpenClaw/Clawdbot session logs",
        epilog="""
Examples:
  convo-search "kubernetes"              Search all sessions
  convo-search "error" --role assistant  Only assistant messages
  convo-search "fix" --date today        Today's sessions only
  convo-search "friday" -C 3             3 lines of context
  convo-search --stats                   Show session statistics
  convo-search "deploy" --json           JSON output
        """,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    
    parser.add_argument("query", nargs="?", help="Search pattern (regex supported)")
    parser.add_argument("-d", "--date", help="Date filter: today, yesterday, week, month, YYYY-MM-DD, or YYYY-MM-DD:YYYY-MM-DD")
    parser.add_argument("-r", "--role", choices=["user", "assistant", "all"], help="Filter by role")
    parser.add_argument("-C", "--context", type=int, default=0, help="Lines of context around matches")
    parser.add_argument("-n", "--max-results", type=int, default=50, help="Maximum results (default: 50)")
    parser.add_argument("-i", "--ignore-case", action="store_true", help="Case-insensitive search")
    parser.add_argument("-j", "--json", action="store_true", help="JSON output")
    parser.add_argument("--stats", action="store_true", help="Show session statistics")
    parser.add_argument("--no-color", action="store_true", help="Disable colors")
    parser.add_argument("--sessions-dir", help="Override sessions directory path")
    parser.add_argument("-l", "--list", action="store_true", help="List sessions only")
    
    args = parser.parse_args()
    
    # Handle color
    use_color = not args.no_color and sys.stdout.isatty()
    if not use_color:
        Colors.disable()
    
    # Find sessions directory
    if args.sessions_dir:
        sessions_dir = Path(args.sessions_dir)
    else:
        sessions_dir = get_sessions_dir()
    
    if not sessions_dir.exists():
        print(f"Sessions directory not found: {sessions_dir}", file=sys.stderr)
        print("Use --sessions-dir to specify the path", file=sys.stderr)
        sys.exit(1)
    
    # Parse date filter
    date_filter = None
    if args.date:
        try:
            date_filter = parse_date_filter(args.date)
        except ValueError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
    
    # List mode
    if args.list:
        session_files = sorted(sessions_dir.glob("*.jsonl"), reverse=True)
        for session_path in session_files:
            if ".deleted." in session_path.name:
                continue
            session_date = get_session_date(session_path)
            if date_filter and session_date:
                start, end = date_filter
                if not (start <= session_date < end):
                    continue
            size = session_path.stat().st_size
            size_str = f"{size / 1024:.1f}K" if size < 1024 * 1024 else f"{size / (1024 * 1024):.1f}M"
            date_str = session_date.strftime("%Y-%m-%d %H:%M") if session_date else "unknown"
            print(f"{date_str}  {size_str:>8}  {session_path.stem}")
        return
    
    # Stats mode
    if args.stats:
        print_stats(sessions_dir, date_filter)
        return
    
    # Require query for search
    if not args.query:
        parser.print_help()
        sys.exit(1)
    
    # Compile pattern
    flags = re.IGNORECASE if args.ignore_case else 0
    try:
        pattern = re.compile(args.query, flags)
    except re.error as e:
        print(f"Invalid regex: {e}", file=sys.stderr)
        sys.exit(1)
    
    # Role filter
    role_filter = args.role if args.role and args.role != "all" else None
    
    # Search
    matches = list(search_sessions(
        sessions_dir,
        pattern,
        date_filter=date_filter,
        role_filter=role_filter,
        max_results=args.max_results,
    ))
    
    if args.json:
        output = [
            {
                "session_id": m.session_id,
                "date": m.session_date,
                "timestamp": m.timestamp,
                "role": m.role,
                "text": m.text,
                "line": m.line_num,
            }
            for m in matches
        ]
        print(json.dumps(output, indent=2))
        return
    
    if not matches:
        print(f"No matches found for: {args.query}")
        return
    
    print(f"{Colors.BOLD}Found {len(matches)} match{'es' if len(matches) != 1 else ''}{Colors.RESET}\n")
    
    for match in matches:
        print_match(match, use_color, args.context)
    
    if len(matches) == args.max_results:
        print(f"{Colors.DIM}(results limited to {args.max_results}, use -n to show more){Colors.RESET}")


if __name__ == "__main__":
    main()
