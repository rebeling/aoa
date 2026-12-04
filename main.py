"""Read-only CLI for the user's Jira Cloud tickets.

Private data (tickets, wiki, briefs, memory, credentials) lives outside this repo in ~/.aoa,
or wherever AOA_HOME points (shell variable, or a `.env` next to this script that may hold
nothing but AOA_HOME). Jira config: JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN from the shell
or from $AOA_HOME/.env (shell wins). See .env.example.

    uv run main.py mytickets [--json]
    uv run main.py get KEY [KEY...] [--json] [--comments]
    uv run main.py sync [--json] [--snapshot PATH]
    uv run main.py board [KEY...] [--json|--md] [--sync] [--watch SECONDS] [--wiki]   # offline status from ~/.aoa/tickets
    uv run main.py tempo [date] [--open] [--book KEY DURATION [TEXT]]                  # Tempo drafts from sessions, commits, reports
    uv run main.py sessions [KEY] [--grep REGEX] [--days N] [--archive] [--json]       # what earlier Claude sessions were about
    uv run main.py login WORDS... [--list] [--no-open]                                 # login link for a system in ~/.aoa/logins.md
    uv run main.py comment KEY "text"      # the only write; "-" reads text from stdin
"""

import argparse
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import urlopen  # patched in tests

REQUIRED_ENV = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")


def aoa_home(env=None):
    """Folder with the private data. Never inside the repo: the repo is public."""
    env = os.environ if env is None else env
    return Path(env.get("AOA_HOME") or "~/.aoa").expanduser()
MY_TICKETS_JQL = (
    "assignee = currentUser() AND statusCategory != Done "
    "ORDER BY priority ASC, updated DESC"
)
LIST_FIELDS = "summary,status,priority,updated"
ISSUE_FIELDS = "summary,status,priority,issuetype,description,labels"


class CliError(Exception):
    def __init__(self, message, code):
        super().__init__(message)
        self.code = code


def load_dotenv(path, env):
    """Read KEY=VALUE lines from path into env. Non-empty env values win. `# comment` after a value is dropped."""
    if not Path(path).is_file():
        return
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = re.sub(r"\s+#.*$", "", value.strip()).strip("'\"")
        if not env.get(key.strip()):
            env[key.strip()] = value


def load_config(env):
    missing = [k for k in REQUIRED_ENV if not env.get(k)]
    if missing:
        raise CliError(f"Missing env var(s): {', '.join(missing)}", 2)
    return {
        "base_url": env["JIRA_BASE_URL"].rstrip("/"),
        "email": env["JIRA_EMAIL"],
        "token": env["JIRA_API_TOKEN"],
    }


def request(cfg, path, params, body=None):
    url = f"{cfg['base_url']}{path}" + (f"?{urlencode(params)}" if params else "")
    creds = base64.b64encode(f"{cfg['email']}:{cfg['token']}".encode()).decode()
    headers = {"Authorization": f"Basic {creds}", "Accept": "application/json"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode()
    req = urllib.request.Request(url, headers=headers, data=data, method="POST" if data else "GET")
    try:
        with urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        try:
            messages = json.load(e).get("errorMessages", [])
        except (ValueError, AttributeError):
            messages = []
        detail = "; ".join(messages) or e.reason
        raise CliError(f"HTTP {e.code}: {detail}", 1) from e
    except urllib.error.URLError as e:
        raise CliError(f"Connection failed: {e.reason}", 1) from e


def name(field):
    return field["name"] if field else ""


def browse_url(cfg, key):
    return f"{cfg['base_url']}/browse/{key}"


def my_tickets(cfg):
    rows = []
    params = {"jql": MY_TICKETS_JQL, "fields": LIST_FIELDS, "maxResults": 100}
    while True:
        page = request(cfg, "/rest/api/2/search/jql", params)
        for it in page.get("issues", []):
            if it["key"].startswith(SKIP_PREFIX):
                continue
            f = it["fields"]
            rows.append({
                "key": it["key"],
                "status": name(f.get("status")),
                "priority": name(f.get("priority")),
                "summary": f.get("summary") or "",
                "updated": f.get("updated") or "",
                "url": browse_url(cfg, it["key"]),
            })
        token = page.get("nextPageToken")
        if not token:
            return rows
        params["nextPageToken"] = token


def get_comments(cfg, key):
    page = request(cfg, f"/rest/api/2/issue/{key}/comment", {"orderBy": "created"})
    return [{
        "id": c.get("id"),
        "author": (c.get("author") or {}).get("displayName") or "",
        "created": c.get("created") or "",
        "body": c.get("body") or "",
    } for c in page.get("comments", [])]


def get_issue(cfg, key, comments=False, count_comments=False):
    fields = ISSUE_FIELDS + (",comment" if count_comments else "")
    it = request(cfg, f"/rest/api/2/issue/{key}", {"fields": fields})
    f = it["fields"]
    issue = {
        "key": it["key"],
        "type": name(f.get("issuetype")),
        "status": name(f.get("status")),
        "priority": name(f.get("priority")),
        "labels": f.get("labels") or [],
        "summary": f.get("summary") or "",
        "description": f.get("description") or "",
        "url": browse_url(cfg, it["key"]),
    }
    if comments:
        issue["comments"] = get_comments(cfg, key)
    if count_comments:
        thread = (f.get("comment") or {}).get("comments") or []
        issue["comment_count"] = (f.get("comment") or {}).get("total", len(thread))
        if thread:
            issue["last_comment"] = {
                "author": (thread[-1].get("author") or {}).get("displayName") or "",
                "created": thread[-1].get("created") or "",
            }
    return issue


DIFF_FIELDS = ("summary", "status", "priority", "type", "labels", "description")
DEFAULT_SKIP_PREFIX = "TIME-"  # timetracking buckets, never work; override with AOA_SKIP_PREFIX
SKIP_PREFIX = DEFAULT_SKIP_PREFIX


def load_snapshot(path):
    """Stored tickets by key, without timetracking buckets. A missing or broken file counts as empty."""
    try:
        snap = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in snap.items() if not k.startswith(SKIP_PREFIX)} if isinstance(snap, dict) else {}


def check_login(cfg):
    """Raise when Jira does not accept the credentials (search then looks like 'no tickets')."""
    try:
        request(cfg, "/rest/api/2/myself", None)
    except CliError as e:
        raise CliError(f"Jira login not accepted ({e}); check JIRA_API_TOKEN. Snapshot kept.", 1) from e


def sync(cfg, snapshot_path):
    """Compare current tickets with the stored snapshot; refresh it; return the diff."""
    path = Path(snapshot_path)
    old = load_snapshot(path)
    current = {r["key"]: r for r in my_tickets(cfg)}
    if not current and old:
        check_login(cfg)  # Jira answers an invalid token with an empty search, not an error
    diff = {"new": [], "gone": sorted(k for k in old if k not in current),
            "changed": [], "touched": [], "unchanged": []}
    new = {}
    for key, row in current.items():
        prev = old.get(key)
        if prev and prev.get("updated") == row["updated"]:
            new[key] = prev
            diff["unchanged"].append(key)
            continue
        detail = get_issue(cfg, key, count_comments=True)
        detail["updated"] = row["updated"]
        new[key] = detail
        if prev is None:
            diff["new"].append(key)
        else:
            fields = {f: [prev[f], detail.get(f)] for f in DIFF_FIELDS
                      if f in prev and prev[f] != detail.get(f)}
            if fields:
                diff["changed"].append({"key": key, "fields": fields})
            else:
                # Jira bumped `updated` without a field change: usually a comment.
                added = (detail["comment_count"] - prev["comment_count"]
                         if "comment_count" in prev else None)
                diff["touched"].append({"key": key, "new_comments": added,
                                        "last_comment": detail.get("last_comment")})
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        os.replace(path, path.with_name(path.stem + ".prev.json"))  # one step back, by hand if needed
    tmp = path.with_name(path.name + ".tmp")  # replace in one step: an interrupted run keeps the old snapshot
    tmp.write_text(json.dumps(new, indent=2, ensure_ascii=False))
    os.replace(tmp, path)
    return diff


def format_sync(diff):
    lines = []
    if diff["new"]:
        lines.append("New: " + ", ".join(diff["new"]))
    if diff["gone"]:
        lines.append("Gone: " + ", ".join(diff["gone"]))
    for ch in diff["changed"]:
        for field, (a, b) in ch["fields"].items():
            if field == "description":
                lines.append(f"{ch['key']} description changed")
            else:
                lines.append(f"{ch['key']} {field}: {a} -> {b}")
    for t in diff.get("touched", []):
        by = (t.get("last_comment") or {}).get("author")
        what = (f"{t['new_comments']} new comment(s)" if (t["new_comments"] or 0) > 0
                else "updated, no field change")
        lines.append(f"{t['key']} {what}" + (f", last comment by {by}" if by else ""))
    return "\n".join(lines) if lines else "Nothing changed."


# --- board: ticket status computed from tickets/ files, no Jira call -------------------

NOTE_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}): ?(.*)")
# A ticket is closed by a note the user stands behind: "done (user).", "(user) Done.", "closed by user: …",
# a "REPORT done" from the ticket session, or a line ending in "Status: done.". "Done: part one" does not count.
CLOSED_RE = re.compile(r"^\(user\) (done|closed)\b|^(done|closed) (\(user|by user)|^REPORT done\b|\bstatus: done\.?$", re.IGNORECASE)
PLAN_NEUTRAL_RE = re.compile(r"REPORT |session started |\d{1,3}%")  # notes that never call for a new plan
QUAL_NEXT = {"UNPLANNED": "Plan it", "FEEDBACK": "Waiting for feedback",
             "READY": "Ready to implement", "NO-REPO": "Name the repo", "DONE": "Close it"}
# Rough % of work done: from the newest REPORT state, else from the qual. A note "60% app part missing" overrides it until a newer REPORT.
PROGRESS_REPORT = {"implemented": 50, "pushed": 70, "stage": 90, "live": 95, "done": 100}
PROGRESS_QUAL = {"-": 0, "UNPLANNED": 0, "BLOCKED": 10, "NO-REPO": 10, "READY": 20, "FEEDBACK": 70, "DONE": 100}
PROGRESS_RE = re.compile(r"(\d{1,3})%\s*(.*)")
KEY_FILE_RE = re.compile(r"^([A-Z][A-Z0-9]*-(?:\d{4}-)?\d+)(\.notes|\.done|\.review)?\.md$")


def parse_notes(text):
    """Return (title, [[date, text], ...]). Lines after a dated line continue that entry."""
    title, entries = "", []
    for line in text.splitlines():
        m = NOTE_RE.match(line)
        if m:
            entries.append([m[1], m[2]])
        elif line.startswith("# ") and not title and not entries:
            title = line[2:].strip()
        elif entries and line.strip():
            entries[-1][1] += "\n" + line.strip()
    return title, entries


def section(text, heading):
    m = re.search(rf"^## {re.escape(heading)}\s*\n(.*?)(?=^## |\Z)", text, re.DOTALL | re.MULTILINE)
    return m[1].strip() if m else ""


def git_state(workdir):
    """Branch, changed files and unpushed commits of a clone, from one git call."""
    r = subprocess.run(["git", "-C", workdir, "status", "--porcelain=v2", "--branch"],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None
    state = {"branch": None, "dirty": 0, "unpushed": None}  # unpushed None = no upstream
    for line in r.stdout.splitlines():
        if line.startswith("# branch.head "):
            state["branch"] = line[len("# branch.head "):]
        elif line.startswith("# branch.ab "):
            state["unpushed"] = int(line.split()[2])  # "+N"
        elif not line.startswith("#"):
            state["dirty"] += 1
    return state


def home_path(path, home=None):
    """A path under a home folder as `~/...`, whichever Mac wrote it (`/Users/alice/`, `/home/bob/`), so notes,
    briefs and commands work on every machine that syncs ~/.aoa."""
    path = str(path)
    if home and (path + "/").startswith(str(home).rstrip("/") + "/"):
        return "~" + path[len(str(home).rstrip("/")):]
    return re.sub(r"^/(?:Users|home)/[^/]+(?=/|$)", "~", path)


def resume_command(workdir, home):
    """`cd ~/<workdir> && claude --resume <id>` for the newest transcript of that workdir on this machine."""
    slug = re.sub(r"[^A-Za-z0-9]", "-", str(Path(workdir).resolve()))
    logs = list((Path(home) / ".claude" / "projects" / slug).glob("*.jsonl"))
    if not logs:
        return None
    shown = home_path(workdir, home)
    shown = "~/" + shlex.quote(shown[2:]) if shown.startswith("~/") else shlex.quote(shown)
    return f"cd {shown} && claude --resume {max(logs, key=lambda p: p.stat().st_mtime).stem}"


def ticket_row(key, tdir, snap):
    def read(suffix):
        p = Path(tdir) / f"{key}{suffix}.md"
        return p.read_text(errors="replace") if p.is_file() else None
    plan, notes, review = read(""), read(".notes"), read(".review")
    note_title, entries = parse_notes(notes or "")
    jira = snap.get(key) or {}
    row = {"key": key, "title": jira.get("summary") or "", "status": jira.get("status") or "",
           "priority": jira.get("priority") or "", "url": jira.get("url") or "",
           "in_jira": key in snap, "plan": plan is not None, "planned": None, "questions": 0,
           "notes_newer": False, "report": None, "review": None, "repos": [], "workdir": None,
           "git": None, "resume": None, "closed": False, "jira_key": None, "progress": None, "missing": ""}
    if plan:
        head = plan.splitlines()[0] if plan.strip() else ""
        m = re.match(r"# \[[^\]]+\]\(([^)]+)\): ?(.*)", head)
        if m:
            row["url"], row["title"] = row["url"] or m[1], row["title"] or m[2]
        m = re.search(r"planned (\d{4}-\d{2}-\d{2})", plan)
        row["planned"] = m[1] if m else None
        row["questions"] = len(re.findall(r"^\d+\. ", section(plan, "Open questions for the ticket writer"), re.MULTILINE))
        row["repos"] = re.findall(r"^- Repo: (\S+)", section(plan, "Repo and files"), re.MULTILINE)
    if not row["title"]:
        row["title"] = re.sub(rf"^{re.escape(key)}\s*[—:-]*\s*", "", note_title)
    if not row["title"] and entries:
        row["title"] = re.sub(r"^(added\.|\(user\)|REPORT \w+\.)\s*", "", entries[0][1].splitlines()[0])
    session, hand = False, None
    for date, text in entries:
        first = text.splitlines()[0] if text else ""
        if CLOSED_RE.search(first):
            row["closed"] = True
        elif re.match(r"reopened\b", first, re.IGNORECASE):
            row["closed"] = False
        m = re.match(r"Jira key ([A-Z][A-Z0-9]*-\d+)", first)
        if m:
            row["jira_key"] = m[1]
        m = re.match(r"repo:? (\S+)", text)
        if m and m[1] not in row["repos"]:
            row["repos"].append(m[1])
        m = re.search(r"session started in (\S+)", text)
        if m:
            row["workdir"], session = home_path(m[1].strip("`").rstrip(".,;)`")), True
        elif not session and (m := re.search(r"worktree `?(~?/\S+)", text)):
            row["workdir"] = home_path(m[1].rstrip(".,;)`"))
        m = re.match(r"REPORT (\w+)", text)
        if m:
            nxt = re.search(r"Next: (.+)", text)
            row["report"] = {"date": date, "state": m[1].lower(),
                             "next": nxt[1].strip().rstrip(".") if nxt else ""}
            hand = None
        elif m := PROGRESS_RE.match(first):
            hand = (min(int(m[1]), 100), m[2].strip().rstrip("."))
    row["repos"] = [r for r in row["repos"] if not r.startswith("unknown")]
    if review:
        verdicts = re.findall(r"^## Verdict: (\w+)", review, re.MULTILINE)
        row["review"] = verdicts[-1] if verdicts else None
    if entries:
        row["last_note"] = entries[-1][0]
        # Only notes that carry a decision or an answer make a plan stale, not reports of progress.
        relevant = [d for d, t in entries if not PLAN_NEUTRAL_RE.match(t)]
        if plan and relevant:
            plan_file, notes_file = Path(tdir) / f"{key}.md", Path(tdir) / f"{key}.notes.md"
            same_day_later = (relevant[-1] == row["planned"] == entries[-1][0]
                              and not PLAN_NEUTRAL_RE.match(entries[-1][1])
                              and notes_file.stat().st_mtime > plan_file.stat().st_mtime)
            row["notes_newer"] = not row["planned"] or relevant[-1] > row["planned"] or same_day_later
    rep = row["report"]
    report_is_news = rep and (not row["planned"] or rep["date"] >= row["planned"])
    if row["closed"]:
        qual = "DONE"
    elif report_is_news:
        qual = "REPORTED"
    elif not plan:
        qual = "UNPLANNED" if row["in_jira"] else "-"
    elif row["review"] == "OK":
        qual = "FEEDBACK"
    elif not row["repos"]:
        qual = "NO-REPO"
    elif row["questions"]:
        qual = "BLOCKED"
    else:
        qual = "READY"
    row["qual"] = qual
    row["next"] = (rep["next"] if qual == "REPORTED" else
                   f"Clarify {row['questions']} questions" if qual == "BLOCKED" else
                   QUAL_NEXT.get(qual, ""))
    if hand and not row["closed"]:
        row["progress"], row["missing"] = hand
    elif qual == "REPORTED":
        row["progress"] = PROGRESS_REPORT.get(rep["state"])
    else:
        row["progress"] = PROGRESS_QUAL.get(qual)
    return row


def board(tdir, snapshot_path, keys=(), everything=False, home=None):
    """One row per ticket. Default: open Jira tickets plus open local keys (TODO-N)."""
    home = home or Path.home()
    snap = load_snapshot(snapshot_path)
    local = sorted({m[1] for f in Path(tdir).glob("*.md") if (m := KEY_FILE_RE.match(f.name))},
                   key=lambda k: (k.rsplit("-", 1)[0], int(k.rsplit("-", 1)[1])))
    known = [k for k in local if k not in snap] + list(snap)
    rows = [ticket_row(k, tdir, snap) for k in known + [k for k in keys if k not in known]]
    # A TODO that later got a Jira key keeps its files: show its state on the Jira row.
    by_key = {r["key"]: r for r in rows}
    for todo in rows:
        target = by_key.get(todo["jira_key"])
        if target and (todo["plan"] or todo["report"]) and not target["plan"] and not target["report"]:
            for f in ("plan", "planned", "questions", "report", "review", "repos", "workdir",
                      "qual", "next", "closed", "progress", "missing"):
                target[f] = todo[f]
            target["files_under"] = todo["key"]
    if keys:
        rows = [by_key[k] for k in keys]
    elif not everything:
        rows = [r for r in rows if r["in_jira"] or (r["key"].startswith("TODO-") and not r["closed"]
                                                    and r["jira_key"] not in snap)]
    # git state per worktree: one call each, all worktrees at once (big clones are slow to stat)
    dirs = sorted({wd for r in rows if r["workdir"] and Path(wd := os.path.expanduser(r["workdir"])).is_dir()})
    with ThreadPoolExecutor(max_workers=8) as pool:
        states = dict(zip(dirs, pool.map(git_state, dirs)))
    for r in rows:
        wd = os.path.expanduser(r["workdir"] or "")
        if wd in states:
            r["git"], r["resume"] = states[wd], resume_command(wd, home)
    return rows


def short(text, n):
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n - 1].rstrip() + "…"


def progress(r, n):
    if r["progress"] is None:
        return ""
    return short(f"{r['progress']}% {r['missing']}".strip(), n)


def format_board(rows):
    if not rows:
        return "No tickets."
    def git(r):
        g = r["git"]
        if not g:
            return ""
        return f"{g['dirty']} dirty" + (f", {g['unpushed']} unpushed" if g["unpushed"] else "")
    def report(r):
        return f"{r['report']['date'][5:]} {r['report']['state']}" if r["report"] else ""
    table = [("KEY", "QUAL", "DONE", "STATUS", "REPORT", "GIT", "NEXT", "TITLE")] + [
        (r["key"], r["qual"], progress(r, 30), short(r["status"], 14), report(r), git(r),
         short(r["next"], 44), short(r["title"], 50)) for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(7)]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(row, widths)) + "  " + row[7]
                     for row in table)


def format_board_md(rows):
    lines = ["| Key | Title | Status | Prio | Qual | Done | Next step |", "|---|---|---|---|---|---|---|"]
    for r in rows:
        key = f"[{r['key']}]({r['url']})" if r["url"] else r["key"]
        cells = [key, short(r["title"], 50), r["status"] or "—", r["priority"] or "—",
                 r["qual"].replace("-", "—") if r["qual"] == "-" else r["qual"], progress(r, 40), r["next"]]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    return "\n".join(lines)


def wiki_state(r):
    if r["closed"]:
        return "done"
    if r["report"]:
        return r["report"]["state"]
    return "open" if r["in_jira"] or r["key"].startswith("TODO-") else "gone from Jira, no report"


def format_wiki_tickets(rows, today, history=False):
    lines = [
        "---", "type: overview", f"updated: {today}", "generated: uv run main.py board --wiki", "---",
        "# Tickets", "",
        f"Generated {today} by `uv run main.py board --wiki` from the tickets folder and the Jira snapshot. "
        "Never edit by hand." + (" Older hand-written outcomes: [[tickets-history]]." if history else ""), "",
        "State: `open` = in the Jira snapshot or an open TODO, no report yet; a report state "
        "(`implemented`, `pushed`, `stage`, `live`, `blocked`) = newest REPORT in the notes; "
        "`done` = closed in the notes.", "",
        "| Key | Title | Project | State | Repo(s) | Last report | Next | Files |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        key = f"[{r['key']}]({r['url']})" if r["url"] else r["key"]
        files = [n for n, has in (("plan", r["plan"]), ("notes", "last_note" in r),
                                  ("review " + str(r["review"]), r["review"])) if has]
        cells = [key, short(r["title"], 70), r["key"].split("-")[0], wiki_state(r),
                 ", ".join(f"`{home_path(p, Path.home())}`" for p in r["repos"]) or "—",
                 r["report"]["date"] if r["report"] else r.get("last_note", "—"),
                 short(r["next"], 80) if not r["closed"] else "—", ", ".join(files)]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    return "\n".join(lines) + "\n"


def add_comment(cfg, key, text):
    if text == "-":
        text = sys.stdin.read()
    if not text.strip():
        raise CliError("Empty comment, nothing posted.", 2)
    resp = request(cfg, f"/rest/api/2/issue/{key}/comment", None, {"body": text})
    return f"Comment {resp.get('id', '?')} posted to {key}: {browse_url(cfg, key)}"


def format_table(rows):
    if not rows:
        return "No open tickets."
    cols = ("key", "status", "priority", "summary")
    widths = {c: max(len(c), *(len(r[c]) for r in rows)) for c in cols[:-1]}
    def line(r):
        return "  ".join(r[c].ljust(widths[c]) for c in cols[:-1]) + "  " + r["summary"]
    header = {c: c.upper() for c in cols}
    return "\n".join([line(header)] + [line(r) for r in rows])


def format_issue(i):
    return "\n".join([
        f"# {i['key']}: {i['summary']}",
        f"Type: {i['type']}",
        f"Status: {i['status']}",
        f"Priority: {i['priority']}",
        f"Labels: {', '.join(i['labels'])}",
        f"URL: {i['url']}",
        "",
        i["description"],
    ] + [
        f"\n## {c['author']} ({c['created'][:16].replace('T', ' ')}, #{c['id']})\n{c['body']}"
        for c in i.get("comments", [])
    ])


# --- tempo: draft time entries from local evidence, ledger of what is booked -------------

KEY_RE = re.compile(r"\b([A-Z][A-Z0-9]+-\d+)\b")
LEDGER_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) (\S+) ([0-9.hm]+):?(?: (.*))?$")
IDLE_MIN = 15      # a longer gap between two session events counts as a break
LONE_MIN = 5       # an event after a break counts this long
STICKY_MIN = 45    # a key mentioned in a prompt holds for this long after its last mention


def parse_duration(text):
    """'1h30m', '45m', '2h', '1.5h' → minutes; None if not a duration."""
    m = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+)m)?", text.strip().lower())
    if not m or not any(m.groups()):
        return None
    return round(float(m[1] or 0) * 60) + int(m[2] or 0)


def fmt_min(minutes):
    h, m = divmod(int(minutes), 60)
    return f"{h}h{m:02d}m" if h else f"{m}m"


def round_quarter(minutes):
    """Tempo-ready: nearest 15 minutes, at least 15 once there are 5 minutes of work."""
    return 0 if minutes < 5 else max(15, int((minutes + 7.5) // 15) * 15)


def repo_paths(tdir):
    """Clone paths from the table in repos.md."""
    try:
        text = (Path(tdir) / "repos.md").read_text()
    except OSError:
        return []
    paths = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 1 and cells[1][:1] in "~/":
            paths.append(Path(cells[1]).expanduser())
    return paths


def known_keys(tdir, snap):
    keys = set(snap)
    for f in Path(tdir).glob("*.md"):
        m = KEY_FILE_RE.match(f.name)
        if m:
            keys.add(m[1])
    return keys


def prompt_text(rec):
    """Text a human typed (also slash-command arguments); '' for tool results and meta lines."""
    if rec.get("type") != "user" or rec.get("isMeta") or rec.get("toolUseResult") is not None:
        return ""
    c = rec.get("message", {}).get("content")
    if isinstance(c, list):
        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
    return c if isinstance(c, str) else ""


def local_path(cwd):
    """Transcripts copied from another machine keep that machine's home; map it to this one."""
    m = re.match(r"^/(?:Users|home)/[^/]+(/.*)?$", cwd)
    return Path.home() / m[1].lstrip("/") if m and m[1] else Path(cwd)


def session_label(cwd, branch, hub_dirs, default):
    """Ticket key from branch or worktree name; else the hub default; else '?<folder>'."""
    for text in (branch or "", Path(cwd).name):
        m = KEY_RE.search(text)
        if m:
            return m[1]
    p = Path(cwd)
    if any(p == h or h in p.parents for h in hub_dirs):
        return default
    return f"?{p.name}"


def session_activity(path, lo, hi, roots, hub_dirs, keys, default):
    """[(start, end, label, cwd)] in epoch seconds for one transcript, limited to lo..hi."""
    events = []  # (t, label, cwd)
    sticky, sticky_until = None, 0.0
    with open(path, errors="ignore") as fh:
        for line in fh:
            i = line.find('"timestamp":"')
            if i < 0:
                continue
            ts = line[i + 13:i + 37]
            if not (lo <= ts < hi):
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("type") not in ("user", "assistant") or rec.get("isSidechain") or not rec.get("cwd"):
                continue
            cwd = local_path(rec["cwd"])
            hub = cwd.name in {h.name for h in hub_dirs}
            if not hub and not any(cwd == r or r in cwd.parents for r in roots):
                continue
            t = datetime.fromisoformat(rec["timestamp"]).timestamp()
            mentioned = {k for k in KEY_RE.findall(prompt_text(rec)) if k in keys}
            if len(mentioned) == 1:
                sticky, sticky_until = mentioned.pop(), t + STICKY_MIN * 60
            label = default if hub else session_label(cwd, rec.get("gitBranch"), hub_dirs, default)
            if (label == default or label.startswith("?")) and sticky and t <= sticky_until:
                label = sticky
            events.append((t, label, str(cwd)))
    events.sort()
    spans = []
    for n, (t, label, cwd) in enumerate(events):
        nxt = events[n + 1][0] if n + 1 < len(events) else None
        end = nxt if nxt is not None and nxt - t <= IDLE_MIN * 60 else t + LONE_MIN * 60
        spans.append((t, end, label, cwd))
    return spans


def collect_activity(claude_home, first, last, roots, hub_dirs, keys, default):
    """{day: {label: {"minutes": float, "dirs": set}}} and {day: (first, last) epoch} from all transcripts."""
    start = datetime.combine(first, datetime.min.time()).astimezone()
    end = datetime.combine(last + timedelta(days=1), datetime.min.time()).astimezone()
    lo = start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
    hi = end.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")
    minutes = {}  # epoch minute → {label: cwd}
    for f in Path(claude_home, "projects").glob("*/*.jsonl"):
        if f.stat().st_mtime < start.timestamp():
            continue
        for s, e, label, cwd in session_activity(f, lo, hi, roots, hub_dirs, keys, default):
            for mnt in range(int(s // 60), int(e // 60) + (e % 60 > 0)):
                minutes.setdefault(mnt, {})[label] = cwd
    days, spans = {}, {}
    for mnt, labels in minutes.items():
        t = mnt * 60
        if not (start.timestamp() <= t < end.timestamp()):
            continue
        day = datetime.fromtimestamp(t).date().isoformat()
        a, b = spans.get(day, (t, t))
        spans[day] = (min(a, t), max(b, t + 60))
        for label, cwd in labels.items():  # parallel sessions share the minute
            slot = days.setdefault(day, {}).setdefault(label, {"minutes": 0.0, "dirs": set()})
            slot["minutes"] += 1 / len(labels)
            slot["dirs"].add(Path(cwd).name)
    return days, spans


def day_commits(paths, day):
    """[(label, hash, time, subject)] of the user's own commits on that day, deduplicated across clones."""
    seen, out = set(), []
    for p in paths:
        if not (p / ".git").exists():
            continue
        email = subprocess.run(["git", "-C", str(p), "config", "user.email"],
                               capture_output=True, text=True, check=False).stdout.strip()
        r = subprocess.run(["git", "-C", str(p), "log", "--all", "--source", f"--author={email}",
                            f"--since={day} 00:00", f"--until={day} 23:59:59",
                            "--date=format-local:%H:%M", "--format=%h%x09%ad%x09%S%x09%s"],
                           capture_output=True, text=True, check=False)
        for line in r.stdout.splitlines():
            h, at, ref, subject = (line.split("\t", 3) + ["", "", ""])[:4]
            if h in seen:
                continue
            seen.add(h)
            m = KEY_RE.search(subject) or KEY_RE.search(ref)
            out.append((m[1] if m else f"?{p.name}", h, at, subject))
    return out


def day_reports(tdir, day):
    """{key: [what, ...]} from `REPORT` notes dated that day."""
    out = {}
    for f in Path(tdir).glob("*.notes.md"):
        key = f.name[:-len(".notes.md")]
        for date, text in parse_notes(f.read_text(errors="ignore"))[1]:
            m = re.match(r"REPORT (\w+)\.\s*(.*?)(?:\s+Branch |\s+Tests |\s+Next:|\n|$)", text)
            if date == day and m:
                what = re.split(r"(?<=[a-z0-9)])\. ", m[2])[0].rstrip(".")  # first sentence
                out.setdefault(key, []).append(f"{m[1]}: {what}" if what else m[1])
    return out


def plan_titles(tdir):
    """{key: title} from the first heading of plan or notes files (covers closed and TODO keys)."""
    out = {}
    for f in sorted(Path(tdir).glob("*.md"), key=lambda f: ".notes" in f.name):
        m = KEY_FILE_RE.match(f.name)
        if not m or m[2] not in (None, ".notes") or m[1] in out:
            continue
        with f.open(errors="ignore") as fh:
            head = fh.readline()
        if head.startswith("# "):
            title = re.sub(r"^\[?[A-Z][A-Z0-9]*-\d+\]?(\([^)]*\))?\s*[:—-]*\s*", "", head[2:].strip())
            if title:
                out[m[1]] = title
    return out


def ledger_path(home, day):
    return Path(home) / "tempo" / f"{day[:7]}.md"


def read_ledger(home, day):
    """{key: minutes} booked on that day."""
    booked = {}
    try:
        lines = ledger_path(home, day).read_text().splitlines()
    except OSError:
        return booked
    for line in lines:
        m = LEDGER_RE.match(line)
        if m and m[1] == day and parse_duration(m[3]) is not None:
            booked[m[2]] = booked.get(m[2], 0) + parse_duration(m[3])
    return booked


def book(home, day, key, duration, text):
    minutes = parse_duration(duration)
    if minutes is None:
        raise CliError(f"Not a duration: {duration} (use 1h30m, 45m, 2h)", 2)
    path = ledger_path(home, day)
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "" if path.exists() else f"# Tempo {day[:7]}\n\nBooked entries, one per line. Written by `main.py tempo --book`.\n\n"
    line = f"- {day} {key} {fmt_min(minutes)}: {text}".rstrip(": ") + "\n"
    with path.open("a") as fh:
        fh.write(head + line)
    return line.strip()


def tempo_day(day, act, span, commits, reports, booked, titles):
    """Entries for one day, biggest first."""
    labels = set(act) | {c[0] for c in commits} | set(reports) | set(booked)
    entries = []
    for label in labels:
        minutes = act.get(label, {}).get("minutes", 0.0)
        mine = [c for c in commits if c[0] == label]
        if reports.get(label):
            text = "; ".join(dict.fromkeys(reports[label]))
        elif mine:
            text = "; ".join(dict.fromkeys(re.sub(rf"^{re.escape(label)}:?\s*", "", c[3]) for c in mine))
        else:
            text = titles.get(label, "")
        text = short(text, 100)
        draft = round_quarter(minutes)
        entries.append({
            "key": label, "minutes": round(minutes), "draft": draft,
            "booked": booked.get(label, 0), "open": max(0, draft - booked.get(label, 0)),
            "text": text, "jira": not label.startswith(("?", "TODO-")) and label != "hub",
            "dirs": sorted(act.get(label, {}).get("dirs", ())),
            "commits": [f"{c[2]} {c[1]} {c[3]}" for c in mine],
            "reports": reports.get(label, []),
        })
    entries.sort(key=lambda e: (-e["draft"], e["key"]))
    active = sum(v["minutes"] for v in act.values())
    return {
        "date": day, "active": round(active),
        "span": [datetime.fromtimestamp(span[0]).strftime("%H:%M"),
                 datetime.fromtimestamp(span[1] - 60).strftime("%H:%M")] if span else None,
        "booked": sum(booked.values()), "open": sum(e["open"] for e in entries), "entries": entries,
    }


def format_tempo(d):
    span = f" ({d['span'][0]}–{d['span'][1]})" if d["span"] else ""
    out = [(f"Tempo {d['date']} · Claude active {fmt_min(d['active'])}{span} · "
            f"booked {fmt_min(d['booked'])} · open {fmt_min(d['open'])}"),
           "Time outside Claude sessions (meetings, calls) is not in here; add it yourself.", ""]
    for e in d["entries"]:
        if not e["draft"] and not e["booked"] and not e["commits"]:
            continue
        mark = "" if e["jira"] else "   <- no Jira key, map it"
        state = f"   [booked {fmt_min(e['booked'])}]" if e["booked"] else ""
        out.append(f"{d['date']}  {e['key']}  {fmt_min(e['draft'])}  {e['text']}{state}{mark}")
        src = []
        if e["dirs"]:
            src.append(f"{fmt_min(e['minutes'])} in {', '.join(e['dirs'])}")
        if e["commits"]:
            src.append(f"{len(e['commits'])} commit(s)")
        if e["reports"]:
            src.append("report")
        if src:
            out.append(f"    from: {' · '.join(src)}")
    out += ["", 'Booked one? main.py tempo --book KEY 1h15m "text" --date ' + d["date"]]
    return "\n".join(out)


def run_tempo(args, env):
    home = aoa_home(env)
    tdir = Path(args.tickets)
    today = datetime.now().date()
    if args.book:
        day = resolve_day(args.date or "today", today)
        key, duration, *text = args.book
        print(book(home, day, key, duration, " ".join(text)))
        return 0
    snap = load_snapshot(tdir / "snapshot.json")
    titles = plan_titles(tdir)
    titles.update({k: v["summary"] for k, v in snap.items() if v.get("summary")})
    hub_dirs = [Path(__file__).resolve().parent, home.resolve()]
    paths = repo_paths(tdir)
    roots = ([Path(r).expanduser() for r in env["AOA_TEMPO_ROOTS"].split(":") if r]
             if env.get("AOA_TEMPO_ROOTS") else sorted({p.parent for p in paths}) + hub_dirs)
    default = env.get("AOA_TEMPO_DEFAULT") or "hub"
    keys = known_keys(tdir, snap)
    claude_home = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if args.open is not None:
        last = today - timedelta(days=1)
        first = last - timedelta(days=args.open - 1)
        days, spans = collect_activity(claude_home, first, last, roots, hub_dirs, keys, default)
        rows = []
        for day in sorted(days):
            d = tempo_day(day, days[day], spans.get(day), [], {}, read_ledger(home, day), titles)
            if d["open"] >= 15:
                rows.append({k: d[k] for k in ("date", "active", "booked", "open")})
        if args.json:
            print(json.dumps(rows))
        else:
            print("\n".join(f"{r['date']}  active {fmt_min(r['active'])} · booked {fmt_min(r['booked'])} · "
                            f"open {fmt_min(r['open'])}" for r in rows) or "No open tempo days.")
        return 0
    day = resolve_day(args.date or "today", today)
    d0 = datetime.fromisoformat(day).date()
    days, spans = collect_activity(claude_home, d0, d0, roots, hub_dirs, keys, default)
    d = tempo_day(day, days.get(day, {}), spans.get(day), day_commits(paths, day),
                  day_reports(tdir, day), read_ledger(home, day), titles)
    print(json.dumps(d, ensure_ascii=False) if args.json else format_tempo(d))
    return 0


SECRET_RE = re.compile(r"\b(?:gh[pousr]_|glpat-|tgpat_|sk-|xox[abprs]-|AKIA)[A-Za-z0-9_\-]{8,}"
                       r"|\b(?=[A-Za-z0-9_\-]*\d)(?=[A-Za-z0-9_\-]*[A-Za-z])[A-Za-z0-9_\-]{40,}\b")
NOISE_RE = re.compile(r"<(system-reminder|local-command-[a-z]+|command-[a-z]+|bash-std(?:out|err)|task-notification)>"
                      r".*?</\1>", re.DOTALL)


def clean_prompt(text, limit=300):
    """A prompt as one short line: harness blocks and pasted secrets removed."""
    text = NOISE_RE.sub("", text)
    text = re.sub(r"</?(?:bash-input|pasted_content)[^>]*>", " ", text)
    text = SECRET_RE.sub("[secret]", " ".join(text.split()))
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def session_digest(path, hub_dirs=(), default="hub", keys=()):
    """What one transcript was about: where, when, every prompt the user typed, the last answer.
    None for a transcript without a typed prompt."""
    prompts, last, cwd, branch, first, end = [], None, None, None, None, None
    mentions = {}
    with open(path, errors="ignore") as fh:
        for line in fh:
            is_user = '"type":"user"' in line
            if not is_user and '"type":"assistant"' not in line:
                continue
            if not is_user:
                last = line
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("isSidechain"):
                continue
            raw = prompt_text(rec)
            text = clean_prompt(raw)
            if not text or not rec.get("timestamp"):
                continue
            cwd, branch = rec.get("cwd") or cwd, rec.get("gitBranch") or branch
            first, end = first or rec["timestamp"], rec["timestamp"]
            prompts.append([rec["timestamp"][:16], text])
            for k in KEY_RE.findall(raw):
                if not keys or k in keys:
                    mentions[k] = mentions.get(k, 0) + 1
    if not prompts or not cwd:
        return None
    answer = ""
    if last:
        try:
            content = json.loads(last).get("message", {}).get("content")
            if isinstance(content, list):
                content = "\n".join(x.get("text", "") for x in content if isinstance(x, dict) and x.get("type") == "text")
            answer = SECRET_RE.sub("[secret]", (content or "").strip())[:1200]
        except ValueError:
            pass
    label = session_label(local_path(cwd), branch, [Path(h) for h in hub_dirs], default)
    if (label == default or label.startswith("?")) and mentions:
        label = max(mentions, key=mentions.get)  # hub or plain clone: the key talked about most
    return {"id": Path(path).stem, "label": label, "keys": sorted(mentions), "cwd": home_path(cwd),
            "branch": branch or "", "start": first[:16], "end": end[:16], "prompts": prompts, "answer": answer}


def collect_sessions(claude_home, archive, days=None, hub_dirs=(), default="hub", keys=(), save=False):
    """Digests of every transcript still on disk plus archived ones, newest first.
    `save` stores each digest in `archive`, so it outlives Claude's transcript cleanup."""
    archive = Path(archive)
    found = {}
    if archive.is_dir():
        for f in archive.glob("*.json"):
            try:
                found[f.stem] = json.loads(f.read_text())
            except ValueError:
                continue
    for f in Path(claude_home, "projects").glob("*/*.jsonl"):
        stored = archive / f"{f.stem}.json"
        if stored.is_file() and stored.stat().st_mtime >= f.stat().st_mtime:
            continue
        d = session_digest(f, hub_dirs, default, keys)
        if not d:
            continue
        found[d["id"]] = d
        if save:
            archive.mkdir(parents=True, exist_ok=True)
            stored.write_text(json.dumps(d, ensure_ascii=False))
    rows = sorted(found.values(), key=lambda d: d["end"], reverse=True)
    if days is not None:
        lo = (datetime.now(UTC) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")
        rows = [d for d in rows if d["end"] >= lo]
    return rows


def format_sessions(rows, full=False, pattern=None):
    out = []
    for d in rows:
        head = f"{d['start'][:10]} {d['start'][11:]}  {d['label']:<14} {d['cwd']}  {d['branch']}"
        if pattern:
            hits = [f"  {t[5:].replace('T', ' ')}  {text}" for t, text in d["prompts"] if pattern.search(text)]
            if pattern.search(d["answer"]):
                hits.append("  last answer: " + short(" ".join(d["answer"].split()), 300))
            if hits:
                out += [head + f"  claude --resume {d['id']}"] + hits + [""]
        elif full:
            out += [head, f"  cd {d['cwd']} && claude --resume {d['id']}"]
            out += [f"  {t[11:]}  {text}" for t, text in d["prompts"]]
            out += ["  last answer: " + " ".join(d["answer"].split()), ""] if d["answer"] else [""]
        else:
            out.append(f"{head}  {len(d['prompts']):>3} prompts  {short(d['prompts'][0][1], 60)}")
    return "\n".join(out).rstrip() or "No sessions found."


def run_sessions(args, env):
    home = aoa_home(env)
    tdir = Path(args.tickets)
    claude_home = Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    hub_dirs = [Path(__file__).resolve().parent, home.resolve()]
    keys = known_keys(tdir, load_snapshot(tdir / "snapshot.json"))
    rows = collect_sessions(claude_home, home / "sessions", args.days, hub_dirs,
                            env.get("AOA_TEMPO_DEFAULT") or "hub", keys, save=args.archive)
    if args.archive and not (args.key or args.grep or args.json):
        print(f"{len(rows)} sessions in {home_path(home / 'sessions')}")
        return 0
    if args.key:
        own = [d for d in rows if d["label"] == args.key or args.key in d["cwd"]]
        # Sessions about something else that mention the key: only the prompts that do.
        other = [{**d, "prompts": hits, "answer": ""} for d in rows if d not in own and args.key in d["keys"]
                 and (hits := [p for p in d["prompts"] if args.key in p[1]])]
        rows = sorted(own + other, key=lambda d: d["end"], reverse=True)
    pattern = re.compile(args.grep, re.IGNORECASE) if args.grep else None
    if args.json:
        if pattern:
            rows = [d for d in rows if pattern.search(d["answer"]) or any(pattern.search(t) for _, t in d["prompts"])]
        print(json.dumps(rows, ensure_ascii=False))
    else:
        print(format_sessions(rows, full=bool(args.key), pattern=pattern))
    return 0


LIVE_ENVS = {"live", "prod", "production"}


def read_logins(path):
    """Rows of the table in logins.md: name, env, url, server, command, note."""
    try:
        text = Path(path).read_text()
    except OSError:
        return []
    rows = []
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip().strip("`").replace("\\|", "|") for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if len(cells) < 5 or cells[0].lower() == "name" or set(cells[0]) <= {"-", ":", " "}:
            continue
        cells += [""] * (6 - len(cells))
        rows.append(dict(zip(("name", "env", "url", "server", "command", "note"), cells)))
    return rows


def match_logins(rows, words):
    """Rows where every word is part of name, env or URL; a row whose name and env equal the words wins."""
    words = [w.lower() for w in words]
    hits = [r for r in rows if all(w in f"{r['name']} {r['env']} {r['url']}".lower() for w in words)]
    exact = [r for r in hits if sorted(f"{r['name']} {r['env']}".lower().split()) == sorted(words)]
    return exact or hits


def login_link(row, run=subprocess.run):
    """The one-time link the row's command prints on its server, or the plain URL when it has no command."""
    if not row["command"]:
        return row["url"]
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", row["server"], row["command"]] if row["server"] \
        else ["sh", "-c", row["command"]]
    try:
        r = run(cmd, capture_output=True, text=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise CliError(f"{row['name']} {row['env']}: {e}", 1)
    m = re.search(r"https?://\S+", r.stdout)
    if not m:
        raise CliError(f"{row['name']} {row['env']}: no link in the answer of {row['server'] or 'the command'}.\n"
                       f"{(r.stderr or r.stdout).strip()[-400:]}", 1)
    link = m[0]
    if row["url"]:  # drush without a base URL prints http://default/...
        link = re.sub(r"^https?://(?:default|localhost|127\.0\.0\.1)(?::\d+)?(?=/)", row["url"].rstrip("/"), link)
    return link


def run_login(args, env):
    path = aoa_home(env) / "logins.md"
    rows = read_logins(path)
    if not rows:
        raise CliError(f"No systems in {home_path(path)}. Add a table row: | Name | Env | URL | Server (ssh) | Command | Note |", 1)
    if args.list or not args.words:
        w = max(len(f"{r['name']} {r['env']}") for r in rows)
        print("\n".join(f"{(r['name'] + ' ' + r['env']):<{w}}  {r['url']}{'  (link by command)' if r['command'] else ''}" for r in rows))
        return 0
    hits = match_logins(rows, args.words)
    if len(hits) != 1:
        names = ", ".join(f"{r['name']} {r['env']}" for r in (hits or rows))
        raise CliError(f"{'Several match' if hits else 'Nothing matches'} \"{' '.join(args.words)}\": {names}", 1)
    row = hits[0]
    link = login_link(row)
    live = row["env"].lower() in LIVE_ENVS
    print(f"{row['name']} {row['env']}{' (LIVE)' if live else ''}: {link}")
    if row["note"]:
        print(row["note"])
    if not args.no_open and sys.platform == "darwin":
        subprocess.run(["pbcopy"], input=link, text=True, check=False)
        subprocess.run(["open", link], check=False)
    return 0


def resolve_day(text, today):
    if text in ("today", "yesterday"):
        return (today - timedelta(days=text == "yesterday")).isoformat()
    if text.startswith("-") and text[1:].isdigit():
        return (today - timedelta(days=int(text[1:]))).isoformat()
    try:
        return datetime.fromisoformat(text).date().isoformat()
    except ValueError:
        raise CliError(f"Not a date: {text} (YYYY-MM-DD, today, yesterday, -N)", 2) from None


def run_board(args, env):
    snapshot = Path(args.tickets) / "snapshot.json"
    while True:
        try:
            changes = format_sync(sync(load_config(env), snapshot)) if args.sync else None
        except CliError as e:
            if not args.watch:
                raise
            changes = f"Jira check failed, showing the last known state: {e}"
        if args.wiki:
            rows = board(args.tickets, snapshot, everything=True)
            out = Path(args.tickets).parent / "wiki" / "tickets.md"
            out.parent.mkdir(parents=True, exist_ok=True)
            history = out.with_name("tickets-history.md").is_file()
            out.write_text(format_wiki_tickets(rows, time.strftime("%Y-%m-%d"), history))
            print(f"{out}: {len(rows)} tickets")
            return 0
        rows = board(args.tickets, snapshot, args.keys, args.all)
        slim = [{k: v for k, v in r.items() if v not in (None, False, "", [], 0)} for r in rows]
        text = (json.dumps(slim, ensure_ascii=False) if args.json
                else format_board_md(rows) if args.md else format_board(rows))
        if args.watch:
            print("\033[2J\033[H" + time.strftime("%Y-%m-%d %H:%M:%S"), end="\n\n")
        if changes:
            print(changes, end="\n\n")
        print(text, flush=True)
        if not args.watch:
            return 0
        time.sleep(max(args.watch, 60 if args.sync else 2))


def main(argv=None, env=None):
    if env is None:
        env = dict(os.environ)
        local = {}  # .env in the repo folder: path setting only, never credentials
        load_dotenv(Path(__file__).with_name(".env"), local)
        if local.get("AOA_HOME"):
            env.setdefault("AOA_HOME", local["AOA_HOME"])
        load_dotenv(aoa_home(env) / ".env", env)
    tickets_dir = aoa_home(env) / "tickets"
    global SKIP_PREFIX
    SKIP_PREFIX = env.get("AOA_SKIP_PREFIX") or DEFAULT_SKIP_PREFIX
    parser = argparse.ArgumentParser(description="Fetch Jira tickets.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("mytickets", help="open tickets assigned to me")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("get", help="full details for ticket keys")
    p.add_argument("keys", nargs="+")
    p.add_argument("--json", action="store_true")
    p.add_argument("--comments", action="store_true", help="include the comment thread")
    p = sub.add_parser("comment", help="post a comment to a ticket (the only write)")
    p.add_argument("key")
    p.add_argument("text", help='comment text, or "-" to read from stdin')
    p = sub.add_parser("sync", help="diff my tickets against the stored snapshot")
    p.add_argument("--json", action="store_true")
    p.add_argument("--snapshot", default=str(tickets_dir / "snapshot.json"))
    p = sub.add_parser("board", help="status of every open ticket from ~/.aoa/tickets files (no Jira call)")
    p.add_argument("keys", nargs="*", help="only these keys (also closed or gone ones)")
    fmt = p.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--md", action="store_true", help="markdown table for the brief")
    p.add_argument("--all", action="store_true", help="every key with a file in the tickets folder")
    p.add_argument("--sync", action="store_true", help="run sync first and print what changed")
    p.add_argument("--watch", type=int, metavar="SECONDS", help="redraw every SECONDS (min 60 with --sync)")
    p.add_argument("--wiki", action="store_true", help="write wiki/tickets.md from all keys")
    p.add_argument("--tickets", default=str(tickets_dir))
    p = sub.add_parser("tempo", help="draft Tempo entries for a day from sessions, commits, reports (no Jira call)")
    p.add_argument("date", nargs="?", help="YYYY-MM-DD, today (default), yesterday, -N")
    p.add_argument("--json", action="store_true")
    p.add_argument("--open", type=int, nargs="?", const=14, metavar="DAYS",
                   help="days before today with unbooked time (default 14)")
    p.add_argument("--book", nargs="+", metavar="KEY DURATION [TEXT]",
                   help="record a booked entry in ~/.aoa/tempo/YYYY-MM.md (local only)")
    p.add_argument("--date", dest="book_date", help=argparse.SUPPRESS)
    p.add_argument("--tickets", default=str(tickets_dir))
    p = sub.add_parser("login", help="login link for a system from ~/.aoa/logins.md (no Jira call)")
    p.add_argument("words", nargs="*", help="words of the system's name and environment, e.g. shop portal dev")
    p.add_argument("--list", action="store_true", help="every system in the table")
    p.add_argument("--no-open", action="store_true", help="only print the link: no browser, no clipboard")
    p = sub.add_parser("sessions", help="what earlier Claude sessions were about (no Jira call)")
    p.add_argument("key", nargs="?", help="ticket key or folder name: every prompt and the last answer of its sessions")
    p.add_argument("--grep", metavar="REGEX", help="only prompts and last answers that match")
    p.add_argument("--days", type=int, metavar="N", help="only sessions active in the last N days")
    p.add_argument("--archive", action="store_true",
                   help="store the digests in ~/.aoa/sessions/ so they outlive Claude's transcript cleanup")
    p.add_argument("--json", action="store_true")
    p.add_argument("--tickets", default=str(tickets_dir))
    args = parser.parse_args(argv)

    try:
        if args.cmd == "tempo":
            if args.book and len(args.book) < 2:
                raise CliError("--book needs KEY DURATION [TEXT]", 2)
            args.date = args.book_date or args.date
            return run_tempo(args, env)
        if args.cmd == "login":
            return run_login(args, env)
        if args.cmd == "sessions":
            try:
                return run_sessions(args, env)
            except re.error as e:
                raise CliError(f"--grep: {e}", 2)
        if args.cmd == "board":
            try:
                return run_board(args, env)
            except KeyboardInterrupt:  # leaving --watch
                return 0
        cfg = load_config(env)
        if args.cmd == "mytickets":
            rows = my_tickets(cfg)
            print(json.dumps(rows, indent=2) if args.json else format_table(rows))
        elif args.cmd == "get":
            issues = [get_issue(cfg, k, comments=args.comments) for k in args.keys]
            print(json.dumps(issues, indent=2) if args.json
                  else "\n\n".join(format_issue(i) for i in issues))
        elif args.cmd == "comment":
            print(add_comment(cfg, args.key, args.text))
        else:
            diff = sync(cfg, args.snapshot)
            print(json.dumps(diff, indent=2) if args.json else format_sync(diff))
    except CliError as e:
        print(e, file=sys.stderr)
        return e.code
    return 0


if __name__ == "__main__":
    sys.exit(main())
