# claude-remote — Telegram → Claude Code bridge

Run Claude Code on this Mac, drive it from Telegram on your phone.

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

Tried it. The Ezurio organisation has `channelsEnabled: false` in managed
settings. Claude Code logs `--channels blocked by org policy` and silently
drops every inbound `<channel>` event. Until an admin enables it, channels
are dead.

This bridge gets the same end-user experience with no org dependency: it
talks to Telegram directly and shells out to `claude --print`, which works
fine on the Team plan today. The trade-off is no real-time `<channel>` event
streaming into a single long-running session — instead we run a fresh
`claude --print` per message, resuming a per-chat session UUID for context
continuity.

## First-time setup

You only need to do steps 1–3 once.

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
