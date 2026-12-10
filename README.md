<p align="left">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/journalbrief-logo-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="assets/journalbrief-logo.svg">
    <img alt="JournalBrief" src="assets/journalbrief-logo.svg" width="320">
  </picture>
</p>

# JournalBrief

**By Zoe SONG, The University of Hong Kong**

Filters scientific journal RSS feeds by the keywords you choose, then builds a daily
HTML digest where every matching paper gets an AI summary, its key findings and its
limitations — plus the paper's main figure when available.

You do **not** edit any Python code. Two text files control everything:

| File | What you change there |
|---|---|
| `config.toml` | keywords, feed list, AI options, proxy/login, cookie lifetime, schedule, paths |
| `.env` | your API key and API endpoint |

---

## Quick start (Windows)

1. **Install Python 3.9 or newer** from <https://www.python.org/downloads/>.
   During installation tick **“Add python.exe to PATH”**.
2. **Unzip this folder** somewhere you can write to, e.g. `C:\Users\you\JournalBrief`.
3. **Double-click `setup.bat`** once. It creates `.venv`, installs the dependencies,
   and copies `config.example.toml` → `config.toml` and `.env.example` → `.env`.
4. **Edit `.env`** in Notepad and replace `your-api-key-here` with your key. If you
   use a different API provider, see [AI provider and model](#3-ai-provider-and-model).
5. **Edit `config.toml`** if you want different keywords, journals or a different
   run time. Every option has a comment above it.
6. **Double-click `run.bat`.** The report is written to `output\summary_YYYY-MM-DD.html`
   (double-click it to open).

## Quick start (macOS / Linux)

Open Terminal and go to the extracted JournalBrief folder. This example assumes you
extracted it into Downloads.

```bash
cd ~/Downloads/JournalBrief
./setup.sh          # creates .venv, installs deps, creates config.toml + .env
nano .env           # add your API key
nano config.toml    # optional: keywords, feeds, schedule
./run.sh            # one run
```

If Terminal reports **Permission denied** for `setup.sh`, run
`chmod +x setup.sh && ./setup.sh` from that folder.

---

## The three things most people change

### 1. Keywords — `config.toml`

```toml
[keywords]
terms = ["influenza", "phylogenetics", "virus evolution", "parainfluenza"]
```

An article is included when **any** term appears (case-insensitive) in its title or
summary. Multi-word phrases are fine. Add or delete lines freely.

### 2. Journals — `config.toml`

```toml
[[feeds]]
name = "The Lancet Infectious Diseases"
url  = "https://www.thelancet.com/rssfeed/laninf_current.xml"
```

Copy an existing block, change the two values. Comment out a feed with `#` to pause
it. The feed URL must be an RSS/Atom address (look for the orange feed icon on the
journal site).

### 3. AI provider and model

If you need an HKU subscription key, open the [HKU API setup guide](docs/hku-api-setup.html) in your browser.

- **Switching models on the same endpoint?** In `config.toml`, find the existing
  `[analysis]` section and change `model` to the exact model ID or deployment
  name your provider gives you.
- **Switching providers or gateways?** In `.env`, set `ANTHROPIC_BASE_URL` to your
  provider's API address and `ANTHROPIC_AUTH_TOKEN` to a key valid for that endpoint.
  Set `model` in `config.toml` to a model available on that endpoint.

The shipped HKU example uses these settings in `config.toml` and `.env`,
respectively.

```toml
[analysis]
model = "DeepSeek-V4.1-Flash-1017"
```

```dotenv
ANTHROPIC_AUTH_TOKEN=your-api-key-here
ANTHROPIC_BASE_URL=https://api.hku.hk/foundry/models/chat/completions
```

| API type | What to enter in `ANTHROPIC_BASE_URL` |
|---|---|
| OpenAI-style gateway that accepts the `api-key` header | The complete URL ending in `/chat/completions`. |
| Anthropic-style API | The service base URL, such as `https://api.anthropic.com`. JournalBrief appends `/v1/messages`. |

Save both files and restart any running JournalBrief scheduler. Run `run.bat --check`
on Windows or `./run.sh --check` on macOS/Linux to confirm the selected model and
endpoint. To test an actual API request, run with `--analyze-only` followed by an
accessible paper URL.

---

## Running it every day

### Option A — Run manually

After the one-time setup, repeat these steps each day you want a report.

- **Windows** Open the extracted JournalBrief folder in File Explorer and
  double-click `run.bat`.
- **macOS / Linux** Open Terminal and run the commands below. If you extracted
  JournalBrief elsewhere, use that folder's path in the `cd` command.

```bash
cd ~/Downloads/JournalBrief
./run.sh
```

Open `output/summary_YYYY-MM-DD.html` in the JournalBrief folder when the run finishes.

### Option B — Run on a schedule

For automatic daily runs, see the [scheduling guide](docs/scheduling.md) for the
built-in scheduler, Windows Task Scheduler, macOS launchd, and Linux cron.

---

## Validating your setup

```bash
run.bat --check           # Windows
./run.sh --check          # macOS / Linux
```

Checks Python version, installed packages, config syntax, API key, login-cookie age
against its TTL, and that output/database/log locations are writable. It also tells
you which problems will prevent AI summaries.

Other useful commands:

```bash
./run.sh --list-feeds          # show the configured journals
./run.sh --stats               # run history, including how many papers were summarized
./run.sh --no-analysis         # filter only, no API calls / no cost
./run.sh --max-analyses 5      # summarize at most 5 papers this run
./run.sh --analyze-only URL    # summarize a single paper by URL
./run.sh --redo                # re-fetch all feeds and regenerate today's report
```

`--redo` rechecks articles after you change keywords or feeds. Saved AI summaries
can be reused, so model changes apply to new AI requests.

---

## What the report contains

- Run summary: matched articles, feeds OK, articles scanned, generation time/zone.
- Feed status panel: every feed and how many articles it contributed (failures shown).
- A warning banner if AI summaries were expected but not produced, with the reason.
- Per paper: title, date, matched keywords, feed abstract, then
  **Summary**, **Key findings**, **Limitations**, **Possible improvements**,
  quality/evidence/confidence badges, and up to `max_figures` figures.

Reports are written to `output/summary_YYYY-MM-DD.html` and overwritten if you run
twice on the same day.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| Banner: *AI summaries are disabled* | `.env` still has the placeholder or no key, or `[analysis] enabled = false` |
| Banner: *HTTP 400 / 401 / 429* | Key rejected or out of quota — the provider's message is shown in the banner |
| *Login cookie expired* in `--check` | Run once interactively; a browser opens for the institutional login |
| *Could not fetch full text* | No institutional access for that publisher, or the proxy suffix is wrong |
| *ScienceDirect returned HTTP 429* | Wait for the retry delay shown in the report, then run with `--redo` to retry papers from that run |
| `run.bat` window flashes and closes | Open `cmd.exe` in the folder and run `run.bat` to read the error |
| Feeds show `0 articles` but OK | The publisher's feed is malformed; the feed is reported but no entries parsed |
| Wrong dates in the report | Set `[general] timezone` to your zone |
| Feeds show `FAILED (404/403)` | The publisher refused the feed address; open the URL in a browser and update `[[feeds]]` if it moved |

Logs: `journalbrief.log`. Full option reference: [docs/configuration.md](docs/configuration.md).

---

## Requirements

- Python **3.9+** (3.11+ recommended; 3.12/3.13/3.14 work).
- Internet access for feeds and the AI API.
- Chrome, Edge or Firefox only if you need paywalled full text (Selenium drives it once
  per cookie lifetime).
- An API key with available quota (Anthropic-compatible or OpenAI-compatible gateway).

## Folder layout

```
JournalBrief/
├── config.toml            # YOUR settings (created by setup, git-ignored)
├── .env                   # YOUR API key (created by setup, git-ignored)
├── config.example.toml    # template with every option documented
├── .env.example           # template for the key
├── setup.bat / setup.sh   # one-time installer
├── run.bat   / run.sh     # daily launcher
├── journalbrief.py           # entry point (no need to edit)
├── settings.py            # reads/validates the two config files
├── paper_access.py        # proxy + full-text + figures
├── summarizer.py          # AI request/response handling
├── output/                # generated HTML reports
├── journalbrief.db           # remembers already-seen articles
├── journalbrief.log          # run log
├── assets/                # app icon and logo files (SVG, PNG, ICO)
└── docs/                  # configuration, install and scheduling guides
```

## Build the distribution ZIP

Run `python3 build_dist.py` from this folder. The ZIP in `dist/` uses the same
version as `./run.sh --version` and includes the setup scripts, configuration
templates, guides, and tests.

## Documentation

- [Configuration reference](docs/configuration.md) — every option, default and example.
- [Windows installation](docs/install-windows.md) — screenshots-level steps, Task Scheduler.
- [macOS / Linux installation](docs/install-macos-linux.md) — launchd and cron recipes.
- [Scheduling](docs/scheduling.md) — built-in scheduler vs. OS scheduler.
