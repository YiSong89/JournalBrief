# Installing JournalBrief on Windows

Tested layout: Windows 10/11, Python from python.org, project in a short path such as
`C:\JournalBrief` (avoid OneDrive-synced folders — file locks can break SQLite and the
virtualenv — and deep paths, which can exceed Windows' 260-character limit).

## 1. Install Python

1. Download Python 3.11 or newer from <https://www.python.org/downloads/windows/>.
2. Run the installer and **tick “Add python.exe to PATH”** on the first screen.
3. Verify in a new Command Prompt:

```bat
python --version
```

If that fails, reinstall and make sure the PATH option is ticked.

## 2. Unzip and run setup

1. Unzip the project to `C:\Users\you\JournalBrief`.
2. Double-click **`setup.bat`**.

It will:

- create `.venv\` (a private Python environment for this folder),
- install the dependencies,
- create `config.toml` from `config.example.toml`,
- create `.env` from `.env.example`,
- run a self-check.

The window stays open at the end. If the self-check shows `FAIL` items, fix those
before continuing.

## 3. Add your API key

Open `.env` in Notepad and replace the placeholder:

```dotenv
ANTHROPIC_AUTH_TOKEN=paste-your-key-here
ANTHROPIC_BASE_URL=https://api.hku.hk/foundry/models/chat/completions
```

Save, then open a Command Prompt in the project folder and run `run.bat --check`,
confirming the line:

```
[OK  ] API key      abcd...yz -> openai endpoint (...)
```

## 4. Configure what you want

Open `config.toml` in Notepad. The three most common edits:

- `[keywords] terms = [...]` — your topics.
- `[[feeds]]` blocks — journals to watch.
- `[schedule] time = "08:00"` — when the daily run should happen.

See [configuration.md](configuration.md) for every option.

## 5. Run it

Double-click **`run.bat`**. When it finishes, open:

```
output\summary_YYYY-MM-DD.html
```

If you need full text from paywalled journals, the first run opens a browser window:
log in with your institutional account, open the article, then press Enter in the
console. The login is cached for `[proxy] cookie_ttl_hours` (default 24 hours), so the
next daily run needs no interaction.

## 6. Run it daily automatically (Task Scheduler)

1. Press `Win`, type **Task Scheduler**, open it.
2. Right pane → **Create Task…** (not “Create Basic Task”).
3. **General** tab:
   - Name: `JournalBrief daily`
   - Select **Run whether user is logged on or not**.
4. **Triggers** tab → **New…**:
   - Daily, start at `08:00` (match `[schedule] time` in `config.toml`).
5. **Actions** tab → **New…**:
   - Action: *Start a program*
   - Program/script: `C:\Users\you\JournalBrief\.venv\Scripts\pythonw.exe`
   - Add arguments: `journalbrief.py`
   - Start in: `C:\Users\you\JournalBrief`
6. **Conditions** tab:
   - Tick **Wake the computer to run this task** if the PC may be asleep.
   - Untick “Start the task only if the computer is on AC power” for laptops.
7. **Settings** tab:
   - Tick **Run task as soon as possible after a scheduled start is missed**.

Save and enter your Windows password when prompted.

> `pythonw.exe` runs without a console window. That also means an expired login cannot
> ask you to log in: the run will summarize open-access papers only and record
> “institutional login not completed” in the report. Run `run.bat` once interactively
> to refresh the cookie.

### Verify the scheduled task

In Task Scheduler, select the task → **Run**. After a minute, check:

- `journalbrief.log` (next to `journalbrief.py`) — should show a fresh run;
- `output\summary_<today>.html` — should exist.

## Alternative: keep a scheduler window open

Instead of Task Scheduler, run:

```bat
run.bat --schedule
```

It stays open and runs once per day at `[schedule] time` until you press Ctrl+C.
Simplest to set up, but the window (and PC) must stay on.

## Troubleshooting

| Problem | Solution |
|---|---|
| `'python' is not recognized` | Python not on PATH; reinstall with the PATH option, open a new Command Prompt |
| `setup.bat` fails at pip install | Check internet/proxy; corporate proxies need `python -m pip config set global.proxy http://proxy:8080` |
| `run.bat` window closes instantly | Run it from `cmd.exe` to read the error, or add `pause` — it should already pause on errors |
| SmartScreen / antivirus warning | Allow the folder; the tool only makes HTTP requests |
| Scheduled task runs but no report | Check `Start in` is the project folder and that `pythonw.exe` path exists |
| Browser does not open for login | Install Chrome/Edge, or set `[proxy] browser = "firefox"`; check `driver_path` if a firewall blocks driver downloads |
| `--check` says cookie expired | Run `run.bat` once and complete the browser login |
| Report dates are wrong | Set `[general] timezone` to your zone |

## Uninstall

Delete the folder. Nothing is installed system-wide; `.venv` lives inside it. If you
created a Task Scheduler entry, delete it there.
