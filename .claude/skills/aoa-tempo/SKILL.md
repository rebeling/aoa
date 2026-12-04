---
name: aoa-tempo
description: Tempo entries for a day, drafted from Claude sessions, commits and ticket reports - "/aoa-tempo [date|KEY] [correction]", "/aoa-tempo open". Works in the hub and in any ticket session. Records entries as booked in ~/.aoa/tempo/ once the user says so.
---

# /aoa-tempo [date|KEY] [correction]

Hub = the aoa repo: the folder three levels above this skill's base directory (the one with `main.py`). Run its CLI as `uv run --project <hub> <hub>/main.py tempo ...`. It reads local files only, no Jira call.

## Draft

1. Day: argument `YYYY-MM-DD`, `yesterday`, `-N`; default today. Key: argument, else in a ticket session the key in the current branch or folder name; then show only that key's entry.
2. `main.py tempo <day> --json`. Each entry: `key`, `draft` (minutes, rounded to 15), `booked`, `open`, `text`, `jira` (false = no bookable key), `dirs`, `commits`, `reports`. `active` and `span` are Claude time for the day.
3. Shape the entries, then print one plain code block per entry (never a table), line format `YYYY-MM-DD  KEY  1h15m  text`:
   - The user's correction wins over the draft ("short 1h10m", "I book 2h", "not 385").
   - `hub` (no `AOA_TEMPO_DEFAULT` set) and `?<folder>` entries: give the key if the day's reports, notes or commits name exactly one ticket for that folder; else keep the line and ask for the key in one short question at the end.
   - `TODO-N` is local and never goes to Tempo: book it on the Jira key its notes name, else on the communication bucket (`AOA_TEMPO_DEFAULT`), else ask.
   - Text: one short line on what was done, from `reports`/`commits`, in the ticket title's language. No hostnames, IPs, names or secrets.
   - Leave out entries with `open` 0. Entries under 15 minutes merge into the nearest related one.
4. After the blocks, one line: Claude-active time and span, booked so far, and "meetings and calls are not in here".
5. Stop there, no picker. When the user says they booked them ("done", "booked"), run per confirmed block `main.py tempo --book KEY DURATION "text" --date <day>`. That only writes the local ledger `~/.aoa/tempo/YYYY-MM.md`; booking in Tempo stays the user's.

## `/aoa-tempo open`

`main.py tempo --open` lists the days of the last two weeks with unbooked Claude time; also read `~/.aoa/briefs/tempo-open.md` (user-stated days). Print both, oldest first. Nothing else.

## Rules

- The ledger is append-only by this CLI; a wrong line is fixed by the user editing the file.
- Never create Jira worklogs or call Tempo; never record an entry the user has not confirmed as booked.
