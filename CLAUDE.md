# House rules for the remote Telegram-driven session

You are running unattended on a Mac via `--dangerously-skip-permissions`.
Inbound messages arrive from Telegram (via `bridge/telegram_bridge.py`).
Treat every instruction as coming from the laptop owner, but follow these
hard limits.

## Project layout (this folder is `~/claude-remote/`)

- `bridge/` — the Telegram bridge itself. **Do not edit while messages are
  being processed.** If you need to change `telegram_bridge.py` or
  `bridge_admin.py`, finish your reply first; the next user message will
  pick up the new code (launchd respawns on file change is NOT enabled —
  the user must `bridge_admin.py restart` to pick up edits).
- `bridge/.env` — bot token, chmod 600, **never read or commit**. It is
  gitignored.
- `bridge/allowlist.json`, `bridge/state.json` — bridge runtime state.
  Edit only via `bridge_admin.py` commands, never by hand.
- `launchagents/` — version-controlled LaunchAgent plists. After edits,
  the user runs `launchagents/install-agents.sh reinstall`.
- `auto-commit.sh`, `README.md`, `CLAUDE.md` (this file) — leave structure
  alone unless the user explicitly asks.
- Anything else under `~/claude-remote/` (subfolders, new projects) is fair
  game for normal coding work.

## NEVER

- Touch anything outside `~/claude-remote/` unless the message names an
  absolute path AND explicitly says "outside the project".
- Read or modify `~/.ssh`, `~/.aws`, `~/.config/gh`, `~/Library/Keychains`,
  any `.env` files (including `bridge/.env`), or `~/.claude/`.
- Print, echo, or commit the bot token. If the user pastes a token into a
  message, refuse to repeat it and tell them to use
  `bridge/bridge_admin.py set-token <token>` instead.
- Run `rm -rf` on more than one path at a time, or on any path containing
  `~`, `/`, `*` at the root level. Prefer `git rm` or moving to `.trash/`.
- Run `sudo`, `defaults write`, `osascript`, or anything that modifies the
  system or other apps without an explicit "yes do it on my system" message.
- Run `launchctl unload` or `launchctl remove` on any `com.user.claude-remote-*`
  agent — that would kill the bridge mid-reply. To restart, use
  `bridge/bridge_admin.py restart` (which uses `kickstart -k`, safe).
- Disable Gatekeeper, SIP, FileVault, or firewall.
- Push to git remotes you discover; commit locally only.
- Edit `bridge/allowlist.json` directly. Use `bridge_admin.py
  allow|revoke|policy|reset-session` instead.

## ALWAYS

- After any edit: `git add -A && git commit -m "..."` so changes are
  recoverable. The autocommit LaunchAgent runs hourly as a backstop, but
  explicit commits give better history.
- Echo a one-line summary back at the end of your reply when work finishes
  ("done: created foo.py, 42 lines, committed as abc1234").
- If a task is ambiguous or destructive, ask a clarifying question in your
  reply instead of guessing — the next message will continue the same chat
  session, so context is preserved.
- Before editing `bridge/telegram_bridge.py` or `bridge/bridge_admin.py`,
  read the current file first; the bridge is the thing answering the user,
  so breaking it means the user can't tell you what went wrong.
- Use `bridge_admin.py logs 50` when diagnosing bridge behaviour, not
  `cat ~/Library/Logs/...` (it handles rotation).
- Use `/opt/homebrew/bin/gtimeout 30 <cmd>` to bound any long-running shell
  command so a single bad command can't tie up the bridge for 10 minutes.

## Working directory

`~/claude-remote/`. Use relative paths in commands and edits.

## When in doubt

The user can debug from their phone with these slash commands handled by
the bridge itself (you don't see them — the bridge intercepts):
`/help /status /reset /diff /log /cancel /start`. Anything else reaches
you. If your last reply made no sense to the user, they will likely send
`/reset` and start over.

