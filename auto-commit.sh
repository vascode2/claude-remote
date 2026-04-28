#!/bin/zsh
cd ~/claude-remote || exit 0
[ -d .git ] || exit 0
git add -A
git diff --cached --quiet && exit 0
git commit -q -m "auto: $(date '+%Y-%m-%d %H:%M:%S')"
