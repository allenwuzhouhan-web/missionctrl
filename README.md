# MissionCtrl

Personal ops center that syncs school deadlines (ManageBac), grades (PowerSchool), and auto-categorizes screenshots using Gemini AI.

## Quick Start

```bash
# 1. Clone & setup
git clone https://github.com/allenwuzhouhan-web/missionctrl.git
cd missionctrl
bash setup.sh

# 2. Configure credentials (pick one method)
```

### Option A: Dashboard Settings (easiest)

```bash
./venv/bin/python missionctrl.py dashboard
# Open http://localhost:5000 → Settings tab
# Fill in your ManageBac/PowerSchool usernames and passwords, then hit Save
```

### Option B: Manual setup

```bash
# Copy and edit .env
cp .env.example .env
# Fill in your usernames, API keys, and URLs

# Store passwords in macOS Keychain (never stored in files)
./venv/bin/python -c "import keyring; keyring.set_password('missionctrl-managebac', 'YOUR_MB_EMAIL', 'YOUR_PASSWORD')"
./venv/bin/python -c "import keyring; keyring.set_password('missionctrl-powerschool', 'YOUR_PS_USERNAME', 'YOUR_PASSWORD')"
```

## Credentials

| Service | Username | Password | Where |
|---------|----------|----------|-------|
| ManageBac | `.env` (`MANAGEBAC_USERNAME`) | macOS Keychain | Dashboard Settings or manual |
| PowerSchool | `.env` (`POWERSCHOOL_USERNAME`) | macOS Keychain | Dashboard Settings or manual |
| Gemini AI | N/A | `.env` (`GEMINI_API_KEY`) | [Google AI Studio](https://aistudio.google.com/apikey) |
| iCal Feed | N/A | Token in URL | ManageBac > Calendar > Subscribe |

Passwords are **never** stored in files — they go straight to macOS Keychain via the `keyring` library.

## Usage

```bash
# Launch the dashboard
./venv/bin/python missionctrl.py dashboard

# Sync data
./venv/bin/python missionctrl.py calsync      # Calendar deadlines
./venv/bin/python missionctrl.py mbscraper    # ManageBac scraper
./venv/bin/python missionctrl.py gradebot     # PowerSchool grades
./venv/bin/python missionctrl.py alerts       # Generate smart alerts
./venv/bin/python missionctrl.py screensort   # Watch & sort screenshots
./venv/bin/python missionctrl.py status       # Quick overview
```

## Requirements

- macOS (uses Keychain for password storage)
- Python 3.9+
- Chromium (installed by Playwright during setup)
