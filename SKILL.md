---
name: ilr-monitor
description: ILR Priority Service Checker Skill. Read-only UK ILR fast-decision checker that navigates Resume -> password challenge -> Pay -> Show and edit answers -> Change service and alerts on slot/block/timeout states.
metadata: { "openclaw": { "emoji": "🇬🇧" } }
---

# ILR Priority Service Checker Skill

Use this skill to check whether UK ILR Priority/Super Priority/Fast-decision options are available.

## Safety Rules (Non-Negotiable)

- Never click submit/confirm/payment controls.
- Human must perform all final booking/payment actions.
- Never write credentials into repo files.
- Keep evidence local only.

## Required Environment

- `ILR_RESUME_PASSWORD` (for password challenge after `Resume my old application`)
- `ILR_TARGET_URL` (real resume URL; keep this in persona `.env`)
- `MONITOR_LOG_DIR` recommended: `/home/node/.openclaw/workspace/ilr-monitor/logs`

Optional:
- `WEBHOOK_URL`
- SMTP vars for email alerts

## Commands

One-shot check (default mode, immediate result):
```bash
node /app/skills/ilr-monitor/scripts/run_monitor.mjs \
  --mode once \
  --config /app/skills/ilr-monitor/config/selectors.json
```

Background monitor loop (long-running):
```bash
node /app/skills/ilr-monitor/scripts/run_monitor.mjs \
  --mode monitor \
  --config /app/skills/ilr-monitor/config/selectors.json \
  --poll-interval 60 \
  --timeout-minutes 5
```

Notification self-test:
```bash
node /app/skills/ilr-monitor/scripts/run_monitor.mjs --test-notify
```

Dry-run self-test:
```bash
node /app/skills/ilr-monitor/scripts/run_monitor.mjs --dry-run --dry-run-state slot
```

## Expected Alerts

- `monitoring_started`
- `slot_detected`
- `monitoring_timeout`
- `monitoring_blocked`
- `monitoring_error`

## Structured Result Contract

Script prints one machine-readable JSON line before exit:
- `state=slot_found` (exit `0`)
- `state=no_slot` (exit `0`)
- `state=blocked` (exit `2`)
- `state=timeout` (monitor mode only, exit `1`)
- `state=error` (exit `3`)
