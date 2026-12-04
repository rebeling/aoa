# All projects

Loaded in every Claude session through `~/.claude/CLAUDE.md` (`./setup.sh` in the aoa repo adds the import).

@writing.md

# Commits, in every repo

One line, `KEY: what changed` where a Jira ticket applies. No body, no Co-Authored-By, no Claude mention. Same for MR titles and descriptions. `TODO-N` keys never appear in commits, MR text, pushed branch names or Jira comments.

Use the repo's `make` targets when one exists for the step, not the raw command behind it.

# Pipelines

GitLab pipelines and merge requests: read them with `glab` (`glab ci status`, `glab ci view`, `glab mr view`) instead of asking the user to paste the result. Read only; no retry, cancel, merge or approve unless the user asks.
