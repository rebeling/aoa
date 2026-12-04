# aoa — agent of agents

One hub you talk to. It sends specialised agents out to plan, build and review Jira tickets, and reports back.
You decide at the gates: no agent starts on its own, and nothing is committed, pushed or deployed without you.

## Quick start

Needs [Claude Code](https://docs.claude.com/en/docs/claude-code), [uv](https://docs.astral.sh/uv/) and a
[Jira Cloud API token](https://id.atlassian.com/manage-profile/security/api-tokens).

```sh
git clone https://github.com/rebeling/aoa.git ~/Desktop/aoa
cd ~/Desktop/aoa
./setup.sh            # creates ~/.aoa, the memory setting and the `aoa-cli` command, the global /aoa-report, /aoa-tempo, /aoa-wiki and /aoa-brief-list skills, the import of ~/.aoa/global.md if you have one
$EDITOR ~/.aoa/.env   # JIRA_BASE_URL, JIRA_EMAIL, JIRA_API_TOKEN
claude                # then type /aoa-brief
```

## Code here, your data in `~/.aoa`

This repo holds only code, skills and agents. Everything about your work stays outside it:

| In `~/.aoa` | Content |
|---|---|
| `.env` | Jira credentials; optional `AOA_SKIP_PREFIX` (key prefix of timetracking tickets to leave out) |
| `tickets/` | Per ticket: `KEY.md` plan, `KEY.notes.md` your notes and session reports, `KEY.done.md`, `KEY.review.md`; `repos.md` your local clones; `snapshot.json` last Jira state |
| `briefs/` | One brief per day |
| `wiki/` | What outlives a ticket: projects, repos, how-tos, decisions |
| `errors/` | Prod error reports from `/aoa-error` |
| `sites.md` | Servers per site for `/aoa-error` (ssh target, docroot, logs, clone) |
| `memory/` | Claude's memory for this project |

Another folder: set `AOA_HOME` (see `.env.example`). Pull the repo on any machine; sync `~/.aoa` between your
own machines by your own means. The skills assume the repo sits at `~/Desktop/aoa`; cloned elsewhere, change
that path in the `aoa-report` and `aoa-session` skills.

## A day

1. **`/aoa-brief`**, once in the morning. Syncs Jira, shows what changed, qualifies every ticket, writes the brief.
   It plans and starts nothing. `/aoa-brief-list` shows that brief's list again without a new sync.
2. **`uv run main.py board`** any time after. Same table, instant, no Jira call, no model.
   `board --sync --watch 300` keeps a live view open.
3. **`/aoa-ticket-planner KEY`** writes the plan. Answers and decisions: `/aoa-brief KEY: <note>`.
4. **`/aoa-session KEY`** gives the worktree one-liner and first message for a separate Claude session per ticket.
   Or `/aoa-work KEY`: coder implements test-first, reviewer checks against the plan, at most two rounds.
5. **`/aoa-report KEY`** in the ticket session after each milestone. The board shows it with its next step.
6. You commit, push and deploy.
7. **`/aoa-tempo [date]`** drafts the day's Tempo entries from session times, commits and reports; the brief lists days still open.

```
KEY     QUAL       STATUS       REPORT         GIT                  NEXT                 TITLE
TODO-3  REPORTED                11-20 pushed   0 dirty              Test on stage        Speed up deploy
ABC-12  REPORTED   In Progress  11-21 stage    2 dirty, 1 unpushed  Go live              Export fails for big orders
ABC-15  READY      To Do                                            Ready to implement   Add VAT field to invoice
ABC-17  BLOCKED    To Do                                            Clarify 2 questions  Newsletter per region
XYZ-4   UNPLANNED  To Do                                            Plan it              Login loop on mobile
```

| Qual | Meaning | You do |
|---|---|---|
| `UNPLANNED` | No plan yet | `/aoa-ticket-planner KEY` |
| `NO-REPO` | Plan exists, no clone named | `/aoa-brief KEY: repo: <path>` |
| `BLOCKED` | Open questions for the ticket writer | `/aoa-brief KEY: <answer>` |
| `READY` | Plan complete, repo known | `/aoa-session KEY` or `/aoa-work KEY` |
| `REPORTED` | A ticket session reported a milestone | The report's next step |
| `FEEDBACK` | Implemented, reviewed OK | Wait for stage test or ticket writer |
| `DONE` | Closed in your notes, still open in Jira | Close it in Jira |

Work without a Jira ticket: tell the hub "new todo: …". It becomes `TODO-1`, `TODO-2`, … These keys are local:
never in commits, merge requests, branch names or Jira comments. A notes line `- YYYY-MM-DD: done (user).` closes one.

Also: `/aoa-error <pasted log>` finds the cause of a prod error read-only and suggests a fix (never fixes);
`/aoa-wiki <question>` answers from the wiki, `/aoa-wiki ingest` updates it.

## The brief while you work

The brief belongs to the hub session, but you need it in the middle of ticket work too. Three ways that do not disturb the ticket session:

```sh
aoa-cli board                    # any terminal: current state of every ticket, no Jira call
aoa-cli board --sync --watch 300 # a tab that stays open and redraws
/aoa-brief-list              # inside any Claude session: this morning's list again
```

## Into a system, fast

`~/.aoa/logins.md` is a table of your systems per environment: URL, server, and the command that prints a login link there (for Drupal `drush uli`). Say "I need to see the shop portal on dev" in any session, or type it yourself:

```sh
aoa-cli login shop portal dev   # runs the command over ssh, prints the link, copies it, opens the browser
aoa-cli login                   # every system in the table
```

## What is Claude doing right now

`./setup.sh` installs a quiet status line and a small hook (needs `jq`; skipped when you already have a status line). A fresh session shows the model and your usage in the five-hour window and the week once; while Claude runs a tool the line shows the current step; otherwise it is empty. `~/.aoa/bin/now` lists the current step of every session on the machine.

## Jumping back in

Claude deletes old transcripts, and a new session knows nothing of the ones before it. `main.py sessions` reads every transcript once and keeps a digest per session in `~/.aoa/sessions/`: folder, branch, each prompt you typed, the last answer, the resume command. Pasted tokens are replaced by `[secret]`.

```sh
uv run main.py sessions --days 3          # what ran lately: one line per session
uv run main.py sessions ABC-12            # every session on a ticket, plus prompts elsewhere that mention it
uv run main.py sessions --grep 'deploy'   # who asked what, when, with the resume command
```

`/aoa-session` puts the ticket form into the first message of a new ticket session; `/aoa-brief` archives daily.

## Texts for other people

Slack messages, Jira comments and MR texts follow `~/.aoa/writing.md`: short first draft, result first, language and level per reader (a table you fill with your colleagues). `~/.aoa/global.md` imports it into every Claude session, so ticket sessions in other repos follow it too.

Copying a text out of the terminal adds indents and line breaks. Two helpers in `~/.aoa/bin/` avoid that:

```sh
~/.aoa/bin/say <name> < text     # saves the text in ~/.aoa/outbox/ and puts it in the clipboard
~/.aoa/bin/say --again [name]    # the last saved text again
~/.aoa/bin/clipfix-install       # macOS, once: background helper that cleans a mouse selection of such a text
```

## Architecture map

`uv run ~/.aoa/wiki/build_arch.py` draws `~/.aoa/arch.html` from the tables in `~/.aoa/wiki/connections.md`: who calls whom, one view per project, the systems most others depend on, the release order. `/aoa-wiki ingest` rebuilds it with the other generators.

## GitLab inventory

`uv run ~/.aoa/wiki/build_gitlab.py` reads every GitLab project you are a member of through `glab` (a `read_api` token is enough) and writes `~/.aoa/wiki/gitlab.md`: stack, last activity, CI, local clone, and which of your own packages each project requires, taken from `composer.json`, `package.json`, `pyproject.toml` and `requirements.txt` on the default branch. The table "own packages and who requires them" answers "what does a change in module X reach". It also lists stacks and versions (Drupal core, PHP, Python, Node), main language, CI and deploy jobs, shared pipeline templates, modules kept in a repo's own module folder (and which of them are copied into several repos), and packages that usually come as a pair but are missing in some projects. The architecture map shows the same as the view "Code (GitLab)". Answers are cached per project, so a second run only asks for what changed.

## Infrastructure map

`uv run ~/.aoa/wiki/build_infra.py` (after `build_gitlab.py`) writes `~/.aoa/wiki/infrastructure.md`: every server and what runs on it, the sites each code base serves, each site with environment, URL, server and folder, and how many sites a change in one of your own packages reaches. It reads the drush site aliases and site folders on GitLab, the GitLab environments and `~/.ssh/config`. The architecture map shows it as the view "Infrastructure". Aliases in a repo can be out of date; your wiki project pages win.

## Principles

- **Simple.** Markdown files and one small Python CLI on the standard library. Every agent has one job.
- **Always the repo.** A repo is never guessed: it comes from your `repo: <path>` note or from a clone whose branch contains the ticket key.
- **Knowledge stays.** What a ticket taught goes into the wiki.
- **Private stays private.** No ticket, host or customer detail in this repo; examples are generic.

## Agents

`ticket-planner`, `coder`, `reviewer`, `error-log` in `.claude/agents/`; the commands above are skills in
`.claude/skills/`. Planned: watcher (pipelines, merge requests), releaser, verifier, scribe.

## CLI

The skills call `main.py`; you rarely need it yourself. It reads Jira Cloud and can post a comment, nothing else.

```sh
uv run main.py mytickets [--json]                 # open tickets assigned to you
uv run main.py get ABC-12 [--json] [--comments]   # one or more tickets in full
uv run main.py sync [--json]                      # new / gone / changed / newly commented since last run
uv run main.py board [KEY...] [--json|--md]       # status from ~/.aoa/tickets and the ticket worktrees
uv run main.py sessions [KEY] [--grep REGEX]      # what earlier Claude sessions asked and ended with; --archive keeps digests
uv run main.py comment ABC-12 "text"              # the only write; "-" reads the text from stdin
uv run pytest
```

`sync` fetches details only for tickets whose `updated` stamp changed: a quiet morning costs one request.
Exit codes: `0` ok, `1` Jira or HTTP error, `2` missing setting.
