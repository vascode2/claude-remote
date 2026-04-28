#!/usr/bin/env python3
"""
Telegram → Claude Code bridge (no MCP channels required).

Polls Telegram getUpdates for messages from allowlisted senders, runs
`claude --print --dangerously-skip-permissions` against ~/claude-remote
with the message as the prompt, and posts the assistant reply back.

State files (under ~/claude-remote/bridge/):
    .env                TELEGRAM_BOT_TOKEN=...   (chmod 600)
    allowlist.json      {"allowed_sender_ids": [int, ...],
                         "pending_pair_codes": {"<code>": {sender, chat, ts}},
                         "policy": "pairing"|"allowlist",
                         "session_by_chat": {"<chat_id>": "<uuid>"}}
    state.json          {"update_offset": int}
    bridge.log          rotating log

Run directly:        python3 telegram_bridge.py
Run via launchd:     com.user.claude-remote-bridge.plist
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
import secrets
import signal
import string
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

# ─── Paths and config ──────────────────────────────────────────────────────
HOME = Path.home()
WORKDIR = HOME / "claude-remote"
BRIDGE_DIR = WORKDIR / "bridge"
ENV_FILE = BRIDGE_DIR / ".env"
ALLOWLIST_FILE = BRIDGE_DIR / "allowlist.json"
STATE_FILE = BRIDGE_DIR / "state.json"
LOG_FILE = HOME / "Library" / "Logs" / "claude-remote-bridge.log"

CLAUDE_BIN = "/opt/homebrew/bin/claude"
CLAUDE_TIMEOUT_SECONDS = 600  # max time for one prompt
MAX_PROMPT_CHARS = 4000      # cap inbound to keep CLI args sane
TELEGRAM_LONG_POLL_SECONDS = 50
TELEGRAM_API_BASE = "https://api.telegram.org"
PAIR_CODE_ALPHABET = string.ascii_lowercase.replace("l", "")  # readable
PAIR_CODE_TTL_SECONDS = 600
MAX_REPLY_CHARS = 3800       # Telegram hard limit ~4096; stay safe under

HELP_TEXT = (
    "🤖 Claude bridge commands:\n"
    "/help — this message\n"
    "/reset — start a fresh Claude session (forget prior context)\n"
    "/status — show current session id and working dir\n"
    "/diff — show recent file changes (git diff HEAD~1..HEAD)\n"
    "/log — show last 5 git commits\n"
    "/cancel — (no-op; sequential queue)\n"
    "\nAnything else is sent to Claude running in ~/claude-remote.\n"
    "Tip: use your phone's keyboard mic icon to dictate."
)

# ─── Logging ────────────────────────────────────────────────────────────────
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
log = logging.getLogger("bridge")
log.setLevel(logging.INFO)
_fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
_handler = logging.handlers.RotatingFileHandler(
    LOG_FILE, maxBytes=2_000_000, backupCount=5
)
_handler.setFormatter(_fmt)
log.addHandler(_handler)
_stream = logging.StreamHandler(sys.stdout)
_stream.setFormatter(_fmt)
log.addHandler(_stream)


# ─── State helpers ──────────────────────────────────────────────────────────
def load_env() -> dict[str, str]:
    env: dict[str, str] = {}
    if not ENV_FILE.exists():
        return env
    for raw in ENV_FILE.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text())
    except json.JSONDecodeError:
        log.exception("corrupt %s; using default", path)
        return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)


def default_allowlist() -> dict[str, Any]:
    return {
        "allowed_sender_ids": [],
        "pending_pair_codes": {},
        "policy": "pairing",
        "session_by_chat": {},
    }


# ─── Telegram API ──────────────────────────────────────────────────────────
class TelegramError(RuntimeError):
    pass


def tg_call(token: str, method: str, params: dict[str, Any] | None = None,
            timeout: int = 60) -> dict[str, Any]:
    url = f"{TELEGRAM_API_BASE}/bot{token}/{method}"
    data = urllib.parse.urlencode(params or {}).encode()
    req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode())
    except Exception as exc:  # noqa: BLE001
        raise TelegramError(f"{method} failed: {exc}") from exc
    if not payload.get("ok"):
        raise TelegramError(f"{method} not-ok: {payload}")
    return payload["result"]


def tg_send(token: str, chat_id: int, text: str) -> None:
    # Split overly-long replies into chunks at line boundaries.
    chunks: list[str] = []
    remaining = text
    while len(remaining) > MAX_REPLY_CHARS:
        cut = remaining.rfind("\n", 0, MAX_REPLY_CHARS)
        if cut == -1:
            cut = MAX_REPLY_CHARS
        chunks.append(remaining[:cut])
        remaining = remaining[cut:]
    chunks.append(remaining)
    for chunk in chunks:
        if not chunk.strip():
            continue
        tg_call(
            token,
            "sendMessage",
            {"chat_id": chat_id, "text": chunk, "disable_web_page_preview": "true"},
            timeout=30,
        )


# ─── Pairing / allowlist gating ────────────────────────────────────────────
def new_pair_code() -> str:
    return "".join(secrets.choice(PAIR_CODE_ALPHABET) for _ in range(5))


def is_pairing_command(text: str) -> tuple[str, str] | None:
    """Returns ('approve', code) or ('deny', code) or None.

    Pairing replies are sent in-band by the operator from their phone after
    they've added their own ID through `bridge_admin.py pair`. To keep the
    user-facing flow simple we do NOT do in-band approval; allowlist edits
    happen only via the local CLI tool. So this stays None.
    """
    return None


def gate_message(allowlist: dict[str, Any], sender_id: int, chat_id: int,
                 sender_name: str) -> tuple[bool, str | None]:
    """Returns (allowed, optional_reply_to_send).

    pairing policy: unknown senders get a code stored in pending_pair_codes
                    and a reply telling them to wait for operator approval.
    allowlist policy: unknown senders silently dropped (no reply).
    """
    if sender_id in allowlist["allowed_sender_ids"]:
        return True, None

    if allowlist.get("policy") != "pairing":
        log.info("dropping message from non-allowlisted sender %s (%s)",
                 sender_id, sender_name)
        return False, None

    # generate or refresh pairing code
    code = new_pair_code()
    allowlist["pending_pair_codes"][code] = {
        "sender_id": sender_id,
        "chat_id": chat_id,
        "sender_name": sender_name,
        "ts": int(time.time()),
    }
    # prune expired
    cutoff = int(time.time()) - PAIR_CODE_TTL_SECONDS
    for k in list(allowlist["pending_pair_codes"].keys()):
        if allowlist["pending_pair_codes"][k]["ts"] < cutoff:
            del allowlist["pending_pair_codes"][k]
    save_json(ALLOWLIST_FILE, allowlist)
    log.info("pairing code %s issued for sender %s (%s)",
             code, sender_id, sender_name)
    return False, (
        f"Hi {sender_name}. You aren't authorized yet. Pairing code:\n\n"
        f"    {code}\n\n"
        f"On the Mac, run:\n"
        f"    ~/claude-remote/bridge/bridge_admin.py pair {code}\n\n"
        f"This code expires in 10 minutes."
    )


# ─── Claude execution ──────────────────────────────────────────────────────
def session_for_chat(allowlist: dict[str, Any], chat_id: int) -> tuple[str, bool]:
    """Returns (uuid, is_first_use). Persists creation immediately."""
    sessions = allowlist.setdefault("session_by_chat", {})
    key = str(chat_id)
    entry = sessions.get(key)
    if entry is None or not isinstance(entry, dict):
        # migrate legacy str entries to dict
        sid = entry if isinstance(entry, str) else str(uuid.uuid4())
        sessions[key] = {"uuid": sid, "started": False}
        save_json(ALLOWLIST_FILE, allowlist)
        return sid, True
    return entry["uuid"], not entry.get("started", False)


def mark_session_started(allowlist: dict[str, Any], chat_id: int) -> None:
    sessions = allowlist.setdefault("session_by_chat", {})
    entry = sessions.get(str(chat_id))
    if isinstance(entry, dict):
        entry["started"] = True
        save_json(ALLOWLIST_FILE, allowlist)


def run_claude(prompt: str, session_id: str, first_use: bool) -> tuple[bool, str, bool]:
    """Returns (ok, output_text, session_invalid).

    session_invalid is True when claude reported the session id was unknown
    or already in use, signalling the caller should mint a new uuid.
    """
    session_flag = "--session-id" if first_use else "--resume"
    cmd = [
        CLAUDE_BIN,
        "--print",
        "--dangerously-skip-permissions",
        session_flag, session_id,
        "--permission-mode", "bypassPermissions",
        "--output-format", "text",
        prompt,
    ]
    env = os.environ.copy()
    env.setdefault("PATH", "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin")
    log.info("invoking claude (session=%s first=%s prompt=%r)",
             session_id, first_use, prompt[:120])
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            cwd=str(WORKDIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=CLAUDE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        log.error("claude timed out after %ss", CLAUDE_TIMEOUT_SECONDS)
        return False, f"⏱ claude timed out after {CLAUDE_TIMEOUT_SECONDS}s.", False
    except FileNotFoundError:
        log.exception("claude not found at %s", CLAUDE_BIN)
        return False, f"claude binary missing at {CLAUDE_BIN}", False
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip() or "(no output)"
        log.warning("claude exit %d: %s", proc.returncode, err[:400])
        invalid = (
            "No conversation found with session ID" in err
            or "already in use" in err
        )
        return False, f"claude exited {proc.returncode}:\n{err[-2000:]}", invalid
    out = (proc.stdout or "").strip()
    if not out:
        out = "(claude produced no output)"
    return True, out, False


def reset_session(allowlist: dict[str, Any], chat_id: int) -> str:
    """Create a brand-new session uuid for this chat. Returns new uuid."""
    sessions = allowlist.setdefault("session_by_chat", {})
    new_uuid = str(uuid.uuid4())
    sessions[str(chat_id)] = {"uuid": new_uuid, "started": False}
    save_json(ALLOWLIST_FILE, allowlist)
    return new_uuid


def handle_slash(allowlist: dict[str, Any], chat_id: int, text: str) -> str | None:
    """Returns reply text if message is a recognized slash command, else None."""
    cmd = text.lstrip("/").strip().split()[0].lower() if text.startswith("/") else ""
    if cmd in ("help", "start"):
        return HELP_TEXT
    if cmd == "status":
        sid, first = session_for_chat(allowlist, chat_id)
        # include latest git commit for context
        try:
            head = subprocess.check_output(  # noqa: S603
                ["/usr/bin/git", "-C", str(WORKDIR), "log",
                 "-1", "--pretty=%h %s"],
                stderr=subprocess.DEVNULL, timeout=3,
            ).decode().strip()
        except Exception:  # noqa: BLE001
            head = "(git unavailable)"
        return (f"session: {sid}\nfresh: {first}\nworkdir: {WORKDIR}\n"
                f"policy: {allowlist.get('policy')}\nhead: {head}")
    if cmd == "reset":
        new_uuid = reset_session(allowlist, chat_id)
        return f"🧹 session reset. next message starts fresh ({new_uuid})."
    if cmd == "diff":
        try:
            out = subprocess.check_output(  # noqa: S603
                ["/usr/bin/git", "-C", str(WORKDIR),
                 "diff", "--stat", "HEAD~1..HEAD"],
                stderr=subprocess.STDOUT, timeout=5,
            ).decode().strip()
            return out or "(no changes)"
        except subprocess.CalledProcessError as exc:
            return f"git diff failed: {exc.output.decode(errors='replace')[:500]}"
        except Exception as exc:  # noqa: BLE001
            return f"git diff error: {exc}"
    if cmd == "log":
        try:
            out = subprocess.check_output(  # noqa: S603
                ["/usr/bin/git", "-C", str(WORKDIR),
                 "log", "-5", "--pretty=%h %s"],
                stderr=subprocess.DEVNULL, timeout=3,
            ).decode().strip()
            return out or "(no commits)"
        except Exception as exc:  # noqa: BLE001
            return f"git log error: {exc}"
    if cmd == "cancel":
        return "requests are processed sequentially; nothing to cancel."
    return None


# ─── Update loop ───────────────────────────────────────────────────────────
_running = True


def _shutdown(signum, _frame):  # noqa: ANN001
    global _running
    log.info("signal %s received, shutting down", signum)
    _running = False


def handle_update(token: str, update: dict[str, Any]) -> None:
    msg = update.get("message") or update.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat", {})
    sender = msg.get("from", {})
    text = (msg.get("text") or "").strip()
    if not text:
        # voice/photo/etc. — acknowledge and skip
        if sender.get("id") and chat.get("id"):
            try:
                tg_send(token, chat["id"],
                        "I only handle text messages right now. Use your "
                        "phone keyboard's mic icon to dictate.")
            except TelegramError as exc:
                log.warning("ack send failed: %s", exc)
        return
    if chat.get("type") != "private":
        log.info("ignoring non-private chat %s", chat.get("id"))
        return

    sender_id = sender.get("id")
    chat_id = chat.get("id")
    sender_name = sender.get("first_name") or sender.get("username") or "friend"
    if sender_id is None or chat_id is None:
        return

    allowlist = load_json(ALLOWLIST_FILE, default_allowlist())
    allowed, reply = gate_message(allowlist, sender_id, chat_id, sender_name)
    if reply:
        try:
            tg_send(token, chat_id, reply)
        except TelegramError as exc:
            log.warning("reply send failed: %s", exc)
    if not allowed:
        return

    # cap prompt length
    if len(text) > MAX_PROMPT_CHARS:
        try:
            tg_send(token, chat_id,
                    f"❌ message too long ({len(text)} chars, max {MAX_PROMPT_CHARS}). "
                    f"Break it up.")
        except TelegramError:
            pass
        return

    # slash commands handled locally
    slash_reply = handle_slash(allowlist, chat_id, text)
    if slash_reply is not None:
        try:
            tg_send(token, chat_id, slash_reply)
        except TelegramError as exc:
            log.warning("slash reply failed: %s", exc)
        return

    session, first_use = session_for_chat(allowlist, chat_id)

    # Keep typing indicator alive while claude works (it auto-expires in ~5s).
    stop_typing = threading.Event()
    def _keep_typing():
        while not stop_typing.wait(4):
            try:
                tg_call(token, "sendChatAction",
                        {"chat_id": chat_id, "action": "typing"}, timeout=10)
            except TelegramError:
                pass
    typer = threading.Thread(target=_keep_typing, daemon=True)
    typer.start()

    try:
        ok, output, invalid = run_claude(text, session, first_use)
        # Self-heal: if session went bad, mint a fresh one and retry once
        if not ok and invalid:
            log.warning("session %s invalid; resetting and retrying", session)
            session = reset_session(allowlist, chat_id)
            ok, output, _ = run_claude(text, session, first_use=True)
            if ok:
                mark_session_started(allowlist, chat_id)
        elif ok and first_use:
            mark_session_started(allowlist, chat_id)
    finally:
        stop_typing.set()
    prefix = "" if ok else "⚠ "
    try:
        tg_send(token, chat_id, prefix + output)
    except TelegramError as exc:
        log.error("final send failed: %s", exc)


def main() -> int:
    BRIDGE_DIR.mkdir(parents=True, exist_ok=True)
    if not ALLOWLIST_FILE.exists():
        save_json(ALLOWLIST_FILE, default_allowlist())

    env = load_env()
    token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        log.error("TELEGRAM_BOT_TOKEN missing in %s — sleeping until configured",
                  ENV_FILE)
        # block here so launchd doesn't hot-loop on KeepAlive when token is
        # missing; user must launchctl unload/load after writing the token.
        while _running:
            time.sleep(60)
            env = load_env()
            token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
            if token:
                log.info("token now present, continuing")
                break
        if not token:
            return 1

    signal.signal(signal.SIGTERM, _shutdown)
    signal.signal(signal.SIGINT, _shutdown)

    try:
        me = tg_call(token, "getMe", timeout=15)
        log.info("connected as @%s (%s)", me.get("username"), me.get("id"))
    except TelegramError as exc:
        log.error("getMe failed — token bad? %s", exc)
        return 2

    state = load_json(STATE_FILE, {"update_offset": 0})
    backoff = 1.0
    while _running:
        try:
            updates = tg_call(
                token,
                "getUpdates",
                {
                    "timeout": TELEGRAM_LONG_POLL_SECONDS,
                    "offset": state["update_offset"],
                },
                timeout=TELEGRAM_LONG_POLL_SECONDS + 10,
            )
            backoff = 1.0
        except TelegramError as exc:
            log.warning("getUpdates failed: %s (backoff %.1fs)", exc, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue

        for upd in updates:
            try:
                handle_update(token, upd)
            except Exception:  # noqa: BLE001
                log.exception("handler crashed on update %s", upd.get("update_id"))
            state["update_offset"] = upd["update_id"] + 1
            save_json(STATE_FILE, state)
    log.info("clean exit")
    return 0


if __name__ == "__main__":
    sys.exit(main())
