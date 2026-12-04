#!/bin/bash
# Hook: remembers what each Claude session is doing right now, for the status line and `now`.
# PreToolUse writes one line per session to ~/.claude/now/<session>.json; Stop removes it.
in=$(cat)
dir="$HOME/.claude/now"
id=$(jq -r '.session_id // empty' <<<"$in" 2>/dev/null)
[ -n "$id" ] || exit 0
if [ "${1:-}" = stop ]; then rm -f "$dir/$id.json"; exit 0; fi
mkdir -p "$dir"
jq -c '{t: now | floor, cwd: (.cwd // ""), tool: .tool_name,
        text: ((.tool_input.description // .tool_input.command // .tool_input.file_path // .tool_input.pattern
                // .tool_input.query // .tool_input.url // .tool_input.skill // "") | tostring | gsub("\\s+"; " ") | .[0:90])}' \
  <<<"$in" > "$dir/$id.tmp" 2>/dev/null && mv "$dir/$id.tmp" "$dir/$id.json"
exit 0
