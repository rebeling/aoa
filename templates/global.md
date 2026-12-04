# All projects

Loaded in every Claude session through `~/.claude/CLAUDE.md` (`./setup.sh` in the aoa repo adds the import).

@writing.md

# Commits, in every repo

One line, `KEY: what changed` where a Jira ticket applies. No body, no Co-Authored-By, no Claude mention. Same for MR titles and descriptions. `TODO-N` keys never appear in commits, MR text, pushed branch names or Jira comments.

Use the repo's `make` targets when one exists for the step, not the raw command behind it.

# Pipelines

GitLab pipelines and merge requests: read them with `glab` (`glab ci status`, `glab ci view`, `glab mr view`) instead of asking the user to paste the result. Read only; no retry, cancel, merge or approve unless the user asks.

# Long jobs

Before starting something that runs longer than about a minute (import, build, test suite, agent, server job), say in one line what it is, roughly how long, and how the user can look at it. When it ends, say the result first. The status line shows the current step on its own; `~/.aoa/bin/now` lists what every session is doing.

# Saving a memory

Before saving a memory (a correction, a preference, a fact to keep), ask the user once with a picker: **global or local?**

- **Global**: holds in every project. Append one dated line to "Learned rules" below (texts for other people go into `writing.md` instead). Do not also save it in the project memory.
- **Local**: holds for this repo or ticket only. Save it in the project memory as usual.

Skip the question only when the user already said which one. Never store secrets in either.

# Learned rules

One line each: `- YYYY-MM-DD: rule (why)`. Newest last.
