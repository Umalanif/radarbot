# RadarBot MVP

RadarBot is a passive freelance lead monitor. The runtime pipeline is:

`collect -> normalize -> dedupe -> score -> save -> digest`

It does not auto-DM, does not auto-apply, and does not do customer outreach.

## MVP Scope

- Collects leads from configured Telegram and web sources.
- Normalizes and deduplicates items before scoring.
- Saves leads and scan summaries into SQLite.
- Builds a Telegram digest from already-configured sendable items.

Not in MVP:

- No outbound DMs.
- No auto-apply to jobs.
- No customer outreach.
- No browser/Camoufox dependency for normal runs.

## Local Setup

Install the normal runtime dependencies:

```powershell
python -m pip install -r requirements.txt
```

Browser diagnostics are optional and not required for `sources`, `scan --dry-run`, or `scan --send`:

```powershell
python -m pip install -r requirements-optional.txt
python -m camoufox fetch
```

## Env Setup

1. Copy `.env.example` to `.env`.
2. Fill in real Telegram bot, donor session, proxy, and DB values.
3. Put the authorized Telethon files into `sessions\`.

Expected runtime files:

- `sessions\*.session`
- `sessions\*.json`

If `TELEGRAM_SESSION_PATH` or `TELEGRAM_ACCOUNT_JSON` are empty, the app autodetects matching files from `sessions\` and legacy `session\`.

## Commands

Tests:

```powershell
python -m pytest -q
```

Sources summary:

```powershell
python .\main.py sources --summary
```

Dry-run scan:

```powershell
python .\main.py scan --dry-run
```

Live digest send:

```powershell
python .\main.py scan --send
```

Status of the latest persisted scan:

```powershell
python .\main.py status
```

Cleanup preview and cleanup with vacuum:

```powershell
python .\main.py cleanup --dry-run
python .\main.py cleanup --vacuum
```

## Healthy Output

Healthy `sources --summary`:

- Command exits successfully.
- Inventory summary prints without source parsing errors.

Healthy `scan --dry-run`:

- `Scan mode: dry-run`
- `failed=0`
- `warnings=0` or only a known Reddit cooldown warning
- `Digest candidates:` may be any number
- no `Digest sent` line because nothing is sent in dry-run
- `Source errors: none`

Healthy `scan --send`:

- `Scan mode: send`
- `failed=0`
- `Digest sent: <n>`
- no `Digest error`

## Logs And Reports

Primary runtime state lives here:

- `data\radar.sqlite3` for leads and `scan_runs`
- `data\collector_runtime_state.json` for collector cooldown/runtime state
- `data\*.log` for captured operator-run stdout logs
- `data\*_report.json` for manually saved run summaries
- `data\*_digest_preview.md` for manual preview artifacts if you create them during checks

Use `python .\main.py status` to inspect the latest persisted scan result from SQLite.

## Disable A Source

Edit the relevant YAML file:

- `config\radar_sources_high_priority.yaml`
- `config\radar_sources_low_priority.yaml`

Set the source block to:

```yaml
enabled: false
```

Optionally add `disabled_reason:` or `source_status:` for operator context. Do not remove active Telegram aggregator sources unless you intend to change source inventory.

## Operational Notes

Reddit cooldown warning:

- Treat it as a soft warning if the scan otherwise completed.
- Wait until the reported `cooldown_until` time before forcing another Reddit-inclusive run.
- Do not reduce `REDDIT_SOURCE_DELAY_SECONDS` just to suppress the warning.

Telegram send error:

- Run `python .\main.py bot-check`.
- Recheck `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and proxy values in `.env`.
- If the bot is not ready, fix config and rerun `scan --dry-run` before any later `scan --send`.

Backup and cleanup:

- Back up `data\radar.sqlite3` before major deploy changes.
- Back up `sessions\*.session` and `sessions\*.json` securely outside the repo.
- Keep `.env`, sessions, DB files, logs, reports, and browser profiles out of version control.
- Use `python .\main.py cleanup --vacuum` during maintenance windows if DB size grows.

## Deploy Notes

Recommended pre-deploy sequence:

```powershell
Set-Location V:\FreelanceBot\radarbot
python -m pytest -q
python .\main.py sources --summary
python .\main.py scan --dry-run
```

Recommended scheduled dry-run on Windows Task Scheduler:

```powershell
powershell -NoProfile -Command "Set-Location 'V:\FreelanceBot\radarbot'; python .\main.py scan --dry-run *> .\data\scheduled_dry_run.log"
```

Recommended scheduled live run after a clean manual dry-run:

```powershell
powershell -NoProfile -Command "Set-Location 'V:\FreelanceBot\radarbot'; python .\main.py scan --send *> .\data\scheduled_send.log"
```

Linux cron/systemd note:

- Set `WorkingDirectory` to the repo root.
- Keep `.env` next to `main.py`; the app loads it automatically.
- Redirect stdout/stderr into `data\` or your service logger.
- Run tests manually before enabling any scheduled live send.
