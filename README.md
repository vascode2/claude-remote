# claude-remote — Telegram → Claude Code bridge

Run Claude Code on this Mac, drive it from Telegram on your phone.

> **⚠ Disclaimer.** This bridge runs Claude Code with
> `--dangerously-skip-permissions`, meaning anything Claude is asked to do
> via Telegram executes immediately on your Mac with your user permissions
> (including arbitrary shell commands and file edits). It is intended for a
> **single user**, gated to a personal Telegram allowlist, on a personal
> machine. Do not deploy on shared systems and do not expose without
> understanding the security model below. No warranty — see
> [LICENSE](LICENSE).

## Architecture

```
phone  ─┐                         ┌─ ~/claude-remote/  ← cwd
        │  Telegram bot API       │  (git-tracked)
        │  (long-poll HTTPS)      │
        ▼                         ▼
   getUpdates ──→ telegram_bridge.py ──→ subprocess: claude --print --resume <uuid>
                  (LaunchAgent)            (per-chat persistent session)
                       │
                       └──→ sendMessage ──→ phone
```

Three LaunchAgents:

| Label | Job |
|-------|-----|
| `com.user.claude-remote-bridge` | Long-polls Telegram; runs `claude --print` per inbound text. KeepAlive. |
| `com.user.claude-remote-autocommit` | Hourly `git commit -A` in `~/claude-remote/` so any remote-driven change is recoverable. |
| `com.user.claude-remote-caffeinate` | `caffeinate -dimsu` so the Mac never sleeps and stops polling. |

State lives under `~/claude-remote/bridge/`:

- `.env` — `TELEGRAM_BOT_TOKEN=…` (chmod 600, gitignored)
- `allowlist.json` — sender allowlist + per-chat session UUID + policy
- `state.json` — Telegram update offset (gitignored)

Logs:

- `~/Library/Logs/claude-remote-bridge.log` — main bridge log (rotating)
- `~/Library/Logs/claude-remote-bridge.std{out,err}.log` — launchd capture
- `~/Library/Logs/claude-remote-autocommit.log` — hourly commit job

## Why not the official Telegram channel plugin?

Tried it. Our company's Claude Code organisation has `channelsEnabled: false`
in managed settings. Claude Code logs `--channels blocked by org policy` and
silently drops every inbound `<channel>` event. Until an admin enables it,
channels are dead.

This bridge gets the same end-user experience with no org dependency: it
talks to Telegram directly and shells out to `claude --print`, which works
fine on the Team plan today. The trade-off is no real-time `<channel>` event
streaming into a single long-running session — instead we run a fresh
`claude --print` per message, resuming a per-chat session UUID for context
continuity.

## Clean-slate install on a fresh Mac

Use this if you're moving to a new computer or rebuilding from scratch.
Assumes macOS (Apple Silicon or Intel). All commands run in zsh.

### 0. Prerequisites

```zsh
# Homebrew (skip if installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# Required tooling
brew install git coreutils                  # gtimeout comes from coreutils
brew tap oven-sh/bun && brew install oven-sh/bun/bun   # not strictly required for the bridge, used by some workflows

# Claude Code CLI (required)
# follow https://docs.anthropic.com/claude-code  → installs `claude` on PATH
# Then sign in once interactively:
claude       # walks you through claude.ai login
```

Verify:

```zsh
command -v python3 git claude /opt/homebrew/bin/gtimeout
claude --version
```

### 1. Clone (or restore) the repo

If you have a git remote with a backup:

```zsh
git clone https://github.com/<your-user>/claude-remote ~/claude-remote
```

Or if you're transferring from another Mac, copy the folder over (e.g.
`rsync -av old-mac:~/claude-remote/ ~/claude-remote/`). The folder must
end up at exactly `~/claude-remote/` — paths in the LaunchAgent plists
hardcode it. (To use a different location, see "Relocating the install"
below.)

### 2. Install the LaunchAgents

```zsh
chmod +x ~/claude-remote/bridge/*.py ~/claude-remote/bridge/*.sh \
         ~/claude-remote/auto-commit.sh ~/claude-remote/launchagents/install-agents.sh
~/claude-remote/launchagents/install-agents.sh install
```

This expands the `__HOME__` placeholder in each plist, drops them into
`~/Library/LaunchAgents/`, and `launchctl load -w`s them. Verify:

```zsh
launchctl list | grep claude-remote
# expect three entries: bridge, autocommit, caffeinate
~/claude-remote/bridge/doctor.sh
# expect: DOCTOR OK  (token will say MISSING — that's next)
```

### 3. Get a bot token (BotFather)

1. In Telegram, DM **@BotFather** → `/newbot`.
2. Pick a display name and a unique username ending in `bot`.
3. Copy the token (looks like `123456789:AAH...`).
4. Recommended in BotFather:
   - `/setjoingroups` → Disable (bot can't be added to groups)
   - `/setprivacy` → Disable (bot reads all DM messages, which we want)
5. **Enable Telegram 2FA** now: Settings → Privacy & Security → Two-Step
   Verification. With `--dangerously-skip-permissions` this is the only
   thing between a hostile actor with your account and full shell on the
   Mac.

### 4. Activate the bridge

```zsh
~/claude-remote/bridge/bridge_admin.py set-token 123456789:AAH...
~/claude-remote/bridge/bridge_admin.py restart
```

### 5. Pair your phone

1. From Telegram, DM your bot any text (e.g. `hi`).
2. The bot replies with a 5-letter pairing code.
3. On the Mac:

   ```zsh
   ~/claude-remote/bridge/bridge_admin.py pair <code>
   ```

4. Lock it down so no one else can ever pair:

   ```zsh
   ~/claude-remote/bridge/bridge_admin.py policy allowlist
   ```

5. Verify everything end-to-end:

   ```zsh
   ~/claude-remote/bridge/doctor.sh           # expect DOCTOR OK
   ```

   Then send `/help` in Telegram → the bot should reply with the slash
   command menu. Send `say PINGOK` → Claude should reply `PINGOK`.

### Relocating the install

If you can't put the repo at `~/claude-remote/`, you'll need to update
six places: `WORKDIR` in `bridge/telegram_bridge.py`, `BRIDGE_DIR` in
`bridge/bridge_admin.py`, the `cd` path in `auto-commit.sh`, the path
references in `CLAUDE.md`, and the `__HOME__/claude-remote/...` paths in
the three plists under `launchagents/`. Then re-run
`launchagents/install-agents.sh reinstall`.

Easier alternative: install via the portable skill instead, which
templatizes everything to whatever folder you point it at:

```zsh
python3 ~/.copilot/skills/telegram-claude-bridge/assets/install.py ~/your/path
```

(See [the skill](~/.copilot/skills/telegram-claude-bridge/SKILL.md) for
details; it's also how you'd add a Telegram channel to other projects.)

---

## First-time setup (short version)

If the bridge files and LaunchAgents are already in place (e.g. you just
restored the folder and ran step 2 above), you only need steps 1–3 once.

### 1. Get a bot token

1. In Telegram, DM **@BotFather** → `/newbot`.
2. Pick a display name and a unique username ending in `bot`.
3. Copy the token (looks like `123456789:AAH...`).
4. **Enable Telegram 2FA** now: Settings → Privacy & Security → Two-Step
   Verification. With `--dangerously-skip-permissions` this is the only
   thing between a hostile actor with your account and full shell on the
   Mac.

### 2. Save the token

```zsh
~/claude-remote/bridge/bridge_admin.py set-token 123456789:AAH...
launchctl kickstart -k gui/$(id -u)/com.user.claude-remote-bridge
```

### 3. Pair your phone

1. From Telegram, DM your bot any text (e.g. `hi`).
2. The bot replies with a 5-letter pairing code.
3. On the Mac:

   ```zsh
   ~/claude-remote/bridge/bridge_admin.py pair <code>
   ```

4. Lock it down so no one else can ever pair:

   ```zsh
   ~/claude-remote/bridge/bridge_admin.py policy allowlist
   ```

Done. Send the bot another message and Claude responds.

## Day-to-day use

### From the phone

Just DM the bot. Plain text. Tap the keyboard's mic icon to dictate
("create a fastapi project in subdir api with one /hello route, commit
when done"). The bridge runs `claude --print` in `~/claude-remote/` and
sends the assistant's reply back as a Telegram message.

Slash commands (typed in chat):

- `/help` — list of commands
- `/status` — current session UUID + working dir + git HEAD
- `/reset` — start a fresh Claude session for this chat
- `/diff` — git diff --stat HEAD~1..HEAD (recent file changes)
- `/log` — last 5 git commits
- `/cancel` — no-op (queue is sequential)

### On the Mac

Doctor:

```zsh
~/claude-remote/bridge/doctor.sh
```

Check / edit allowlist:

```zsh
~/claude-remote/bridge/bridge_admin.py status
~/claude-remote/bridge/bridge_admin.py allow <sender_id>
~/claude-remote/bridge/bridge_admin.py revoke <sender_id>
~/claude-remote/bridge/bridge_admin.py policy pairing|allowlist
~/claude-remote/bridge/bridge_admin.py reset-session <chat_id>
~/claude-remote/bridge/bridge_admin.py set-token <new-token>
~/claude-remote/bridge/bridge_admin.py logs [N] [-f]   # tail bridge log
~/claude-remote/bridge/bridge_admin.py restart         # kickstart -k bridge
```

Live log:

```zsh
tail -f ~/Library/Logs/claude-remote-bridge.log
```

Pause / resume the bot:

```zsh
launchctl unload ~/Library/LaunchAgents/com.user.claude-remote-bridge.plist
launchctl load -w ~/Library/LaunchAgents/com.user.claude-remote-bridge.plist
```

Recover from a bad change Claude made:

```zsh
cd ~/claude-remote
git log --oneline
git revert <hash>          # safe undo, keeps history
# or
git reset --hard <hash>    # nuclear, drops anything after
```

### Limits

- Sequential. If you send three messages quickly, they execute one at a
  time. No parallel claude processes per chat.
- Per-prompt timeout 10 min (`CLAUDE_TIMEOUT_SECONDS` in `telegram_bridge.py`).
- Per-message size cap 4000 chars.
- Per-reply size cap 3800 chars (longer replies are split into chunks).
- Voice notes / photos / files are **not** processed — bot replies asking
  you to dictate as text.
- Group chats are silently ignored (only private DMs).

## Security model

Threat: anyone with your Telegram account can shell out arbitrary commands
in `~/claude-remote/`.

Layers:

1. Allowlist policy (`policy allowlist` after pairing yourself in).
2. `CLAUDE.md` rules tell Claude to refuse access outside `~/claude-remote/`,
   never touch `~/.ssh`, never `sudo`, etc. Best-effort, not airtight.
3. Hourly auto-commit makes any change reviewable in `git log`.
4. Telegram 2FA (do this now if you haven't).
5. The bridge runs as your user; everything writable by you is reachable.
   Don't put secrets in `~/claude-remote/`.

Things this does **not** protect against:
- A compromised Telegram account.
- Anything Claude is told to do that doesn't violate `CLAUDE.md` (it is
  a guideline, not a sandbox — `--dangerously-skip-permissions` truly
  skips them).
- Network attacks against the Mac itself.

For a stricter setup, drop the `bypassPermissions` mode and switch the
bridge to relay each tool prompt to Telegram for approval. (Future work;
needs `claude` to support permission-relay through `--print`, which it
doesn't today — this is the main reason channels-mode would be nicer once
your admin enables it.)

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Bot doesn't reply in Telegram | bridge not running | `~/claude-remote/bridge/doctor.sh` |
| `bot token NOT set` in doctor | need to set token | `bridge_admin.py set-token <token>` |
| "you aren't authorized" when DMing | policy=allowlist and you aren't in it | `bridge_admin.py policy pairing` then DM bot, then `pair <code>` |
| `claude exited 1: No conversation found` in log | session uuid corrupted | bridge auto-recovers on the next message; `/reset` from chat to force |
| Mac sleeps and bot stops responding | caffeinate dropped | `launchctl list \| grep caffeinate`; reload its plist |
| `--channels blocked by org policy` (you tried channels mode) | admin hasn't enabled `channelsEnabled` | Either ask admin or stay on this bridge |

To reinstall everything from scratch: see commit history.

## License

MIT — see [LICENSE](LICENSE).
