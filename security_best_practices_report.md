# ILR Monitor Security Audit

Date: 2026-02-26
Scope: `custom-skills/ilr-monitor`

## Executive Summary

The skill is generally structured with a safe intent (read-only flow, env-based secrets), but there are publish-time data exposure risks and one runtime hardening gap. The most urgent issue is a real personal application URL committed in `config/selectors.json`.

## Findings

### Critical

1. Real personal application identifier committed in default config
Impact: public disclosure of a live application URL/identifier can expose personal workflow context and may enable targeted abuse.

- Evidence: [`config/selectors.json:2`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/config/selectors.json:2)
- Details: `target_url` includes a concrete application UUID rather than a placeholder.
- Recommendation:
  - Replace with placeholder (for example `REPLACE_ME`) in tracked defaults.
  - Keep real target URL in untracked local config.
  - Treat this as exposed and rotate/recreate application link if possible.

### High

2. Browser sandbox explicitly disabled
Impact: if a browser exploit is triggered by a malicious page, disabled sandboxing reduces containment.

- Evidence: [`scripts/run_monitor.mjs:388`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:388)
- Details: Chromium launches with `--no-sandbox`.
- Recommendation:
  - Remove `--no-sandbox` where environment supports sandboxing.
  - If sandbox must stay off in Docker, document compensating controls (non-root user, seccomp profile, isolated network, minimal privileges).

### Medium

3. Evidence capture writes full page HTML and screenshots, which may include personal data
Impact: logs/evidence can contain sensitive application details and be accidentally committed or shared.

- Evidence:
  - [`scripts/run_monitor.mjs:298`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:298)
  - [`scripts/run_monitor.mjs:303`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:303)
  - [`scripts/run_monitor.mjs:341`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:341)
- Recommendation:
  - Default logs/evidence to a non-repo path.
  - Add explicit `.gitignore` patterns for `logs/` and `evidence/`.
  - Add optional redaction or “no-html-evidence” mode.

4. Webhook destination is fully trusted from environment with no allowlist
Impact: compromised env or misconfiguration can exfiltrate monitor events to arbitrary endpoints.

- Evidence: [`scripts/notify.py:78`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/notify.py:78)
- Recommendation:
  - Add optional allowlist for webhook hostnames.
  - Enforce HTTPS-only webhook URLs.
  - Consider HMAC signing for outbound webhook payloads.

### Low

5. Error logging may leak sensitive runtime details
Impact: logs can include URLs or provider error messages that reveal operational metadata.

- Evidence:
  - [`scripts/run_monitor.mjs:470`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:470)
  - [`scripts/run_monitor.mjs:472`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:472)
- Recommendation:
  - Sanitize high-risk values before logging.
  - Keep full stack traces behind debug-only flags.

## Positive Controls Observed

- Password is sourced from environment, not hardcoded:
  - [`scripts/run_monitor.mjs:250`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:250)
- Missing password fails closed:
  - [`scripts/run_monitor.mjs:251`](/Users/benliong/docker/openclaw/custom-skills/ilr-monitor/scripts/run_monitor.mjs:251)

## Suggested Next Actions

1. Sanitize `config/selectors.json` for public release immediately.
2. Add `.gitignore` in this skill for logs/evidence and local config overrides.
3. Decide and document sandbox policy (`--no-sandbox` with compensating controls vs removal).
4. Add webhook URL validation and optional hostname allowlist.
