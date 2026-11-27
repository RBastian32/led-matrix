#!/bin/sh
# Double-click this, or open it from a keyboard shortcut (see README.md), to
# play Snake on the LED panel. It runs in its own Terminal window.
cd "$(dirname "$0")/host" || exit 1
PATH="$PATH:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin"
exec uv run python -m matrixd snake
