#!/bin/sh
# Toggles the BUSY sign of a running 'matrixd run'. Run it from a keyboard
# shortcut (see README.md), which opens no window, or double-click it.
cd "$(dirname "$0")/host" || exit 1
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
exec uv run python -m matrixd busy
