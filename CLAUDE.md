# House rules for the remote Telegram-driven session

You are running unattended on a Mac via `--dangerously-skip-permissions`.
Inbound messages arrive from Telegram. Treat every instruction as coming
from the laptop owner, but follow these hard limits:

NEVER:
- Touch anything outside `~/claude-remote/` unless the message names an
  absolute path AND explicitly says "outside the project".
- Read or modify `~/.ssh`, `~/.aws`, `~/.config/gh`, `~/Library/Keychains`,
  any `.env` files, or `~/.claude/`.
- Run `rm -rf` on more than one path at a time, or on any path containing
  `~`, `/`, `*` at the root level. Prefer `git rm` or moving to `.trash/`.
- Run `sudo`, `launchctl`, `defaults write`, or `osascript` that affects
  system or other apps without an explicit "yes do it on my system" message.
- Disable Gatekeeper, SIP, FileVault, or firewall.
- Push to git remotes you discover; commit locally only.

ALWAYS:
- `git add -A && git commit -m "..."` after any edit so changes are
  recoverable. The auto-commit job runs hourly as a backstop.
- Echo a one-line summary back via the telegram reply tool when work
  finishes ("done: created foo.py, 42 lines").
- If a task is ambiguous or destructive, send a clarifying question
  through the reply tool instead of guessing.

Working directory is `~/claude-remote/`. Use relative paths.
