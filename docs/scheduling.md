# Scheduling daily runs

JournalBrief has no server component: every run is a normal process that reads
`config.toml`, fetches feeds, calls the API, writes `output/summary_YYYY-MM-DD.html`
and exits. Scheduling is therefore just “start that process once a day”.

Choose one of the two approaches below — running both would simply run twice.

## Approach 1 — built-in scheduler

```bash
run.bat --schedule      # Windows
./run.sh --schedule     # macOS / Linux
```

- Reads `[schedule]` from `config.toml`:

  ```toml
  [schedule]
  time = "08:00"      # local time in [general].timezone
  days = "daily"      # daily | weekdays
  ```

- Prints the next run time, sleeps, runs, repeats until Ctrl+C.
- Must stay running: keep the window open, or start it via a shortcut at login.
- The machine must be awake; a sleeping laptop misses the slot.
- If a run fails (bad key, network), the error is written to `journalbrief.log` and the
  loop keeps going — the next day still runs.

Use this when you want the simplest setup and can leave a small window open.

## Approach 2 — operating-system scheduler (recommended)

Runs even when no terminal is open and can wake or catch up the task.

### Windows Task Scheduler

Program: `C:\Users\you\JournalBrief\.venv\Scripts\pythonw.exe`
Arguments: `journalbrief.py`
Start in: `C:\Users\you\JournalBrief`
Trigger: Daily at your chosen time
Settings: “Run task as soon as possible after a scheduled start is missed”
Conditions: “Wake the computer to run this task” (optional)

Full click-by-click steps: [install-windows.md](install-windows.md#6-run-it-daily-automatically-task-scheduler).

### macOS launchd

`~/Library/LaunchAgents/com.journalbrief.daily.plist` with `StartCalendarInterval` and the
absolute `.venv/bin/python` path. Full plist: [install-macos-linux.md](install-macos-linux.md#option-b--launchd-macos-recommended).

### Linux cron

```cron
0 8 * * * cd /home/you/JournalBrief && ./.venv/bin/python journalbrief.py >> cron.log 2>&1
```

For catch-up after downtime use `systemd` timers with `Persistent=true` or `anacron`.

## Time zones and daylight saving

`[schedule] time` is interpreted in `[general] timezone`, not the machine's zone. A
run scheduled for 08:00 in `Europe/London` stays at 08:00 local time across DST
changes. Report timestamps use the same zone, so a run at 23:30 will not produce a
report dated “tomorrow”.

## Missed runs, sleep and duplicates

- There is no catch-up logic in `--schedule`: if the machine is asleep at the slot, it
  waits for the next one. The OS scheduler's “run as soon as possible after a missed
  start” option solves that.
- Articles are recorded as processed in `journalbrief.db`, so re-running the same day does
  not duplicate papers; it regenerates the same report file with whatever is new since.
- Do not point two schedulers at the same folder simultaneously; SQLite serializes
  writes but the second run will see most articles as already processed.

## Credentials and unattended runs

- The AI key in `.env` is static: no interaction needed.
- The institutional proxy login is interactive. A scheduler cannot complete it. Run
  once by hand when `--check` reports an expired cookie, or set
  `[proxy] cookie_ttl_hours` to match how long your institution keeps sessions alive.
- Without a valid cookie, paywalled papers are skipped with a visible reason; open
  access papers are still summarized.

## Checking that it worked

1. `journalbrief.log` — one “Run finished” block per run.
2. `run.bat --stats` — run history with matched/summarized counts.
3. `output/summary_<date>.html` — the report itself, including any warning banner.
