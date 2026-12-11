#!/usr/bin/env bash
# Rename the tmux window that hosts this Claude Code session with a short
# summary of the conversation. Runs as an async UserPromptSubmit hook.
#   TMUX_NAME_MAXLEN  max characters of the name (default 20)

MAXLEN="${TMUX_NAME_MAXLEN:-20}"

# Not in tmux, or we are the nested summarizer call: do nothing.
[ -z "$TMUX_PANE" ] && exit 0
[ -n "$CLAUDE_TMUX_NAMING" ] && exit 0

# Window options used for state:
#   @autoname_last  the name this hook last set
#   @autoname_off   1 = never auto-rename this window again
#                   (set automatically on manual rename; or by hand:
#                    tmux set -w @autoname_off 1)
wopt() { tmux show -wv -t "$TMUX_PANE" "$1" 2>/dev/null; }

# Returns 0 if the user has renamed the window by hand.
manually_renamed() {
  local current last
  current="$(tmux display -p -t "$TMUX_PANE" '#{window_name}')"
  last="$(wopt @autoname_last)"
  if [ -n "$last" ]; then
    [ "$current" != "$last" ]
  else
    # Never named by us: a manual rename turns automatic-rename off.
    [ "$(tmux display -p -t "$TMUX_PANE" '#{automatic-rename}')" = "0" ]
  fi
}

stop_if_manual() {
  [ "$(wopt @autoname_off)" = "1" ] && exit 0
  if manually_renamed; then
    tmux set -w -t "$TMUX_PANE" @autoname_off 1
    exit 0
  fi
}

stop_if_manual

input="$(cat)"
session="$(jq -r '.session_id // empty' <<<"$input")"
transcript="$(jq -r '.transcript_path // empty' <<<"$input")"
prompt="$(jq -r '.prompt // empty' <<<"$input")"
[ -z "$session" ] && exit 0

# Count prompts per session; rename only on prompts 1, 3, 10, 25.
state_dir="${XDG_CACHE_HOME:-$HOME/.cache}/claude-tmux-name"
mkdir -p "$state_dir"
count_file="$state_dir/$session"
count=$(( $(cat "$count_file" 2>/dev/null || echo 0) + 1 ))
echo "$count" >"$count_file"
case "$count" in 1|3|10|25) ;; *) exit 0 ;; esac

# Recent user/assistant text from the transcript, plus the new prompt.
context=""
if [ -f "$transcript" ]; then
  context="$(tail -n 200 "$transcript" | jq -r '
    select(.type=="user" or .type=="assistant")
    | .message.content
    | if type=="string" then . else (map(select(.type=="text") | .text) | join(" ")) end
    | select(length > 0)' 2>/dev/null | tail -c 6000)"
fi
context="$context
USER: $prompt"

name="$(printf '%s' "$context" | CLAUDE_TMUX_NAMING=1 timeout 60 claude -p \
  --model haiku --no-session-persistence \
  "Give a short title (aim for $((MAXLEN * 3 / 4)) characters, never more than $MAXLEN; no quotes, no trailing punctuation) for the coding session below. Reply with the title only.
---" 2>/dev/null | head -n 1)"

# Clean up: strip quotes/control chars, collapse spaces, enforce length.
name="$(printf '%s' "$name" | tr -d '"`\r' | tr -s '[:space:]' ' ' | sed 's/^ *//; s/ *$//')"
if [ -z "$name" ]; then
  echo "$(date '+%F %T') empty title (session $session)" >>"$state_dir/errors.log"
  exit 0
fi
if [ "${#name}" -gt "$MAXLEN" ]; then
  cut="${name:0:$MAXLEN}"
  # Cut fell inside a word: drop the partial word if a space exists.
  if [ "${name:$MAXLEN:1}" != " " ] && [[ "$cut" == *" "* ]]; then
    cut="${cut% *}"
  fi
  name="$cut"
fi

# The user may have renamed the window while the model was running.
stop_if_manual
tmux rename-window -t "$TMUX_PANE" "$name"
tmux set -w -t "$TMUX_PANE" @autoname_last "$name"
