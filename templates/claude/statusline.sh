#!/bin/bash
# Status line, quiet by design:
#   fresh session (no reply yet): model · usage in the 5-hour window · usage this week, from the last known numbers
#   while Claude runs a tool:     what it is doing, since when
#   otherwise:                    nothing
# Claude Code pipes one JSON object in; nothing here calls the model, so it costs no tokens.
in=$(cat)
cache="$HOME/.claude/statusline-limits.json"
if jq -e '.rate_limits.seven_day.used_percentage != null' <<<"$in" >/dev/null 2>&1; then
  jq -c '.rate_limits' <<<"$in" > "$cache.tmp" 2>/dev/null && mv "$cache.tmp" "$cache"
  now="$HOME/.claude/now/$(jq -r '.session_id // "none"' <<<"$in").json"
  [ -s "$now" ] && jq -r '"working on: " + (if .text == "" then .tool else .text end) + "  (since " + (.t | strflocaltime("%H:%M:%S")) + ")"' "$now" 2>/dev/null
  exit 0
fi
[ -s "$cache" ] || echo null > "$cache"
jq -r --slurpfile saved "$cache" '
  def pct: if . == null then empty else (. | round | tostring) + "%" end;
  def at(f): if . == null then "" else " (resets " + (. | strflocaltime(f)) + ")" end;
  def live: if . == null then null elif .resets_at != null and .resets_at < now then {used_percentage: 0} else . end;
  $saved[0] as $l
  | [ (.model.display_name // .model.id // "?"),
      (($l.five_hour | live) as $w | ($w.used_percentage | pct) as $p | "session " + $p + ($w.resets_at | at("%H:%M"))),
      (($l.seven_day | live) as $w | ($w.used_percentage | pct) as $p | "week " + $p + ($w.resets_at | at("%a %H:%M")))
    ] | join("  ·  ")' <<<"$in" 2>/dev/null
