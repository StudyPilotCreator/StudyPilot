#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/uvicorn ]; then
  echo "Bitte ClipPilot zuerst mit Install_ClipPilot.command installieren."
  exit 1
fi
python3 - <<'PY'
import os, plistlib, subprocess
home = os.path.expanduser("~")
project = os.path.abspath(os.getcwd())
label = "app.clippilot.localserver"
plist_path = os.path.join(home, "Library", "LaunchAgents", label + ".plist")
log_dir = os.path.join(home, ".clippilot")
os.makedirs(os.path.dirname(plist_path), exist_ok=True)
os.makedirs(log_dir, exist_ok=True)
try:
    subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}", plist_path], check=False, capture_output=True)
except Exception:
    pass
plist = {
    "Label": label,
    "ProgramArguments": [os.path.join(project, ".venv", "bin", "uvicorn"), "server:app", "--host", "0.0.0.0", "--port", "8765"],
    "WorkingDirectory": project,
    "RunAtLoad": True,
    "KeepAlive": True,
    "ThrottleInterval": 10,
    "StandardOutPath": os.path.join(log_dir, "server.log"),
    "StandardErrorPath": os.path.join(log_dir, "server-error.log"),
    "EnvironmentVariables": {"PATH": "/opt/homebrew/bin:/opt/homebrew/sbin:/usr/bin:/bin:/usr/sbin:/sbin"},
}
with open(plist_path, "wb") as f:
    plistlib.dump(plist, f)
subprocess.run(["launchctl", "bootstrap", f"gui/{os.getuid()}", plist_path], check=True)
print("ClipPilot Autostart installiert und gestartet.")
print("Web: http://127.0.0.1:8765")
print("Logs: ~/.clippilot/server.log")
print("Zum Entfernen: Stop_ClipPilot_Autostart.command")
PY
