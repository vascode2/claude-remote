#!/usr/bin/env python3
"""Local CLI for managing the Telegram bridge allowlist.

Usage:
    bridge_admin.py status
    bridge_admin.py pair <code>            # approve a pending pair code
    bridge_admin.py allow <sender_id>      # add a sender id directly
    bridge_admin.py revoke <sender_id>     # remove
    bridge_admin.py policy pairing|allowlist
    bridge_admin.py reset-session <chat_id>
    bridge_admin.py set-token <token>      # write/update the bot token

Token is stored in ~/claude-remote/bridge/.env with chmod 600.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

HOME = Path.home()
BRIDGE_DIR = HOME / "claude-remote" / "bridge"
ENV_FILE = BRIDGE_DIR / ".env"
ALLOWLIST_FILE = BRIDGE_DIR / "allowlist.json"


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text())


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def default_allowlist():
    return {
        "allowed_sender_ids": [],
        "pending_pair_codes": {},
        "policy": "pairing",
        "session_by_chat": {},
    }


def cmd_status(_):
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    token = "set" if (ENV_FILE.exists() and "TELEGRAM_BOT_TOKEN=" in ENV_FILE.read_text()) else "MISSING"
    print(f"token:    {token}  ({ENV_FILE})")
    print(f"policy:   {al['policy']}")
    print(f"allowed:  {al['allowed_sender_ids'] or '(empty)'}")
    pend = al.get("pending_pair_codes") or {}
    if pend:
        print("pending pair codes:")
        now = int(time.time())
        for code, info in pend.items():
            age = now - info["ts"]
            print(f"  {code}  sender={info['sender_id']} "
                  f"({info.get('sender_name','?')}) age={age}s")
    else:
        print("pending: (none)")
    sess = al.get("session_by_chat") or {}
    if sess:
        print(f"sessions: {len(sess)} chat(s)")


def cmd_pair(args):
    if len(args) != 1:
        sys.exit("usage: pair <code>")
    code = args[0].lower().strip()
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    pend = al.get("pending_pair_codes") or {}
    if code not in pend:
        sys.exit(f"no pending code '{code}'. status:\n  pending: "
                 f"{list(pend.keys()) or '(none)'}")
    info = pend.pop(code)
    sid = info["sender_id"]
    if sid not in al["allowed_sender_ids"]:
        al["allowed_sender_ids"].append(sid)
    save_json(ALLOWLIST_FILE, al)
    print(f"approved sender {sid} ({info.get('sender_name','?')})")


def cmd_allow(args):
    if len(args) != 1:
        sys.exit("usage: allow <sender_id>")
    sid = int(args[0])
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    if sid not in al["allowed_sender_ids"]:
        al["allowed_sender_ids"].append(sid)
    save_json(ALLOWLIST_FILE, al)
    print(f"added {sid}")


def cmd_revoke(args):
    if len(args) != 1:
        sys.exit("usage: revoke <sender_id>")
    sid = int(args[0])
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    al["allowed_sender_ids"] = [x for x in al["allowed_sender_ids"] if x != sid]
    save_json(ALLOWLIST_FILE, al)
    print(f"removed {sid}")


def cmd_policy(args):
    if len(args) != 1 or args[0] not in {"pairing", "allowlist"}:
        sys.exit("usage: policy pairing|allowlist")
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    al["policy"] = args[0]
    save_json(ALLOWLIST_FILE, al)
    print(f"policy = {args[0]}")


def cmd_reset_session(args):
    if len(args) != 1:
        sys.exit("usage: reset-session <chat_id>")
    al = load_json(ALLOWLIST_FILE, default_allowlist())
    sess = al.setdefault("session_by_chat", {})
    sess.pop(args[0], None)
    save_json(ALLOWLIST_FILE, al)
    print(f"session reset for chat {args[0]}")


def cmd_set_token(args):
    if len(args) != 1:
        sys.exit("usage: set-token <token>")
    token = args[0].strip()
    if ":" not in token or not token.split(":", 1)[0].isdigit():
        sys.exit("token format unexpected (should be like 123456789:AAH...)")
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    if ENV_FILE.exists():
        for raw in ENV_FILE.read_text().splitlines():
            if raw.strip().startswith("TELEGRAM_BOT_TOKEN="):
                continue
            lines.append(raw)
    lines.append(f"TELEGRAM_BOT_TOKEN={token}")
    ENV_FILE.write_text("\n".join(lines).rstrip() + "\n")
    os.chmod(ENV_FILE, 0o600)
    print(f"token saved to {ENV_FILE}")
    print("now run: launchctl kickstart -k gui/$(id -u)/com.user.claude-remote-bridge")


def cmd_logs(args):
    n = "50"
    follow = False
    for a in args:
        if a in ("-f", "--follow"):
            follow = True
        elif a.lstrip("-").isdigit():
            n = a.lstrip("-")
    log_path = Path.home() / "Library/Logs/claude-remote-bridge.log"
    if not log_path.exists():
        sys.exit(f"no log at {log_path}")
    cmd = ["/usr/bin/tail", f"-{n}"]
    if follow:
        cmd.append("-f")
    cmd.append(str(log_path))
    os.execv(cmd[0], cmd)


def cmd_restart(_args):
    os.execvp("launchctl", ["launchctl", "kickstart", "-k",
                            f"gui/{os.getuid()}/com.user.claude-remote-bridge"])


COMMANDS = {
    "status": cmd_status,
    "pair": cmd_pair,
    "allow": cmd_allow,
    "revoke": cmd_revoke,
    "policy": cmd_policy,
    "reset-session": cmd_reset_session,
    "set-token": cmd_set_token,
    "logs": cmd_logs,
    "restart": cmd_restart,
}


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print(__doc__)
        return 1
    COMMANDS[sys.argv[1]](sys.argv[2:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
