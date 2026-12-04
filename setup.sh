#!/usr/bin/env bash
# Prepare this machine: private data folder outside the repo, memory location, global report skill.
# Safe to run again; it never overwrites existing files.
set -euo pipefail
repo="$(cd "$(dirname "$0")" && pwd)"
# AOA_HOME: shell variable, else the repo's .env (path setting only), else ~/.aoa
if [ -z "${AOA_HOME:-}" ] && [ -f "$repo/.env" ]; then
  AOA_HOME="$(sed -n 's/^AOA_HOME=//p' "$repo/.env" | tail -1 | sed -e 's/[[:space:]]#.*$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^[\"']//" -e "s/[\"']$//")"
fi
home="${AOA_HOME:-$HOME/.aoa}"; home="${home/#\~/$HOME}"

mkdir -p "$home"/{tickets,wiki,briefs,errors,memory}
[ -f "$home/tickets/repos.md" ] || printf '# Local clones\n\nOne line per clone: key prefix, path, remote, what it is.\n' > "$home/tickets/repos.md"
[ -f "$home/errors/index.md" ] || printf '# Production errors\n\nOne row per cause, newest first. Status: OPEN, NOISE, FIXED.\n\n| First seen | Site | Error | Status | Impact |\n|---|---|---|---|---|\n' > "$home/errors/index.md"
[ -f "$home/sites.md" ] || printf '# Known sites\n\nOne row per site for /aoa-error.\n\n| Log says | Server (ssh) | Docroot | drush | Log files | Code |\n|---|---|---|---|---|---|\n' > "$home/sites.md"
[ -f "$home/wiki/README.md" ] || cp "$repo/templates/wiki/README.md" "$home/wiki/README.md"
if [ ! -f "$home/.env" ]; then
  printf 'JIRA_BASE_URL=https://your-site.atlassian.net\nJIRA_EMAIL=\nJIRA_API_TOKEN=\n# AOA_SKIP_PREFIX=TIME-\n' > "$home/.env"
  chmod 600 "$home/.env"
  echo "created $home/.env: fill in the Jira values"
fi

# Claude's memory for this project: private, outside the repo (per machine, git-ignored file).
local_settings="$repo/.claude/settings.local.json"
python3 - "$local_settings" "$home/memory" <<'PY'
import json, sys
from pathlib import Path
p, mem = Path(sys.argv[1]), sys.argv[2].replace(str(Path.home()), "~")
d = json.loads(p.read_text()) if p.is_file() else {}
if "autoMemoryDirectory" not in d:
    d["autoMemoryDirectory"] = mem
    p.write_text(json.dumps(d, indent=2) + "\n")
PY

# These skills must work from ticket sessions in other repos.
mkdir -p "$HOME/.claude/skills"
for skill in aoa-report aoa-tempo aoa-wiki aoa-brief-list; do
  link="$HOME/.claude/skills/$skill"
  if [ -L "$link" ] || [ ! -e "$link" ]; then
    ln -sfn "$repo/.claude/skills/$skill" "$link"
  else
    echo "kept $link: it is a real folder, not a link. Remove it yourself if /$skill should come from this repo."
  fi
done

# `aoa-cli board`, `aoa-cli sessions KEY` from any folder and any terminal tab.
mkdir -p "$HOME/.local/bin"
if [ ! -e "$HOME/.local/bin/aoa-cli" ]; then
  printf '#!/bin/sh\nexec uv run --quiet --project "%s" "%s/main.py" "$@"\n' "$repo" "$repo" > "$HOME/.local/bin/aoa-cli"
  chmod +x "$HOME/.local/bin/aoa-cli"
  case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "add ~/.local/bin to your PATH to use the aoa-cli command" ;; esac
fi

# Rules for texts sent to other people, and the helpers that hand them over without terminal line breaks.
mkdir -p "$home/bin"
for f in writing.md global.md logins.md wiki/build_arch.py wiki/build_gitlab.py wiki/build_infra.py bin/say bin/now bin/clipfix.swift bin/clipfix-install; do
  [ -e "$home/$f" ] || cp "$repo/templates/$f" "$home/$f"
done
chmod +x "$home/bin/say" "$home/bin/now" "$home/bin/clipfix-install"

# Quiet status line (usage at the start, the current step while Claude works) and the hook that feeds it.
# Only added when you have no status line of your own; needs jq.
for f in statusline.sh now-hook.sh; do
  [ -e "$HOME/.claude/$f" ] || { cp "$repo/templates/claude/$f" "$HOME/.claude/$f"; chmod +x "$HOME/.claude/$f"; }
done
python3 - "$HOME/.claude/settings.json" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
d = json.loads(p.read_text()) if p.is_file() else {}
if "statusLine" not in d:
    d["statusLine"] = {"type": "command", "command": "~/.claude/statusline.sh"}
    hooks = d.setdefault("hooks", {})
    if not any("now-hook.sh" in json.dumps(v) for v in hooks.values()):
        hooks.setdefault("PreToolUse", []).append({"matcher": "*", "hooks": [{"type": "command", "command": "~/.claude/now-hook.sh"}]})
        hooks.setdefault("Stop", []).append({"hooks": [{"type": "command", "command": "~/.claude/now-hook.sh stop"}]})
    p.write_text(json.dumps(d, indent=2) + "\n")
PY

# Rules for every project (your own file, e.g. how texts for other people are written): import it globally.
if [ -f "$home/global.md" ]; then
  case "$home" in "$HOME"/*) import="@~${home#"$HOME"}/global.md" ;; *) import="@$home/global.md" ;; esac
  grep -qxF "$import" "$HOME/.claude/CLAUDE.md" 2>/dev/null || printf '%s\n' "$import" >> "$HOME/.claude/CLAUDE.md"
fi

echo "private data: $home"
echo "next: uv sync && uv run main.py board"
[ "$(uname)" = Darwin ] && echo "optional (macOS): $home/bin/clipfix-install cleans texts you copy out of the terminal"
