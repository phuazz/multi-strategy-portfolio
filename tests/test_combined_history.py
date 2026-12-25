"""The retrospective comparison must never extend the forward ledger."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from combined_history import FORWARD, ROOT, SUMMARY, generate, report_history, start_close
from render_morning import historical_line


@pytest.mark.parametrize("days", [
    ["2023-01-31", "2023-02-02", "2024-02-01"],
    ["2024-12-31", "2025-01-02", "2026-01-01"],
    ["2023-02-28", "2023-03-01", "2024-02-29"],
])
def test_anniversary_uses_prior_close(days):
    assert start_close(days, 1) == 0
    with pytest.raises(ValueError):
        start_close(days, 3)


def test_frozen_returns_and_fail_closed(tmp_path):
    history = report_history(FORWARD)
    assert history == json.loads(SUMMARY.read_bytes())
    assert [r["period"] for r in history["rows"]] == ["1Y", "3Y", "5Y", "Full"]
    assert all(r["end"] == "2026-11-17" < FORWARD for r in history["rows"])
    assert "18.33%" in historical_line(history) and "14.75%" in historical_line(history)
    assert report_history("2026-11-17") is None
    changed = tmp_path / "invalid.json"
    assert report_history(FORWARD, changed) is None
    changed.write_text("{}")
    assert report_history(FORWARD, changed) is None


def test_exact_benchmark_dates_and_filed_cagr():
    study = json.loads((ROOT / "docs/data/combined-backtest.json").read_bytes())
    days = sorted({r["start"] for r in report_history(FORWARD)["rows"]} | {study["end"]})
    spy = dict(dates=days, equity=[100]*len(days), valuation=dict(nativePriceDates=days.copy()),
               basis="adjusted close", interior_filled=0)
    rows = generate(study, spy)["rows"]
    for computed, published in zip(rows, report_history(FORWARD)["rows"], strict=True):
        assert computed["SPY"] == 0
        for key in ("model", "core"):
            assert computed[key] == pytest.approx(published[key], abs=1e-10)
    spy["valuation"]["nativePriceDates"].pop(1)
    with pytest.raises(ValueError, match="benchmark close"):
        generate(study, spy)
    spy["valuation"]["nativePriceDates"] = days
    study["stats"]["combined"]["cagr"] += .01
    with pytest.raises(ValueError, match="filed study"):
        generate(study, spy)
