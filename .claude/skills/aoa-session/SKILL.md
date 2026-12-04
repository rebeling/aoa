---
name: aoa-session
description: Start a ticket in its own Claude session - "/aoa-session KEY". Creates the worktree, prints a short start line and the first message for the new session. The hub session stays for management.
---

# /aoa-session KEY

Hub = this aoa session (brief, planning, notes, wiki, Slack/Tempo texts). Ticket work runs in its own session.

1. Repo: from `~/.aoa/tickets/KEY.notes.md` `repo:` line or `~/.aoa/tickets/KEY.md` "Repo and files". Unknown → stop: "Name the repo: /aoa-brief KEY: repo <path>". Never guess.
2. Base branch: `base:` note, else the repo's develop branch per `~/.aoa/wiki/repos/<repo>.md`. `branch:` note → work on that branch, no new one. Existing clone whose branch contains KEY → reuse it.
3. Set up the worktree yourself (local, reversible): `git -C <repo path> worktree add ../<repo>-KEY -b <fix|feature>/KEY <base>` (skip if it exists or a clone is reused), then copy gitignored files the work needs (e.g. `config*.yaml`, `.env.local`) from the source clone. Never hand the user a long `&&` chain to paste: pasted long lines break into two commands in the user's terminal.
   `<hub>` = absolute path of this repo (the folder with `main.py`). Print two code blocks:
   - Start line, short: `cd ~/<path>/<repo>-KEY && claude`
   - First message:
     ```
     Ticket KEY "<title>". Plan: ~/.aoa/tickets/KEY.md, notes: ~/.aoa/tickets/KEY.notes.md (read both; hub CLAUDE.md rules apply). Jira: uv run --project <hub> <hub>/main.py get KEY --json --comments. What earlier sessions on this ticket asked and ended with: uv run --project <hub> <hub>/main.py sessions KEY (read it before the first step if it prints any). Fix test-first, never commit (I commit). Commit and MR text: one line, no body, no Co-Authored-By, no Claude mention, no TODO-N key (local only). After each milestone (implemented, pushed, stage, live, done) run /aoa-report KEY. Time: /aoa-tempo.
     ```
4. Append `- YYYY-MM-DD: session started in <workdir> on <branch>` to `~/.aoa/tickets/KEY.notes.md` (`<workdir>` as `~/...`). Paths under the home folder are written as `~/...` (never `/Users/<name>/`): `~/.aoa` syncs between machines with different user names.

Never start coder/reviewer, never open the session yourself.
