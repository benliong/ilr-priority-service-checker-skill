# ILR Priority Service Checker Skill

Read-only skill to check whether UK ILR fast-decision options are available.

The monitor flow is:
1. Open resume URL
2. Resume old application
3. Pass password challenge
4. Go to `Pay`
5. Open `Show and edit answers`
6. Click `Change service`
7. Detect availability indicators (`Priority`, `Super Priority`, `Fast decision`, `£500`)

## Safety Guarantees

- Read-only navigation only. No payment submission and no final booking action.
- Human remains the final decision-maker for any booking/payment step.
- Secrets are read from environment variables, never hardcoded in scripts.

## Runtime Model

- `run_monitor.mjs` is the primary runner.
- Preferred automation pattern: run in `--mode once` from OpenClaw Cron on a schedule.
- Do not use long shell loops as the default production scheduler.

## Requirements

- Node.js 20+
- `playwright-core`
- Chromium available at:
  - `PLAYWRIGHT_CHROMIUM_PATH`, or
  - `/ms-playwright/chromium-1208/chrome-linux/chrome` in containerized runtime

## Environment Variables

Required:
- `ILR_RESUME_PASSWORD`
- `ILR_TARGET_URL` (real resume URL; keep in persona `.env`)

Recommended:
- `MONITOR_LOG_DIR` (example: `/home/node/.openclaw/workspace/ilr-monitor/logs`)

Optional notifications:
- `WEBHOOK_URL`
- `ALERT_EMAIL_TO`
- `ALERT_EMAIL_FROM`
- `SMTP_HOST`
- `SMTP_PORT`
- `SMTP_USER`
- `SMTP_PASS`
- `SMTP_TLS`

Optional behavior:
- `MONITOR_POLL_INTERVAL_SECONDS`
- `MONITOR_TIMEOUT_MINUTES`
- `MONITOR_TIMEZONE`
- `PLAYWRIGHT_CHROMIUM_PATH`
- `PLAYWRIGHT_STORAGE_STATE_PATH`

## Configuration

- Copy `config/selectors.example.json` to a local working config.
- Keep `target_url` as placeholder in tracked config.
- Set real URL via `ILR_TARGET_URL` in environment.
- Keep your real config private if it contains personal application URLs.

## Usage

One-shot (recommended for cron orchestration):

```bash
node scripts/run_monitor.mjs \
  --mode once \
  --config config/selectors.json
```

Long-running monitor loop (manual debugging only):

```bash
node scripts/run_monitor.mjs \
  --mode monitor \
  --config config/selectors.json \
  --poll-interval 60 \
  --timeout-minutes 5
```

Debug with visible browser:

```bash
node scripts/run_monitor.mjs --mode once --config config/selectors.json --show-browser
```

## OpenClaw Cron Pattern (Recommended)

Use OpenClaw Cron to run the one-shot checker every minute and handle dedupe + alert delivery in the cron task prompt:

- Persist previous state in a runtime file
- Alert only on transition `not slot_found -> slot_found`
- Delivery order:
  - Primary: WhatsApp
  - Fallback: Telegram (or another channel) only if primary fails

This keeps the monitor responsive and avoids blocking a long-running interactive agent turn.

## Output Contract

Each run prints one final JSON line with `state`:
- `slot_found` (exit `0`)
- `no_slot` (exit `0`)
- `blocked` (exit `2`)
- `timeout` (monitor mode only, exit `1`)
- `error` (exit `3`)

## Evidence and Logs

By default: `logs/` under this skill folder, or `MONITOR_LOG_DIR` if set.

Per run:
- `monitor_<runid>.log`
- `evidence/<runid>/*.png`
- `evidence/<runid>/*.html`

## Quick Tests

```bash
node scripts/run_monitor.mjs --test-notify
node scripts/run_monitor.mjs --dry-run --dry-run-state slot
node scripts/run_monitor.mjs --dry-run --dry-run-state blocked
node scripts/run_monitor.mjs --dry-run --dry-run-state timeout
```
