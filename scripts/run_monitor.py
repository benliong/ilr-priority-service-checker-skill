#!/usr/bin/env python3
"""ILR availability monitor (read-only, alert-only)."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from dotenv import load_dotenv
except ModuleNotFoundError:
    def load_dotenv(_: Path) -> None:
        return
from playwright.async_api import Browser, Page, async_playwright

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
sys.path.append(str(SCRIPT_DIR))

from check_page_state import PageAssessment, assess_page_state  # noqa: E402
from notify import send_alert  # noqa: E402


@dataclass
class MonitorConfig:
    target_url: str
    slot_selectors: list[str]
    blocked_selectors: dict[str, list[str]]
    keywords: list[str]
    blocked_keywords: list[str]
    poll_interval_seconds: int = 20
    timeout_minutes: int = 30
    resume_entry_selectors: list[str] = field(
        default_factory=lambda: [
            "button:has-text('Resume my old application')",
            "a:has-text('Resume my old application')",
            "text=Resume my old application",
        ]
    )
    password_input_selectors: list[str] = field(default_factory=lambda: ["input[type='password']"])
    auth_continue_selectors: list[str] = field(
        default_factory=lambda: [
            "button[type='submit']",
            "button:has-text('Continue')",
            "button:has-text('Sign in')",
        ]
    )
    pay_nav_selectors: list[str] = field(
        default_factory=lambda: [
            "a:has-text('6. Pay')",
            "a:has-text('Pay')",
        ]
    )


class GracefulStop:
    stop = False

    @classmethod
    def install(cls) -> None:
        def _handle(_: int, __: object) -> None:
            cls.stop = True

        signal.signal(signal.SIGINT, _handle)
        signal.signal(signal.SIGTERM, _handle)


def now_tz(tz_name: str) -> datetime:
    return datetime.now(ZoneInfo(tz_name))


def setup_logging(log_dir: Path, run_id: str) -> logging.Logger:
    log_dir.mkdir(parents=True, exist_ok=True)
    logfile = log_dir / f"monitor_{run_id}.log"

    logger = logging.getLogger("ilr_monitor")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")

    fh = logging.FileHandler(logfile, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)

    return logger


def get_output_log_dir() -> Path:
    custom_dir = os.getenv("MONITOR_LOG_DIR", "").strip()
    if custom_dir:
        return Path(custom_dir).expanduser()
    return ROOT_DIR / "logs"


def load_config(config_path: Path) -> MonitorConfig:
    with config_path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    return MonitorConfig(**data)


def resolve_target_url(cfg: MonitorConfig) -> str:
    env_url = os.getenv("ILR_TARGET_URL", "").strip()
    config_url = (cfg.target_url or "").strip()
    target_url = env_url or config_url
    if not target_url or "REPLACE_ME" in target_url:
        raise RuntimeError("ILR target URL is not configured. Set ILR_TARGET_URL in environment.")
    if not (target_url.startswith("https://") or target_url.startswith("http://")):
        raise RuntimeError("Invalid ILR target URL. Expected http(s) URL.")
    return target_url


async def selector_hits(page: Page, selectors: list[str]) -> dict[str, bool]:
    hits: dict[str, bool] = {}
    for selector in selectors:
        try:
            hits[selector] = await page.locator(selector).count() > 0
        except Exception:  # noqa: BLE001
            hits[selector] = False
    return hits


async def blocked_selector_hits(page: Page, blocked: dict[str, list[str]]) -> dict[str, bool]:
    flat: dict[str, bool] = {}
    for group, selectors in blocked.items():
        for selector in selectors:
            key = f"{group}:{selector}"
            try:
                flat[key] = await page.locator(selector).count() > 0
            except Exception:  # noqa: BLE001
                flat[key] = False
    return flat


async def capture_evidence(
    page: Page | None,
    evidence_dir: Path,
    event: str,
    tz_name: str,
    logger: logging.Logger,
) -> None:
    ts = now_tz(tz_name).strftime("%Y%m%d_%H%M%S")
    base = evidence_dir / f"{ts}_{event}"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    if page is None:
        (base.with_suffix(".txt")).write_text("No browser page available\n", encoding="utf-8")
        logger.info("Evidence saved: %s", base.with_suffix(".txt"))
        return

    try:
        await page.screenshot(path=str(base.with_suffix(".png")), full_page=True)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Screenshot failed: %s", exc)

    try:
        html = await page.content()
        base.with_suffix(".html").write_text(html, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        logger.warning("HTML capture failed: %s", exc)

    logger.info("Evidence saved for event=%s", event)


async def goto_with_retry(page: Page, url: str, retries: int, logger: logging.Logger) -> None:
    last_exc: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            return
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("Navigation attempt %d/%d failed: %s", attempt, retries, exc)
            await asyncio.sleep(min(5, attempt * 2))

    raise RuntimeError(f"Navigation failed after {retries} retries: {last_exc}")


async def evaluate_page(page: Page, cfg: MonitorConfig) -> PageAssessment:
    url = page.url
    title = await page.title()
    body_text = ""
    try:
        body_text = await page.inner_text("body")
    except Exception:  # noqa: BLE001
        body_text = ""

    slot_hits = await selector_hits(page, cfg.slot_selectors)
    blocked_hits = await blocked_selector_hits(page, cfg.blocked_selectors)

    return assess_page_state(
        url=url,
        title=title,
        body_text=body_text,
        selector_hits=slot_hits,
        blocked_selector_hits=blocked_hits,
        keywords=cfg.keywords,
        blocked_keywords=cfg.blocked_keywords,
    )


async def first_present_selector(page: Page, selectors: list[str]) -> str | None:
    for selector in selectors:
        try:
            if await page.locator(selector).first.count() > 0:
                return selector
        except Exception:  # noqa: BLE001
            continue
    return None


async def click_if_present(page: Page, selectors: list[str], logger: logging.Logger) -> bool:
    selector = await first_present_selector(page, selectors)
    if not selector:
        return False
    try:
        await page.locator(selector).first.click(timeout=10000)
        logger.info("Clicked selector: %s", selector)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("Click failed for selector=%s err=%s", selector, exc)
        return False


async def ensure_pay_page(page: Page, cfg: MonitorConfig, logger: logging.Logger) -> None:
    # Entry page usually requires a "Resume my old application" click.
    await click_if_present(page, cfg.resume_entry_selectors, logger)
    await page.wait_for_load_state("domcontentloaded")

    pwd_selector = await first_present_selector(page, cfg.password_input_selectors)
    if pwd_selector:
        password = os.getenv("ILR_RESUME_PASSWORD", "").strip()
        if not password:
            raise RuntimeError(
                "Password challenge detected but ILR_RESUME_PASSWORD is not set"
            )
        await page.locator(pwd_selector).first.fill(password)
        clicked = await click_if_present(page, cfg.auth_continue_selectors, logger)
        if not clicked:
            await page.locator(pwd_selector).first.press("Enter")
        await page.wait_for_load_state("domcontentloaded")

    await click_if_present(page, cfg.pay_nav_selectors, logger)
    await page.wait_for_load_state("domcontentloaded")


async def run_dry_mode(args: argparse.Namespace, logger: logging.Logger, evidence_dir: Path) -> int:
    logger.info("Dry-run mode active: %s", args.dry_run_state)
    await capture_evidence(None, evidence_dir, "start", args.timezone, logger)
    send_alert("monitoring_started", "Dry-run monitoring started")

    final_event = {
        "slot": ("slot_detected", "Dry-run simulated slot detection"),
        "timeout": ("monitoring_timeout", "Dry-run simulated timeout without slot"),
        "blocked": ("monitoring_blocked", "Dry-run simulated blocked state"),
    }[args.dry_run_state]

    await asyncio.sleep(1)
    await capture_evidence(None, evidence_dir, final_event[0], args.timezone, logger)
    send_alert(final_event[0], final_event[1])
    return 0


async def run_monitor(args: argparse.Namespace) -> int:
    load_dotenv(ROOT_DIR / ".env")
    cfg = load_config(Path(args.config))

    cfg.poll_interval_seconds = int(
        os.getenv("MONITOR_POLL_INTERVAL_SECONDS", args.poll_interval or cfg.poll_interval_seconds)
    )
    cfg.timeout_minutes = int(
        os.getenv("MONITOR_TIMEOUT_MINUTES", args.timeout_minutes or cfg.timeout_minutes)
    )

    tz_name = args.timezone or os.getenv("MONITOR_TIMEZONE", "Europe/London")
    run_id = now_tz(tz_name).strftime("%Y%m%d_%H%M%S")
    output_log_dir = get_output_log_dir()
    logger = setup_logging(output_log_dir, run_id)
    evidence_dir = output_log_dir / "evidence" / run_id

    GracefulStop.install()

    if args.test_notify:
        logger.info("Test-notify mode active")
        send_alert("test", "ILR monitor notification test")
        return 0

    if args.dry_run:
        return await run_dry_mode(args, logger, evidence_dir)

    target_url = resolve_target_url(cfg)
    logger.info("Monitoring started target=%s poll=%ss timeout=%sm", target_url, cfg.poll_interval_seconds, cfg.timeout_minutes)
    send_alert("monitoring_started", f"Polling {target_url}")

    deadline = now_tz(tz_name) + timedelta(minutes=cfg.timeout_minutes)

    browser: Browser | None = None
    page: Page | None = None

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=not args.show_browser)

            storage_state_path = os.getenv("PLAYWRIGHT_STORAGE_STATE_PATH", "").strip()
            context_kwargs = {}
            if storage_state_path and Path(storage_state_path).exists():
                context_kwargs["storage_state"] = storage_state_path

            context = await browser.new_context(**context_kwargs)
            page = await context.new_page()

            await goto_with_retry(page, target_url, retries=3, logger=logger)
            await ensure_pay_page(page, cfg, logger)
            await capture_evidence(page, evidence_dir, "start", tz_name, logger)

            while not GracefulStop.stop and now_tz(tz_name) < deadline:
                assessment = await evaluate_page(page, cfg)
                logger.info(
                    "state=%s reason=%s keywords=%s selectors=%s",
                    assessment.state,
                    assessment.reason,
                    ",".join(assessment.matched_keywords),
                    ",".join(assessment.matched_selectors),
                )

                if assessment.state == "slot_found":
                    await capture_evidence(page, evidence_dir, "slot_detected", tz_name, logger)
                    send_alert("slot_detected", "Fast decision/priority option detected")
                    return 0

                if assessment.state == "blocked":
                    await capture_evidence(page, evidence_dir, "blocked", tz_name, logger)
                    send_alert("monitoring_blocked", f"Blocked state: {assessment.reason}")
                    return 2

                await asyncio.sleep(cfg.poll_interval_seconds)
                await goto_with_retry(page, target_url, retries=2, logger=logger)
                await ensure_pay_page(page, cfg, logger)

            await capture_evidence(page, evidence_dir, "timeout", tz_name, logger)
            send_alert("monitoring_timeout", "Monitoring ended without finding a slot")
            return 1

    except Exception as exc:  # noqa: BLE001
        logger.exception("Fatal monitor error: %s", exc)
        await capture_evidence(page, evidence_dir, "error", tz_name, logger)
        send_alert("monitoring_error", str(exc))
        return 3

    finally:
        if browser:
            await browser.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="ILR fast-decision monitor")
    parser.add_argument(
        "--config",
        default=str(ROOT_DIR / "config" / "selectors.example.json"),
        help="Path to selectors/keywords config JSON",
    )
    parser.add_argument("--poll-interval", type=int, default=None, help="Override poll interval seconds")
    parser.add_argument("--timeout-minutes", type=int, default=None, help="Override timeout in minutes")
    parser.add_argument("--timezone", default="Europe/London", help="Timezone (default Europe/London)")
    parser.add_argument("--show-browser", action="store_true", help="Run non-headless for manual observation")
    parser.add_argument("--dry-run", action="store_true", help="Simulate states without opening a browser")
    parser.add_argument(
        "--dry-run-state",
        choices=["slot", "timeout", "blocked"],
        default="slot",
        help="Choose simulated dry-run outcome",
    )
    parser.add_argument("--test-notify", action="store_true", help="Trigger immediate notification and exit")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(run_monitor(args))


if __name__ == "__main__":
    raise SystemExit(main())
