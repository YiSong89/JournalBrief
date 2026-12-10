# Configuration reference

JournalBrief reads two files from its own folder:

- **`config.toml`** — behaviour and content (this page).
- **`.env`** — secrets only (API key, endpoint).

`config.toml` is created by `setup.bat` / `setup.sh` from `config.example.toml`.
Both are plain UTF-8 text; Notepad, TextEdit, VS Code or `nano` are all fine.

After editing, run `run.bat --check` (or `./run.sh --check`) to catch typos before a
scheduled run. Unknown options are reported as warnings, and invalid values stop the
run with a message naming the key.

Paths (`output_dir`, `database`, `log_file`, `cookie_file`) may be relative — they are
then resolved against the JournalBrief folder, **not** the folder you launched from.

---

## `[general]`

| Key | Default | Meaning |
|---|---|---|
| `timezone` | `"Asia/Singapore"` | Time zone for report timestamps, log lines and the daily schedule. Any IANA name: `Europe/London`, `America/New_York`, `Australia/Sydney`, `UTC`. |
| `output_dir` | `"output"` | Folder for `summary_YYYY-MM-DD.html`. |
| `database` | `"journalbrief.db"` | SQLite file that remembers processed articles and run history. |
| `log_file` | `"journalbrief.log"` | Append-only run log. |
| `log_level` | `"INFO"` | `DEBUG`, `INFO`, `WARNING`, `ERROR`. Use `DEBUG` when diagnosing. |

> On Windows, write absolute paths with forward slashes (`C:/Users/me/reports`) or a
> TOML literal string (`'C:\Users\me\reports'`). Backslashes inside normal quotes are
> escape characters.

## `[keywords]`

| Key | Default | Meaning |
|---|---|---|
| `terms` | 6 virology terms | Case-insensitive list. An article matches when **any** term appears in its title or summary. |

```toml
[keywords]
terms = ["influenza", "avian flu", "H5N1"]
```

## `[network]`

| Key | Default | Meaning |
|---|---|---|
| `request_timeout` | `30` | Seconds to wait for a feed or paper page. Slow feeds may need 60. |
| `delay_between_feeds` | `1.0` | Seconds between feeds (be polite; avoids rate limits). |
| `user_agent` | `"JournalBrief/2.0"` | Identification sent to publishers. |

## `[analysis]`

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | `false` = filter only, no AI calls, no cost. The report then says summaries are disabled. |
| `model` | `"DeepSeek-V4.1-Flash-1017"` | Model name your provider expects. For the HKU gateway use the exact deployment name, e.g. `DeepSeek-V4.1-Flash-1017`. |
| `max_per_run` | `20` | Cost cap: maximum papers summarized per run. Extra matches still appear, with a “limit reached” note. |
| `delay_seconds` | `2.0` | Pause between AI requests. |
| `max_content_chars` | `30000` | Paper text sent to the model. Larger = richer summary, higher cost. |
| `max_tokens` | `2000` | Maximum length of the model's reply. |
| `timeout` | `120` | Seconds to wait for the AI API. |
| `include_figures` | `true` | Include figure images in the report. |
| `max_figures` | `2` | Figures per paper (`0` disables). |

## `[proxy]`

Institutional access to paywalled full text. Set `enabled = false` if you only need
open-access papers (medRxiv, PLOS, PMC, …); summarization still works for those.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Use the proxy and open a browser for login when needed. |
| `browser` | `"chrome"` | `chrome`, `edge` or `firefox`. Edge is preinstalled on most Windows PCs. |
| `ezproxy_suffix` | `".eproxy.lib.hku.hk"` | Your institution's EZproxy domain suffix. URL rewriting maps `www.nature.com` → `www-nature-com` + suffix. |
| `libkey_library_id` | `"852"` | libkey.io library ID used as a fallback route. |
| `login_test_url` | a Nature article | Page opened during login; any full-text article URL from a paywalled journal works. |
| `cookie_file` | `".hku_cookies.pkl"` | Where the login cookie is cached. |
| `cookie_ttl_hours` | `24` | **How long a saved login stays valid.** `0.5` = half a day, `72` = three days, `168` = one week. The size depends on how long your institution's session lasts. |
| `driver_path` | `""` | Optional path to `chromedriver`/`msedgedriver` when automatic download is blocked by a firewall. |
| `no_proxy_domains` | `[]` | Extra open-access domains that should never be proxied. |
| `publisher_domains` | `[]` | Extra domains that should be proxied (beyond the built-in publisher list). |

Login is interactive: the first run after the cookie expires opens a browser. For
unattended runs, complete one interactive run beforehand so the cookie is cached for
`cookie_ttl_hours`.

## `[schedule]`

Used by `--schedule`.

| Key | Default | Meaning |
|---|---|---|
| `time` | `"08:00"` | 24-hour local time in `[general].timezone`. |
| `days` | `"daily"` | `daily` or `weekdays` (skips Saturday/Sunday). |

## `[[feeds]]`

One block per journal:

```toml
[[feeds]]
name = "Science Magazine"
url  = "https://www.science.org/action/showFeed?type=etoc&feed=rss&jc=science"
```

| Key | Meaning |
|---|---|
| `name` | Shown in the report and `--list-feeds`. |
| `url` | RSS/Atom feed address (must start with `http://` or `https://`). |

Add a feed by copying a block; remove one by deleting it or commenting it with `#`.
Duplicate names are allowed; duplicate URLs simply fetch twice.

---

## `.env`

| Variable | Required | Meaning |
|---|---|---|
| `ANTHROPIC_AUTH_TOKEN` | for AI summaries | Your API key. Template values such as `your-api-key-here` are treated as “not configured”. |
| `ANTHROPIC_BASE_URL` | recommended | Endpoint. Ends in `/chat/completions` → OpenAI-style request; anything else → Anthropic `/v1/messages`. |

The client chooses the protocol from the URL:

| `ANTHROPIC_BASE_URL` | Request sent | Auth header |
|---|---|---|
| `.../chat/completions` | `POST <url>` with `{model, messages, max_tokens}` | `api-key` |
| `https://api.anthropic.com` | `POST <url>/v1/messages` | `x-api-key` |

Keep `.env` private — it is listed in `.gitignore`.

---

## Recipes

### Change the topic entirely

```toml
[keywords]
terms = ["tuberculosis", "drug resistance", "M. tuberculosis"]
```

### Add an open-access feed, skip paywalled login

```toml
[proxy]
enabled = false

[[feeds]]
name = "PLOS ONE"
url = "https://journals.plos.org/plosone/feed/atom"
```

### Use a different institution's proxy

```toml
[proxy]
ezproxy_suffix = ".ezproxy.your-university.edu"
login_test_url = "https://www.sciencedirect.com/science/article/pii/..."
libkey_library_id = "1234"
```

### Longer login lifetime

```toml
[proxy]
cookie_ttl_hours = 72
```

### Nightly runs on weekdays only

```toml
[schedule]
time = "23:30"
days = "weekdays"
```
