"""Quarter windows use published USD closes. Pandas months are 1-indexed."""
from datetime import datetime, timezone
from pathlib import Path
import sys
from unittest.mock import Mock

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from hosted_valuation import performance
from matched_performance import matched_returns
from morning_signals import fetch_combined, CombinedPending


@pytest.mark.parametrize("day,period,expected", [
    ("2024-05-31", "3 months", "2024-02-29"),
    ("2024-06-28", "3 months", "2024-03-28"),
    ("2024-04-01", "QTD", "2024-03-28"),
    ("2025-01-02", "QTD", "2024-12-31"),
    ("2025-01-02", "3 months", "2024-10-02"),
])
def test_quarter_anchors(day, period, expected):
    days = pd.bdate_range("2023-12-01", day).difference(pd.to_datetime(["2024-03-29"]))
    series = pd.Series(range(100, 100 + len(days)), index=days)
    nav = dict(zip(days.strftime("%Y-%m-%d"), series, strict=True))
    core = {r["period"]:r for r in matched_returns(series, {"SPY":series.drop(expected)}, include_quarters=True)}
    combined = {r["period"]:r for r in performance(nav)}
    assert core[period]["start"] == combined[period]["start"] == expected
    assert "SPY" not in core[period]
    assert combined[period]["model"] == pytest.approx(nav[day]/nav[expected]-1)
    assert period not in {r["period"] for r in matched_returns(series, {})}


def test_no_partial_forward_quarter_and_eligible_rows_verified(monkeypatch):
    nav = {"2026-11-25":100., "2026-12-23":101., "2026-12-24":102.}
    assert not {"3 months", "QTD"} & {r["period"] for r in performance(nav)}
    nav.update({"2026-12-31":103., "2027-01-04":104.})
    data = dict(version=1, as_of=max(nav), inception=min(nav), nav=104., performance=performance(nav))
    monkeypatch.setattr("morning_signals.signal_lines", lambda *_: [])
    monkeypatch.setattr("morning_signals.requests.get", lambda *a, **k:Mock(json=lambda:data))
    core = pd.Series(list(nav.values()), index=pd.to_datetime(list(nav)))
    required = list(matched_returns(core, {"SPY": core}, include_quarters=True))
    def fetch():
        return fetch_combined(max(nav), datetime.now(timezone.utc),
                              dict(dates=list(nav), equity=list(nav.values())), required_periods=required)
    section = fetch()["combined_performance"]
    assert [row["period"] for row in section["pdf_rows"]] == ["QTD"]
    assert all(row["period"] != "QTD" for row in section["rows"])
    data["performance"] = [r for r in data["performance"] if r["period"] != "QTD"]
    with pytest.raises(CombinedPending, match="matched valuation dates"):
        fetch()
