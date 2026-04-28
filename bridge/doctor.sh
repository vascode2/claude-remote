#!/bin/zsh
# Health check for the claude-remote Telegram bridge.
# Run:  ~/claude-remote/bridge/doctor.sh
set -u
RED=$'\033[0;31m'; GRN=$'\033[0;32m'; YLW=$'\033[0;33m'; RST=$'\033[0m'
ok()   { print -- "${GRN}✔${RST} $*"; }
warn() { print -- "${YLW}!${RST} $*"; }
fail() { print -- "${RED}✘${RST} $*"; FAILED=1; }
FAILED=0

print "── claude-remote doctor ─────────────────────────"
print

# 1. Binaries
for b in tmux claude bun python3 git; do
  p=$(command -v $b 2>/dev/null) && ok "$b: $p" || fail "$b not on PATH"
done
print

# 2. Workdir + git
[[ -d $HOME/claude-remote ]] && ok "workdir exists" || fail "no ~/claude-remote"
[[ -d $HOME/claude-remote/.git ]] && ok "git initialised" || warn "no git in ~/claude-remote"
[[ -f $HOME/claude-remote/CLAUDE.md ]] && ok "CLAUDE.md present" || warn "CLAUDE.md missing"
print

# 3. Bridge files
for f in bridge/telegram_bridge.py bridge/bridge_admin.py bridge/allowlist.json; do
  [[ -f $HOME/claude-remote/$f ]] && ok "$f present" || fail "$f missing"
done
if [[ -f $HOME/claude-remote/bridge/.env ]] && grep -q '^TELEGRAM_BOT_TOKEN=' $HOME/claude-remote/bridge/.env; then
  ok "bot token configured"
  perm=$(stat -f '%Lp' $HOME/claude-remote/bridge/.env 2>/dev/null)
  [[ $perm == 600 ]] && ok ".env perms 600" || warn ".env perms $perm (should be 600). Run: chmod 600 $HOME/claude-remote/bridge/.env"
else
  warn "bot token NOT set. Run: ~/claude-remote/bridge/bridge_admin.py set-token <token-from-BotFather>"
fi
print

# 4. LaunchAgents
declare -A AGENT_KIND=( \
  [com.user.claude-remote-bridge]=keepalive \
  [com.user.claude-remote-autocommit]=interval \
  [com.user.claude-remote-caffeinate]=keepalive \
)
for label in com.user.claude-remote-bridge com.user.claude-remote-autocommit com.user.claude-remote-caffeinate; do
  line=$(launchctl list | awk -v l="$label" '$3==l {print $0}')
  if [[ -z $line ]]; then
    fail "$label not loaded — launchctl load -w ~/Library/LaunchAgents/$label.plist"
    continue
  fi
  pid=$(print -- $line | awk '{print $1}')
  rc=$(print -- $line | awk '{print $2}')
  kind=${AGENT_KIND[$label]:-keepalive}
  if [[ $pid == "-" ]]; then
    if [[ $kind == interval ]]; then
      ok "$label scheduled (last rc=$rc, runs hourly)"
    else
      fail "$label loaded but NOT running (last rc=$rc) — should be keepalive"
    fi
  else
    ok "$label running (pid=$pid)"
  fi
done
print

# 5. Sleep prevention
if pmset -g assertions 2>/dev/null | grep -q "caffeinate command-line tool"; then
  ok "system sleep prevented by caffeinate"
else
  warn "caffeinate assertion not active — Mac may sleep and stop polling"
fi
print

# 6. Telegram allowlist sanity
"$HOME/claude-remote/bridge/bridge_admin.py" status 2>&1 | sed 's/^/   /'
print

# 7. Recent log tail
print "── recent bridge log ────────────────────────────"
tail -n 8 $HOME/Library/Logs/claude-remote-bridge.log 2>/dev/null | sed 's/^/   /'
print

# 8. Recent stderr (real errors)
if [[ -s $HOME/Library/Logs/claude-remote-bridge.stderr.log ]]; then
  print "── stderr (last 5 lines) ────────────────────────"
  tail -n 5 $HOME/Library/Logs/claude-remote-bridge.stderr.log | sed 's/^/   /'
fi
print

# 9. Test claude executes
print "── claude smoke test ────────────────────────────"
TEST_SID=$(uuidgen | tr 'A-Z' 'a-z')
OUT=$(cd $HOME/claude-remote && /opt/homebrew/bin/gtimeout 30 \
  claude --print --dangerously-skip-permissions --session-id "$TEST_SID" \
  --permission-mode bypassPermissions --output-format text \
  "respond with only the word DOCTOR_OK" </dev/null 2>&1 | tail -3)
if print -- "$OUT" | grep -q "DOCTOR_OK"; then
  ok "claude --print round-trip works"
else
  fail "claude smoke test failed; output:"
  print -- "$OUT" | sed 's/^/   /'
fi
print

if (( FAILED )); then
  print "${RED}DOCTOR FAILED${RST} — fix items marked ✘ above."
  exit 1
else
  print "${GRN}DOCTOR OK${RST}"
fi
