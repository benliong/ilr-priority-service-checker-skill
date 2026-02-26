#!/usr/bin/env python3
"""Detection logic for ILR page monitoring."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class PageAssessment:
    state: str
    reason: str
    matched_keywords: list[str]
    matched_selectors: list[str]


def _contains_any(text: str, terms: list[str]) -> list[str]:
    haystack = text.lower()
    return [term for term in terms if term.lower() in haystack]


def assess_page_state(
    *,
    url: str,
    title: str,
    body_text: str,
    selector_hits: dict[str, bool],
    blocked_selector_hits: dict[str, bool] | None,
    keywords: list[str],
    blocked_keywords: list[str],
) -> PageAssessment:
    """Assess whether page is available, blocked, or still waiting.

    Detection order is conservative:
    1) blocked state by selector/keyword/url/title
    2) slot available by selector+keyword
    3) fallback slot available by keyword scan
    4) waiting
    """

    normalized_url = (url or "").lower()
    normalized_title = (title or "")
    normalized_text = body_text or ""
    merged_text = f"{normalized_title}\n{normalized_text}\n{normalized_url}"

    blocked_matches = _contains_any(merged_text, blocked_keywords)
    blocked_selector_hits = blocked_selector_hits or {}
    blocked_selectors = [k for k, v in blocked_selector_hits.items() if v]

    login_redirect = any(
        marker in normalized_url
        for marker in ("/login", "signin", "sign-in", "auth", "account")
    )

    if blocked_matches or blocked_selectors or login_redirect:
        reason_bits: list[str] = []
        if login_redirect:
            reason_bits.append("login redirect")
        if blocked_selectors:
            reason_bits.append("blocked selector matched")
        if blocked_matches:
            reason_bits.append("blocked keyword matched")
        return PageAssessment(
            state="blocked",
            reason=", ".join(reason_bits) or "blocked indicators present",
            matched_keywords=blocked_matches,
            matched_selectors=blocked_selectors,
        )

    keyword_matches = _contains_any(merged_text, keywords)
    slot_selectors = [k for k, v in selector_hits.items() if v]

    if slot_selectors and keyword_matches:
        return PageAssessment(
            state="slot_found",
            reason="selector + keyword match",
            matched_keywords=keyword_matches,
            matched_selectors=slot_selectors,
        )

    if keyword_matches:
        return PageAssessment(
            state="slot_found",
            reason="keyword fallback match",
            matched_keywords=keyword_matches,
            matched_selectors=[],
        )

    return PageAssessment(
        state="waiting",
        reason="no slot indicators yet",
        matched_keywords=[],
        matched_selectors=[],
    )


def _from_json(path: str) -> dict[str, Any]:
    import json

    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def main() -> int:
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(description="Check page state from JSON payload")
    parser.add_argument("--input", required=True, help="Path to JSON input")
    args = parser.parse_args()

    payload = _from_json(args.input)
    result = assess_page_state(
        url=payload.get("url", ""),
        title=payload.get("title", ""),
        body_text=payload.get("body_text", ""),
        selector_hits=payload.get("selector_hits", {}),
        blocked_selector_hits=payload.get("blocked_selector_hits", {}),
        keywords=payload.get("keywords", []),
        blocked_keywords=payload.get("blocked_keywords", []),
    )
    json.dump(result.__dict__, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
