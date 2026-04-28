#!/bin/zsh
# Install or uninstall all claude-remote LaunchAgents.
# Usage: install-agents.sh install | uninstall | reinstall
set -e
LA=$HOME/Library/LaunchAgents
SRC=$HOME/claude-remote/launchagents
LABELS=(com.user.claude-remote-bridge com.user.claude-remote-autocommit com.user.claude-remote-caffeinate)

cmd=${1:-install}
case $cmd in
  install)
    mkdir -p $LA
    for label in $LABELS; do
      src=$SRC/$label.plist
      dst=$LA/$label.plist
      [[ -f $src ]] || { print "missing $src"; exit 1; }
      # expand $HOME placeholders
      sed "s|__HOME__|$HOME|g" $src > $dst
      launchctl unload $dst 2>/dev/null || true
      launchctl load -w $dst
      print "loaded $label"
    done
    sleep 2
    launchctl list | grep claude-remote
    ;;
  uninstall)
    for label in $LABELS; do
      dst=$LA/$label.plist
      if [[ -f $dst ]]; then
        launchctl unload $dst 2>/dev/null || true
        rm $dst
        print "removed $label"
      fi
    done
    ;;
  reinstall)
    $0 uninstall
    $0 install
    ;;
  *)
    print "usage: $0 install|uninstall|reinstall"
    exit 1
    ;;
esac
