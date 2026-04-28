#!/bin/zsh
# Start claude inside a fresh detached tmux session.
# IMPORTANT: do NOT pipe Claude's stdout — it needs a TTY or it falls into
# --print mode and exits. Use tmux pipe-pane for logging instead.
export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
LOG=$HOME/Library/Logs/claude-remote-tui.log

/opt/homebrew/bin/tmux kill-session -t claude-remote 2>/dev/null || true
cd $HOME/claude-remote

/opt/homebrew/bin/tmux new-session -d -s claude-remote \
  "/opt/homebrew/bin/claude --channels plugin:telegram@claude-plugins-official --dangerously-skip-permissions"

# attach pipe-pane to capture all pane output to a log file (rotated by tmux on each restart)
/opt/homebrew/bin/tmux pipe-pane -t claude-remote:0 "cat >> $LOG"

# Block: when claude exits, tmux session ends. Wait so launchd sees this script
# as long-running and KeepAlive only restarts on actual exit.
while /opt/homebrew/bin/tmux has-session -t claude-remote 2>/dev/null; do sleep 5; done
echo "tmux session ended at $(date)" >> $LOG
