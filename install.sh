#!/usr/bin/env bash
# Install daily-tools.
#   ./install.sh                  install v / clipd / dlsort / tokend + start clipd and tokend at login
#   ./install.sh --enable-sorter  also run dlsort every 5 minutes
#   ./install.sh --disable-sorter stop the sorter agent
#   ./install.sh --uninstall      remove agents and the CLI tools
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
AGENTS="$HOME/Library/LaunchAgents"
LOGS="$HOME/Library/Logs/daily-tools"
BIN="$HOME/.local/bin"
UID_=$(id -u)
CLIPD=local.daily-tools.clipd
SORTER=local.daily-tools.dlsort
TOKEND=local.daily-tools.tokend

unload() { launchctl bootout "gui/$UID_/$1" 2>/dev/null || true; rm -f "$AGENTS/$1.plist"; }

load_agent() { # label, plist-body
  mkdir -p "$AGENTS" "$LOGS"
  launchctl bootout "gui/$UID_/$1" 2>/dev/null || true
  # bootout returns before the service is fully gone; bootstrapping too early fails with error 5
  for _ in $(seq 50); do launchctl print "gui/$UID_/$1" >/dev/null 2>&1 || break; sleep 0.1; done
  printf '%s\n' "$2" > "$AGENTS/$1.plist"
  launchctl bootstrap "gui/$UID_" "$AGENTS/$1.plist"
  echo "loaded $1"
}

plist() { # label, extra-keys-xml, program args...
  local label=$1 extra=$2; shift 2
  local args=""
  for a in "$@"; do args+="<string>$a</string>"; done
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array>$args</array>
  <key>StandardOutPath</key><string>$LOGS/$label.log</string>
  <key>StandardErrorPath</key><string>$LOGS/$label.log</string>
  $extra
</dict></plist>
EOF
}

case "${1:-}" in
  --uninstall)
    unload "$CLIPD"; unload "$SORTER"; unload "$TOKEND"
    uv tool uninstall daily-tools || true
    echo "uninstalled (config and data kept in ~/.config/daily-tools and ~/.local/share/daily-tools)"
    exit 0 ;;
  --disable-sorter)
    unload "$SORTER"; echo "sorter disabled"; exit 0 ;;
esac

uv tool install --quiet --python 3.12 --editable --force "$HERE"
echo "installed: $(cd "$BIN" && ls v clipd dlsort tokend | tr '\n' ' ')"

load_agent "$CLIPD" "$(plist "$CLIPD" \
  '<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>LimitLoadToSessionType</key><string>Aqua</string><key>ProcessType</key><string>Interactive</string>' \
  "$BIN/clipd")"

load_agent "$TOKEND" "$(plist "$TOKEND" \
  '<key>RunAtLoad</key><true/><key>KeepAlive</key><true/><key>LimitLoadToSessionType</key><string>Aqua</string><key>ProcessType</key><string>Interactive</string>' \
  "$BIN/tokend")"

if [[ "${1:-}" == "--enable-sorter" ]]; then
  load_agent "$SORTER" "$(plist "$SORTER" \
    '<key>RunAtLoad</key><true/><key>StartInterval</key><integer>300</integer><key>ProcessType</key><string>Background</string>' \
    "$BIN/dlsort")"
fi
