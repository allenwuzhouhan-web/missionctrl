#!/bin/bash
set -e

echo "=== MissionCtrl Setup ==="

cd "$(dirname "$0")"

# Create virtual environment
if [ ! -d "venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv venv
fi

echo "Installing dependencies..."
./venv/bin/pip install -q -r requirements.txt

echo "Installing Playwright Chromium..."
./venv/bin/playwright install chromium 2>/dev/null || echo "  (run './venv/bin/playwright install chromium' manually if this failed)"

# Create data directories
echo "Creating directories..."
mkdir -p ~/.missionctrl/logs
mkdir -p ~/Screenshots/{School,Code,Gaming,Maker,Chat,Research,Unsorted}

# Set up .env if it doesn't exist
if [ ! -f ".env" ]; then
    echo ""
    read -p "Enter your GEMINI_API_KEY: " api_key
    read -p "Enter your ManageBac iCal URL (or press Enter to skip): " ical_url
    read -p "Enter your PowerSchool URL (e.g. https://ps.school.com, or press Enter to skip): " ps_url
    read -p "Enter your PowerSchool username (or press Enter to skip): " ps_user

    cat > .env <<ENVEOF
GEMINI_API_KEY=$api_key
ICAL_URL=$ical_url
POWERSCHOOL_URL=$ps_url
POWERSCHOOL_USERNAME=$ps_user
ENVEOF
    echo ".env created"

    if [ -n "$ps_user" ]; then
        echo ""
        echo "Store your PowerSchool password in macOS Keychain:"
        echo "  ./venv/bin/python -c \"import keyring; keyring.set_password('missionctrl-powerschool', '$ps_user', 'YOUR_PASSWORD')\""
    fi

    echo ""
    echo "You can also configure credentials from the Dashboard Settings tab."
else
    echo ".env already exists"
fi

# Initialize database
echo "Initializing database..."
./venv/bin/python -c "from db import init_db; init_db()"

echo ""
echo "=== Setup complete! ==="
echo ""
echo "Commands:"
echo "  ./venv/bin/python missionctrl.py screensort  — Watch & sort screenshots"
echo "  ./venv/bin/python missionctrl.py calsync     — Sync calendar deadlines"
echo "  ./venv/bin/python missionctrl.py gradebot    — Scrape PowerSchool grades"
echo "  ./venv/bin/python missionctrl.py alerts      — Generate smart alerts"
echo "  ./venv/bin/python missionctrl.py status      — Quick overview"
