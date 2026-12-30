#!/bin/zsh
# Daily job hunt: fetch → headless agent (/jobs daily, + /jobs weekly on Mondays) → render PDFs → dashboard → notify.
# Launched by launchd via install.sh (daily; launchd runs it on wake if the Mac was asleep, and at login).
# Idempotent per day: exits if today's digest already exists.
# Manual run: <skill-dir>/run-daily.sh [--force]   (override CLI: JOBHUNT_CLI=agy ...)
set -u

HERE="${0:A:h}"
STATE="$HOME/.local/state/jobhunt"
CONFIG="${JOBHUNT_CONFIG:-$HOME/.config/jobhunt/config.toml}"
TODAY=$(date +%F)
LOG="$STATE/logs/$TODAY.log"
export PATH="$HOME/.local/bin:$HOME/.local/share/mise/shims:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"

mkdir -p "$STATE/logs"
exec >>"$LOG" 2>&1
echo "=== $(date '+%F %T') start (pid $$)"

notify() { /usr/bin/osascript -e "display notification \"$1\" with title \"Job hunt\"" || true; }
fail() { echo "$1"; notify "$1"; exit 1; }

# Python ≥ 3.11 (tomllib). macOS's /usr/bin/python3 is older, so prefer mise, then whatever is on PATH.
PY=""
for cand in "$(mise which python3 2>/dev/null)" "$(command -v python3)"; do
  [[ -n "$cand" ]] && "$cand" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null && { PY="$cand"; break; }
done
[[ -n "$PY" ]] || fail "Python 3.11+ not found, see SETUP.md"

AGENT_INFO=$("$PY" -B "$HERE/jobhunt.py" agent) || fail "agent config problem, see $LOG"
AGENT_LINES=("${(@f)AGENT_INFO}")
CLI="$AGENT_LINES[1]"
MODEL="$AGENT_LINES[2]"
DAILY_EFFORT="$AGENT_LINES[3]"
WEEKLY_EFFORT="$AGENT_LINES[4]"
AGENT_BIN=$(command -v "$CLI") || fail "$CLI CLI not found, see SETUP.md"
echo "agent: $CLI (model=$MODEL, daily=$DAILY_EFFORT, weekly=$WEEKLY_EFFORT)"

WHERE=$("$PY" -B "$HERE/jobhunt.py" where) || fail "config problem, see $LOG"
DIRS=("${(@f)WHERE}")
HUNT="$DIRS[1]"
mkdir -p "$HUNT/daily" "$HUNT/applications" "$HUNT/market"

if [[ "${1:-}" != "--force" && -e "$HUNT/daily/$TODAY.md" ]]; then
  echo "digest for $TODAY exists, nothing to do"; exit 0
fi

# One run at a time (launchd can fire on wake and at login close together).
LOCK="$STATE/run.lock"
if ! mkdir "$LOCK" 2>/dev/null; then
  if [[ -n "$(find "$LOCK" -maxdepth 0 -mmin +180 2>/dev/null)" ]]; then rm -rf "$LOCK"; mkdir "$LOCK"
  else echo "another run holds $LOCK"; exit 0; fi
fi
trap 'rm -rf "$LOCK"' EXIT

# After wake the network can take a while.
for i in {1..10}; do /sbin/ping -c1 -t5 1.1.1.1 >/dev/null 2>&1 && break; echo "waiting for network ($i)"; sleep 30; done

if [[ ! -s "$STATE/new/$TODAY.tsv" || "${1:-}" == "--force" ]]; then
  "$PY" -B "$HERE/jobhunt.py" fetch --state "$STATE" || fail "fetch failed, see $LOG"
fi
# Refresh warm intros outside the agent sandbox so Connections.csv stays unreachable to the agent
# while HUNT/market/intros.md stays current for daily triage and drafting.
"$PY" -B "$HERE/jobhunt.py" intros --state "$STATE" >/dev/null || echo "warn: pre-run intros refresh failed"

# Headless agent may only read the hunt dir (cwd) and the dirs added here: state, config, profile dirs outside it.
ADD=(--add-dir "$STATE" --add-dir "${CONFIG:h}")
for d in "${(@)DIRS[2,-1]}"; do ADD+=(--add-dir "$d"); done

agy_settings() {
  "$PY" -B -c '
import json, os, sys
here, py, home = sys.argv[1], sys.argv[2], os.path.expanduser("~")
skill_dirs = list(dict.fromkeys([
    here,
    os.path.join(home, ".gemini/config/skills/jobs"),
    os.path.join(home, ".agents/skills/jobs"),
    os.path.join(home, ".claude/skills/jobs"),
]))
scripts = list(dict.fromkeys([
    os.path.join(here, "jobhunt.py"),
    "~/.gemini/config/skills/jobs/jobhunt.py",
    os.path.join(home, ".gemini/config/skills/jobs/jobhunt.py"),
    "~/.agents/skills/jobs/jobhunt.py",
    os.path.join(home, ".agents/skills/jobs/jobhunt.py"),
    "~/.claude/skills/jobs/jobhunt.py",
    os.path.join(home, ".claude/skills/jobs/jobhunt.py"),
]))
allow = [f"read_file({d})" for d in skill_dirs]
for s in scripts:
    for prefix in ("python3", "python3 -B", py, f"{py} -B"):
        rule = f"command({prefix} {s})"
        if rule not in allow:
            allow.append(rule)
print(json.dumps({
    "toolPermission": "proceed-in-sandbox",
    "enableTerminalSandbox": True,
    "permissions": {"allow": allow},
}))
' "$HERE" "$PY"
}

# Shell execution is restricted to jobhunt.py (score, check, demand, live, sponsor, intros, page); any other
# outside-sandbox command is denied, since -p can't prompt.
# JOBHUNT_HEADLESS=1 tells PreToolUse hooks that auto-approve commands (e.g. "read-only" tiers) to stand down:
# the run reads untrusted listings, so only the wrapper's permission policy may decide.
run_agent() {  # $1 = slash command, $2 = effort
  if [[ "$CLI" == "agy" ]]; then
    local settings extra=()
    settings=$(agy_settings)
    [[ -n "$MODEL" ]] && extra+=(--model "$MODEL")
    if [[ -n "$2" && ! "$MODEL" =~ '-(low|medium|high|xhigh|max)$' && "$MODEL" != *orchestrator* ]]; then
      extra+=(--effort "$2")
    fi
    ( cd "$HUNT" && JOBHUNT_HEADLESS=1 "$AGENT_BIN" -p "$1" "${extra[@]}" --mode accept-edits --sandbox --no-server \
        --settings "$settings" "${ADD[@]}" )
  else
    # Effort goes in CLAUDE_CODE_EFFORT_LEVEL too: SKILL.md's `effort: high` overrides --effort, but not the env var.
    ( cd "$HUNT" && JOBHUNT_HEADLESS=1 CLAUDE_CODE_EFFORT_LEVEL="$2" "$AGENT_BIN" -p "$1" --model "$MODEL" --effort "$2" --permission-mode acceptEdits \
        --allowedTools "Read Write Edit Glob Grep WebFetch WebSearch Bash(python3 ~/.claude/skills/jobs/jobhunt.py *) Bash(python3 $HERE/jobhunt.py *)" \
        "${ADD[@]}" --name "jobs-${1#/jobs }-$TODAY" )
  fi
}

OUT=$(run_agent "/jobs daily" "$DAILY_EFFORT"); RC=$?
print -r -- "$OUT"
AGENT_WARN=""
if [[ ! -s "$HUNT/daily/$TODAY.md" ]]; then
  [[ $RC -eq 0 ]] || fail "daily run failed (rc $RC), see $LOG"
  [[ -n "${OUT//[[:space:]]/}" ]] || fail "daily run produced no output, see $LOG"
  fail "daily run wrote no digest, see $LOG"
fi
if [[ $RC -ne 0 ]]; then
  AGENT_WARN="daily run exited $RC"
elif [[ -z "${OUT//[[:space:]]/}" ]]; then
  AGENT_WARN="daily run produced no summary output"
fi
[[ -z "$AGENT_WARN" ]] || echo "warn: $AGENT_WARN (digest exists; running post-steps)"
if [[ $(date +%u) == 1 ]]; then
  run_agent "/jobs weekly" "$WEEKLY_EFFORT" || notify "weekly review failed, see $LOG"
fi

# Recompute the backlog from whatever answers the run left, refresh intros for new drafts, and re-check today's drafts.
"$PY" -B "$HERE/jobhunt.py" score --state "$STATE" >/dev/null || notify "invalid answer lines today, see $LOG"
"$PY" -B "$HERE/jobhunt.py" intros --state "$STATE" >/dev/null || echo "warn: post-run intros refresh failed"
CHECK=$("$PY" -B "$HERE/jobhunt.py" check --date "$TODAY" | tee /dev/stderr | grep -E '^CHECK [1-9]')
"$PY" -B "$HERE/jobhunt.py" render || notify "PDF render failed, see $LOG"
"$PY" -B "$HERE/jobhunt.py" dashboard || notify "dashboard failed, see $LOG"

SUMMARY=$(print -r -- "$OUT" | grep -E '^JOBS:' | tail -1)
CLAIMS=${${CHECK#CHECK }%% to check*}
notify "${SUMMARY:-daily run finished}${AGENT_WARN:+ · $AGENT_WARN}${CLAIMS:+ · $CLAIMS claims to check} · open daily/$TODAY.md"
echo "=== $(date '+%F %T') done"
