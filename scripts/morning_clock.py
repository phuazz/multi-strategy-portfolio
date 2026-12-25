"""Actual Singapore start time governs delayed GitHub triggers. Python months are 1-indexed."""
from datetime import datetime, time, timezone
import os
from zoneinfo import ZoneInfo

SGT = ZoneInfo("Asia/Singapore")


def phase(now):
    if now.tzinfo is None:
        raise ValueError("A timezone-aware clock is required")
    local = now.astimezone(SGT)
    if local.weekday() not in (1, 2, 3, 4, 5) or local.time() < time(7, 30):
        return "closed"
    if local.time() < time(8, 30):
        return "prices"
    if local.time() < time(9):
        return "check"
    if local.time() < time(14):
        return "morning"
    return "recovery"


def delivery_window(now):
    return phase(now) in ("morning", "recovery")


def run_mode(now, verify_only, context_only):
    if verify_only:
        return "check"
    if context_only:
        return "context"
    if delivery_window(now):
        return "deliver"
    return "check" if phase(now) == "check" else "skip"


if __name__ == "__main__":
    mode = run_mode(datetime.now(timezone.utc), os.getenv("VERIFY_ONLY") == "true",
                    os.getenv("CONTEXT_ONLY") == "true")
    print(f"Hosted report mode: {mode}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
        print(f"mode={mode}", file=stream)
