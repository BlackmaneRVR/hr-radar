#!/bin/bash
# One-time setup on the Mac.
#   ./setup_mac.sh               dashboard + form prefill (results come from GitHub)
#   ./setup_mac.sh --standalone  also harvest on this Mac every hour (no GitHub needed)
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null; then
  echo "Python 3 is missing. Run:  xcode-select --install   then run this script again."
  exit 1
fi

python3 -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt playwright
./.venv/bin/python -m playwright install chromium

cat > radar <<'EOF'
#!/bin/bash
# Double-click or run ./radar to open the dashboard.
cd "$(dirname "$0")" && exec ./.venv/bin/python -m jobradar serve
EOF
chmod +x radar

if [[ "${1:-}" == "--standalone" ]]; then
  mkdir -p logs ~/Library/LaunchAgents
  PLIST=~/Library/LaunchAgents/com.jobradar.harvest.plist
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.jobradar.harvest</string>
  <key>WorkingDirectory</key><string>$PWD</string>
  <key>ProgramArguments</key><array>
    <string>/bin/bash</string><string>-lc</string>
    <string>source ./.env 2>/dev/null; ./.venv/bin/python -m jobradar run</string>
  </array>
  <key>StartInterval</key><integer>3600</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$PWD/logs/harvest.log</string>
  <key>StandardErrorPath</key><string>$PWD/logs/harvest.log</string>
</dict></plist>
EOF
  launchctl unload "$PLIST" 2>/dev/null || true
  launchctl load "$PLIST"
  [[ -f .env ]] || printf 'export SMTP_USER=""\nexport SMTP_PASSWORD=""\nexport GEMINI_API_KEY=""\n' > .env
  echo "Standalone harvesting every hour while the Mac is awake. Put email/Gemini keys in .env"
fi

echo
echo "Done. Open the dashboard with:  ./radar"
