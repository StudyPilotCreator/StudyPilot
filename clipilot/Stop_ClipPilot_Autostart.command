#!/bin/bash
set -euo pipefail
LABEL="app.clippilot.localserver"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
rm -f "$PLIST"
echo "ClipPilot Autostart wurde entfernt und gestoppt."
