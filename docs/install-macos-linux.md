# Installing JournalBrief on macOS / Linux

## 1. Install Python 3.9+

Check what you have:

```bash
python3 --version
```

If it is missing or older than 3.9:

- **macOS**: install from <https://www.python.org/downloads/macos/> or `brew install python`.
- **Debian/Ubuntu**: `sudo apt install python3 python3-venv`
- **Fedora**: `sudo dnf install python3`

## 2. Set up

```bash
cd JournalBrief
chmod +x setup.sh run.sh
./setup.sh
```

`setup.sh` creates `.venv`, installs the dependencies, copies `config.example.toml` to
`config.toml`, copies `.env.example` to `.env`, and runs the self-check.

If macOS blocks the script (“cannot be opened because it is from an unidentified
developer”), right-click → Open, or just run it with `bash setup.sh`.

## 3. Add your API key

```bash
nano .env
```

```dotenv
ANTHROPIC_AUTH_TOKEN=your-key
ANTHROPIC_BASE_URL=https://api.hku.hk/foundry/models/chat/completions
```

## 4. Configure

```bash
nano config.toml
```

Edit `[keywords]`, `[[feeds]]` and `[schedule]`. Full reference:
[configuration.md](configuration.md).

## 5. Run

```bash
./run.sh                 # one run
./run.sh --check         # validate setup
./run.sh --stats         # history
./run.sh --no-analysis   # filter only
```

Report: `output/summary_YYYY-MM-DD.html`.

Paywalled full text: the first run after the cookie expires opens a browser window.
Log in, open the article, then press Enter in the terminal. The cookie is reused until
`[proxy] cookie_ttl_hours` elapses.

## 6. Run daily

### Option A — keep it running

```bash
./run.sh --schedule
```

### Option B — launchd (macOS, recommended)

Create `~/Library/LaunchAgents/com.journalbrief.daily.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.journalbrief.daily</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/you/JournalBrief/.venv/bin/python</string>
        <string>/Users/you/JournalBrief/journalbrief.py</string>
    </array>
    <key>WorkingDirectory</key>
    <string>/Users/you/JournalBrief</string>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key><integer>8</integer>
        <key>Minute</key><integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/Users/you/JournalBrief/launchd.out.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/you/JournalBrief/launchd.err.log</string>
    <key>RunAtLoad</key>
    <false/>
</dict>
</plist>
```

Adjust the three paths, then:

```bash
launchctl load ~/Library/LaunchAgents/com.journalbrief.daily.plist
launchctl start com.journalbrief.daily     # test now
```

Note: a launchd job has no GUI session at login time, so an expired proxy cookie cannot
open a browser. Run `./run.sh` manually when `--check` reports an expired cookie.

### Option B — cron (Linux / macOS)

```bash
crontab -e
```

```cron
# JournalBrief every day at 08:00
0 8 * * * cd /home/you/JournalBrief && ./.venv/bin/python journalbrief.py >> cron.log 2>&1
```

Cron does not wake a sleeping machine. Use `anacron` or a systemd timer with
`Persistent=true` if that matters.

### systemd timer (Linux, optional)

`~/.config/systemd/user/journalbrief.service`:

```ini
[Unit]
Description=JournalBrief daily digest

[Service]
Type=oneshot
WorkingDirectory=%h/JournalBrief
ExecStart=%h/JournalBrief/.venv/bin/python %h/JournalBrief/journalbrief.py
```

`~/.config/systemd/user/journalbrief.timer`:

```ini
[Unit]
Description=Run JournalBrief at 08:00

[Timer]
OnCalendar=*-*-* 08:00:00
Persistent=true

[Install]
WantedBy=timers.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now journalbrief.timer
```

## Troubleshooting

| Problem | Solution |
|---|---|
| `ModuleNotFoundError` | Run through `.venv/bin/python` (use `./run.sh`), not the system Python |
| `Permission denied` on `.sh` | `chmod +x setup.sh run.sh` |
| Browser does not open | Install Chrome/Edge/Firefox; `--check` lists Selenium status |
| `--check`: cookie expired | Run `./run.sh` interactively and complete the login |
| launchd job silently does nothing | Check `launchd.err.log`; confirm `WorkingDirectory` and absolute paths |
| Wrong report dates | Set `[general] timezone` |
