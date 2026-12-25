"""Reproduce the frozen, after-cost comparison. Daily jobs only read the summary."""
from bisect import bisect_right
from datetime import date
import hashlib
import json
import math
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
SUMMARY = ROOT / "docs/data/combined-history.json"
SNAPSHOT = "206fb23aec309dd7203b7a67788aa08693ef05bb"
FORWARD = "2026-11-25"


def start_close(days, years):
    # Python calendar months are 1-indexed. Use the last study close on or before the anniversary.
    from dateutil.relativedelta import relativedelta
    target = date.fromisoformat(days[-1]) - relativedelta(years=years)
    index = bisect_right(days, target.isoformat()) - 1
    if index < 0:
        raise ValueError("Insufficient study history")
    return index


def generate(study, spy):
    curve = study["curve"]
    days = curve["dates"]
    if (days != sorted(set(days)) or len(days) != study["sessions"]
            or days[0] != study["start"] or days[-1] != study["end"] or days[-1] >= FORWARD
            or spy["dates"] != sorted(set(spy["dates"])) or spy["interior_filled"]
            or "adjusted close" not in spy["basis"]):
        raise ValueError("Invalid study dates or benchmark basis")
    marks = dict(zip(spy["dates"], spy["equity"], strict=True))
    native = set(spy["valuation"]["nativePriceDates"])
    for key in ("combined", "core"):
        if len(curve[key]) != len(days) or not all(math.isfinite(x) and x > 0 for x in curve[key]):
            raise ValueError("Invalid historical curve")
    rows = []
    for years in (1, 3, 5, None):
        i = start_close(days, years) if years else 0
        start, end = days[i], days[-1]
        if not all(d in native and d in marks and math.isfinite(marks[d]) and marks[d] > 0
                   for d in (start, end)):
            raise ValueError("Missing observed benchmark close")
        power = 365.25 / (date.fromisoformat(end) - date.fromisoformat(start)).days
        rows.append(dict(period=f"{years}Y" if years else "Full", start=start, end=end,
                         model=(curve["combined"][-1] / curve["combined"][i]) ** power - 1,
                         core=(curve["core"][-1] / curve["core"][i]) ** power - 1,
                         SPY=(marks[end] / marks[start]) ** power - 1))
    for series, column in (("combined", "model"), ("core", "core")):
        if not math.isclose(rows[-1][column], study["stats"][series]["cagr"] / 100, abs_tol=1e-7):
            raise ValueError("Annualisation differs from the filed study")
    return dict(snapshot=SNAPSHOT, inception=FORWARD, carried=study["core_carry"], rows=rows)


def report_history(inception, path=SUMMARY):
    """A missing or changed optional comparison must never delay the daily close."""
    if inception != FORWARD:
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    if hashlib.sha256(raw.encode()).hexdigest() != "cf381d620d0ef4af0b6a0905e9fb45824730dbacb031a495a4cc2e94d935d5f4":
        return None
    return json.loads(raw)


def frozen_summary():
    def snapshot(name):
        return json.loads(subprocess.check_output(
            ["git", "show", f"{SNAPSHOT}:docs/data/{name}.json"], cwd=ROOT))
    return generate(snapshot("combined-backtest"),
                    snapshot("portfolio-multi-strategy-portfolio")["equity"]["benchmarks"]["SPY"])


if __name__ == "__main__":
    SUMMARY.write_text(json.dumps(frozen_summary(), indent=2) + "\n", encoding="utf-8")
