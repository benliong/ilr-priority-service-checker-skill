#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import process from 'node:process';
import { chromium } from 'playwright-core';

const __dirname = path.dirname(new URL(import.meta.url).pathname);
const ROOT_DIR = path.resolve(__dirname, '..');

function parseArgs() {
  const args = process.argv.slice(2);
  const out = {
    config: path.join(ROOT_DIR, 'config', 'selectors.json'),
    mode: 'once',
    pollInterval: undefined,
    timeoutMinutes: undefined,
    timezone: process.env.MONITOR_TIMEZONE || 'Europe/London',
    showBrowser: false,
    dryRun: false,
    dryRunState: 'slot',
    testNotify: false,
  };

  for (let i = 0; i < args.length; i += 1) {
    const a = args[i];
    if (a === '--config') out.config = args[++i];
    else if (a === '--mode') out.mode = args[++i];
    else if (a === '--loop') out.mode = 'monitor';
    else if (a === '--poll-interval') out.pollInterval = Number(args[++i]);
    else if (a === '--timeout-minutes') out.timeoutMinutes = Number(args[++i]);
    else if (a === '--timezone') out.timezone = args[++i];
    else if (a === '--show-browser') out.showBrowser = true;
    else if (a === '--dry-run') out.dryRun = true;
    else if (a === '--dry-run-state') out.dryRunState = args[++i];
    else if (a === '--test-notify') out.testNotify = true;
  }
  return out;
}

function nowStamp() {
  return new Date().toISOString().replace(/[:.]/g, '-');
}

function outputLogDir() {
  return process.env.MONITOR_LOG_DIR || path.join(ROOT_DIR, 'logs');
}

function ensureDir(p) {
  fs.mkdirSync(p, { recursive: true });
}

function terminalBell() {
  process.stdout.write('\x07');
}

function log(logger, level, msg) {
  const line = `${new Date().toISOString()} ${level} ${msg}`;
  console.log(line);
  fs.appendFileSync(logger, line + '\n', 'utf8');
}

function sendAlert(event, message) {
  terminalBell();
  console.log(`[ALERT] ILR Monitor: ${event} - ${message}`);
}

function emitFinalResult(result) {
  console.log(JSON.stringify(result));
}

function makeResult(runId, mode, state, reason, extra = {}) {
  return {
    runId,
    mode,
    state,
    reason,
    timestamp: new Date().toISOString(),
    ...extra,
  };
}

function containsAny(text, terms) {
  const lc = (text || '').toLowerCase();
  return terms.filter((t) => lc.includes(String(t).toLowerCase()));
}

async function selectorMap(page, selectors) {
  const out = {};
  for (const s of selectors || []) {
    try {
      out[s] = (await page.locator(s).count()) > 0;
    } catch {
      out[s] = false;
    }
  }
  return out;
}

async function blockedSelectorMap(page, blocked) {
  const out = {};
  for (const [group, selectors] of Object.entries(blocked || {})) {
    for (const s of selectors) {
      try {
        out[`${group}:${s}`] = (await page.locator(s).count()) > 0;
      } catch {
        out[`${group}:${s}`] = false;
      }
    }
  }
  return out;
}

function assess({ url, title, bodyText, selectorHits, blockedSelectorHits, keywords, blockedKeywords }) {
  const merged = `${title || ''}\n${bodyText || ''}\n${url || ''}`;
  const blockedMatches = containsAny(merged, blockedKeywords || []);
  const blockedSelectors = Object.entries(blockedSelectorHits || {}).filter(([, v]) => v).map(([k]) => k);
  const loginRedirect = /\/login|signin|sign-in|auth|account/i.test(url || '');

  if (blockedMatches.length || blockedSelectors.length || loginRedirect) {
    return {
      state: 'blocked',
      reason: [
        loginRedirect ? 'login redirect' : '',
        blockedSelectors.length ? 'blocked selector matched' : '',
        blockedMatches.length ? 'blocked keyword matched' : '',
      ].filter(Boolean).join(', ') || 'blocked indicators present',
      matchedKeywords: blockedMatches,
      matchedSelectors: blockedSelectors,
    };
  }

  const keywordMatches = containsAny(merged, keywords || []);
  const slotSelectors = Object.entries(selectorHits || {}).filter(([, v]) => v).map(([k]) => k);
  if (slotSelectors.length && keywordMatches.length) {
    return {
      state: 'slot_found',
      reason: 'selector + keyword match',
      matchedKeywords: keywordMatches,
      matchedSelectors: slotSelectors,
    };
  }
  if (keywordMatches.length) {
    return {
      state: 'slot_found',
      reason: 'keyword fallback match',
      matchedKeywords: keywordMatches,
      matchedSelectors: [],
    };
  }
  return {
    state: 'waiting',
    reason: 'no slot indicators yet',
    matchedKeywords: [],
    matchedSelectors: [],
  };
}

async function clickIfPresent(page, selectors, logger) {
  for (const s of selectors || []) {
    try {
      const loc = page.locator(s).first();
      if ((await loc.count()) > 0) {
        await loc.click({ timeout: 10000 });
        log(logger, 'INFO', `Clicked selector: ${s}`);
        return true;
      }
    } catch (e) {
      log(logger, 'WARN', `Click failed for selector ${s}: ${String(e)}`);
    }
  }
  return false;
}

async function clickRoleLinkIfPresent(page, nameRegex, logger, label) {
  try {
    const loc = page.getByRole('link', { name: nameRegex }).first();
    if ((await loc.count()) > 0) {
      await loc.click({ timeout: 10000 });
      log(logger, 'INFO', `Clicked role-link: ${label}`);
      return true;
    }
  } catch (e) {
    log(logger, 'WARN', `Click failed for role-link ${label}: ${String(e)}`);
  }
  return false;
}

async function anyPresent(page, selectors) {
  for (const s of selectors || []) {
    try {
      if ((await page.locator(s).first().count()) > 0) return true;
    } catch {
      // continue
    }
  }
  return false;
}

function withDefaults(cfg) {
  return {
    ...cfg,
    resume_entry_selectors: cfg.resume_entry_selectors || [
      "button:has-text('Resume my old application')",
      "a:has-text('Resume my old application')",
      'text=Resume my old application',
    ],
    password_input_selectors: cfg.password_input_selectors || ["input[type='password']"],
    auth_continue_selectors: cfg.auth_continue_selectors || [
      "button[type='submit']",
      "button:has-text('Continue')",
      "button:has-text('Sign in')",
    ],
    pay_nav_selectors: cfg.pay_nav_selectors || ["a:has-text('6. Pay')", "a:has-text('Pay')"],
    show_edit_answers_selectors: cfg.show_edit_answers_selectors || [
      "a:has-text('Show and edit answers')",
      "a:has-text('Hide your answers')",
    ],
    service_change_selectors: cfg.service_change_selectors || [
      "a[href*='payment.serviceOption']",
    ],
    choose_service_markers: cfg.choose_service_markers || [
      'h1:has-text(\'Choose a service\')',
      'button:has-text(\'Save and continue\')',
    ],
  };
}

function resolveTargetUrl(cfg) {
  const envUrl = (process.env.ILR_TARGET_URL || '').trim();
  const configUrl = String(cfg.target_url || '').trim();
  const targetUrl = envUrl || configUrl;
  if (!targetUrl || targetUrl.includes('REPLACE_ME')) {
    throw new Error('ILR target URL is not configured. Set ILR_TARGET_URL in environment.');
  }
  if (!/^https?:\/\//i.test(targetUrl)) {
    throw new Error('Invalid ILR target URL. Expected http(s) URL.');
  }
  return targetUrl;
}

async function gotoWithRetry(page, url, retries, logger) {
  let last;
  for (let i = 1; i <= retries; i += 1) {
    try {
      await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 45000 });
      return;
    } catch (e) {
      last = e;
      log(logger, 'WARN', `Navigation attempt ${i}/${retries} failed: ${String(e)}`);
      await new Promise((r) => setTimeout(r, Math.min(5000, i * 2000)));
    }
  }
  throw new Error(`Navigation failed after ${retries} retries: ${String(last)}`);
}

async function ensureServiceChoicePage(page, cfg, logger) {
  await clickIfPresent(page, cfg.resume_entry_selectors, logger);
  await page.waitForLoadState('domcontentloaded');

  for (const s of cfg.password_input_selectors || []) {
    const loc = page.locator(s).first();
    if ((await loc.count()) > 0) {
      const password = (process.env.ILR_RESUME_PASSWORD || '').trim();
      if (!password) throw new Error('Password challenge detected but ILR_RESUME_PASSWORD is not set');
      await loc.fill(password);
      const clicked = await clickIfPresent(page, cfg.auth_continue_selectors, logger);
      if (!clicked) await loc.press('Enter');
      await page.waitForLoadState('domcontentloaded');
      break;
    }
  }

  await clickIfPresent(page, cfg.pay_nav_selectors, logger);
  await page.waitForLoadState('domcontentloaded');
  await page.waitForTimeout(1200);

  if (await anyPresent(page, cfg.choose_service_markers)) {
    return;
  }

  const toggled =
    (await clickIfPresent(page, cfg.show_edit_answers_selectors, logger)) ||
    (await clickRoleLinkIfPresent(page, /show and edit answers|hide your answers/i, logger, 'show_or_hide_answers'));
  if (toggled) {
    await page.waitForLoadState('domcontentloaded');
    await page.waitForTimeout(500);
  }

  const changed =
    (await clickIfPresent(page, cfg.service_change_selectors, logger)) ||
    (await clickRoleLinkIfPresent(page, /choose a service|^\s*change\s*$/i, logger, 'change_service'));
  if (changed) {
    await page.waitForLoadState('domcontentloaded');
    await page.waitForTimeout(700);
  }

  if (!(await anyPresent(page, cfg.choose_service_markers))) {
    log(logger, 'WARN', 'Could not confirm Choose a service page after Pay -> Show/Edit -> Change flow');
  }
}

async function captureEvidence(page, evidenceDir, event, logger) {
  ensureDir(evidenceDir);
  const base = path.join(evidenceDir, `${nowStamp()}_${event}`);
  if (!page) {
    fs.writeFileSync(`${base}.txt`, 'No browser page available\n', 'utf8');
    log(logger, 'INFO', `Evidence saved: ${base}.txt`);
    return;
  }
  try {
    await page.screenshot({ path: `${base}.png`, fullPage: true });
  } catch {
    // best effort
  }
  try {
    fs.writeFileSync(`${base}.html`, await page.content(), 'utf8');
  } catch {
    // best effort
  }
  log(logger, 'INFO', `Evidence saved for event=${event}`);
}

async function evaluateCurrentState(page, cfg) {
  const url = page.url();
  const title = await page.title();
  const bodyText = await page.locator('body').innerText().catch(() => '');
  const hits = await selectorMap(page, cfg.slot_selectors || []);
  const blockedHits = await blockedSelectorMap(page, cfg.blocked_selectors || {});
  return assess({
    url,
    title,
    bodyText,
    selectorHits: hits,
    blockedSelectorHits: blockedHits,
    keywords: cfg.keywords || [],
    blockedKeywords: cfg.blocked_keywords || [],
  });
}

async function main() {
  const args = parseArgs();
  let cfg = JSON.parse(fs.readFileSync(args.config, 'utf8'));
  cfg = withDefaults(cfg);
  cfg.poll_interval_seconds = Number(
    process.env.MONITOR_POLL_INTERVAL_SECONDS || args.pollInterval || cfg.poll_interval_seconds || 20,
  );
  cfg.timeout_minutes = Number(
    process.env.MONITOR_TIMEOUT_MINUTES || args.timeoutMinutes || cfg.timeout_minutes || 30,
  );

  const runId = nowStamp();
  const logDir = outputLogDir();
  ensureDir(logDir);
  const logger = path.join(logDir, `monitor_${runId}.log`);
  const evidenceDir = path.join(logDir, 'evidence', runId);
  const mode = args.mode === 'monitor' ? 'monitor' : 'once';

  if (args.testNotify) {
    log(logger, 'INFO', 'Test-notify mode active');
    sendAlert('test', 'ILR monitor notification test');
    emitFinalResult(makeResult(runId, mode, 'test', 'notification test sent'));
    return 0;
  }

  if (args.dryRun) {
    log(logger, 'INFO', `Dry-run mode active: ${args.dryRunState}`);
    await captureEvidence(null, evidenceDir, 'start', logger);
    sendAlert('monitoring_started', 'Dry-run monitoring started');
    const finalMap = {
      slot: ['slot_detected', 'Dry-run simulated slot detection'],
      timeout: ['monitoring_timeout', 'Dry-run simulated timeout without slot'],
      blocked: ['monitoring_blocked', 'Dry-run simulated blocked state'],
    };
    const [event, msg] = finalMap[args.dryRunState] || finalMap.slot;
    await captureEvidence(null, evidenceDir, event, logger);
    sendAlert(event, msg);
    emitFinalResult(makeResult(
      runId,
      mode,
      event === 'slot_detected' ? 'slot_found' : args.dryRunState === 'blocked' ? 'blocked' : 'no_slot',
      msg,
    ));
    return 0;
  }

  const targetUrl = resolveTargetUrl(cfg);
  log(logger, 'INFO', `Monitor mode=${mode} target=${targetUrl} poll=${cfg.poll_interval_seconds}s timeout=${cfg.timeout_minutes}m`);
  if (mode === 'monitor') {
    sendAlert('monitoring_started', `Polling ${targetUrl}`);
  }

  let browser;
  let page;
  const started = Date.now();
  const timeoutMs = cfg.timeout_minutes * 60 * 1000;

  try {
    browser = await chromium.launch({
      headless: !args.showBrowser,
      executablePath:
        process.env.PLAYWRIGHT_CHROMIUM_PATH || '/ms-playwright/chromium-1208/chrome-linux/chrome',
      args: ['--no-sandbox', '--disable-dev-shm-usage'],
    });
    const context = await browser.newContext();
    page = await context.newPage();

    await gotoWithRetry(page, targetUrl, 3, logger);
    await ensureServiceChoicePage(page, cfg, logger);
    await captureEvidence(page, evidenceDir, 'start', logger);

    if (mode === 'once') {
      const a = await evaluateCurrentState(page, cfg);
      log(
        logger,
        'INFO',
        `state=${a.state} reason=${a.reason} keywords=${a.matchedKeywords.join(',')} selectors=${a.matchedSelectors.join(',')}`,
      );

      if (a.state === 'slot_found') {
        await captureEvidence(page, evidenceDir, 'slot_detected', logger);
        sendAlert('slot_detected', 'Fast decision/priority option detected');
        emitFinalResult(makeResult(runId, mode, 'slot_found', a.reason, {
          matchedKeywords: a.matchedKeywords,
          matchedSelectors: a.matchedSelectors,
        }));
        return 0;
      }

      if (a.state === 'blocked') {
        await captureEvidence(page, evidenceDir, 'blocked', logger);
        sendAlert('monitoring_blocked', `Blocked state: ${a.reason}`);
        emitFinalResult(makeResult(runId, mode, 'blocked', a.reason, {
          matchedKeywords: a.matchedKeywords,
          matchedSelectors: a.matchedSelectors,
        }));
        return 2;
      }

      emitFinalResult(makeResult(runId, mode, 'no_slot', a.reason, {
        matchedKeywords: a.matchedKeywords,
        matchedSelectors: a.matchedSelectors,
      }));
      return 0;
    }

    while (Date.now() - started < timeoutMs) {
      const a = await evaluateCurrentState(page, cfg);

      log(
        logger,
        'INFO',
        `state=${a.state} reason=${a.reason} keywords=${a.matchedKeywords.join(',')} selectors=${a.matchedSelectors.join(',')}`,
      );

      if (a.state === 'slot_found') {
        await captureEvidence(page, evidenceDir, 'slot_detected', logger);
        sendAlert('slot_detected', 'Fast decision/priority option detected');
        emitFinalResult(makeResult(runId, mode, 'slot_found', a.reason, {
          matchedKeywords: a.matchedKeywords,
          matchedSelectors: a.matchedSelectors,
        }));
        return 0;
      }
      if (a.state === 'blocked') {
        await captureEvidence(page, evidenceDir, 'blocked', logger);
        sendAlert('monitoring_blocked', `Blocked state: ${a.reason}`);
        emitFinalResult(makeResult(runId, mode, 'blocked', a.reason, {
          matchedKeywords: a.matchedKeywords,
          matchedSelectors: a.matchedSelectors,
        }));
        return 2;
      }

      await new Promise((r) => setTimeout(r, cfg.poll_interval_seconds * 1000));
      await gotoWithRetry(page, targetUrl, 2, logger);
      await ensureServiceChoicePage(page, cfg, logger);
    }

    await captureEvidence(page, evidenceDir, 'timeout', logger);
    sendAlert('monitoring_timeout', 'Monitoring ended without finding a slot');
    emitFinalResult(makeResult(runId, mode, 'timeout', 'Monitoring ended without finding a slot'));
    return 1;
  } catch (e) {
    log(logger, 'ERROR', `Fatal monitor error: ${String(e)}`);
    await captureEvidence(page, evidenceDir, 'error', logger);
    sendAlert('monitoring_error', String(e));
    emitFinalResult(makeResult(runId, mode, 'error', String(e)));
    return 3;
  } finally {
    if (browser) await browser.close();
  }
}

const code = await main();
process.exit(code);
