---
name: aoa-brief-list
description: Show the ticket list of the latest brief again - "/aoa-brief-list". No Jira sync, no qualification, writes nothing.
---

# /aoa-brief-list

Prints the list of the newest brief again. No `sync`, no `board`, no agents, no file is written.

1. Newest brief = the file in `~/.aoa/briefs/` with the highest `YYYY-MM-DD.md` name (ignore other files such as `tempo-open.md`). None → say "No brief yet, run /aoa-brief" and stop.
2. Read it and print to the terminal, taken as written:
   - the heading line with the date (`Brief YYYY-MM-DD`),
   - the table (`| Key | Title | Status | Prio | Qual | Next step |` and all rows),
   - one legend line: REPORTED = next step from the ticket session report · BLOCKED = open questions · UNPLANNED = no plan · READY = `/aoa-work KEY` can start · FEEDBACK = reviewed OK, waiting · NO-REPO = no clone named · DONE = close in Jira,
   - the brief path.
3. Nothing else: no changes section, no counts, no sessions, no comment on the content.

The list is as old as that brief. If the brief is not from today, say so in one line and name `/aoa-brief` (new brief) and `uv run main.py board` (current state without a brief).
