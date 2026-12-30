"""Only isolated archived observations may supplement risk and performance."""
from pathlib import Path
import sys
from copy import deepcopy
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from report_sessions import restore, ARCHIVES
from test_hosted_risk import fixture, forward


@pytest.mark.parametrize("dates", [
    ["2026-11-30","2026-12-01","2026-12-02"],
    ["2026-12-30","2026-12-31","2027-01-04"],
    ["2026-12-23","2026-12-24","2026-12-28"],
])
def test_archive_is_dated_and_cannot_overwrite_marks(dates):
    start, day, after = dates
    archive = dict(ARCHIVES[0], start=start, close=day, following=after)
    benchmarks = {key:dict(dates=[start,after], equity=[archive[key][0],3.0],
                           valuation=dict(nativePriceDates=[start,after])) for key in ("SPY","AOR","BIL")}
    eq = dict(dates=[start,after], model=[archive["model"][0]+.000003,2.8], benchmarks=benchmarks)
    original = deepcopy(eq)
    result = restore(dict(equity=eq), [archive])
    assert eq == original and restore(result,[archive]) is result
    assert result["equity"]["dates"] == dates
    assert result["equity"]["model"][1] == pytest.approx(eq["model"][0]*archive["model"][1]/archive["model"][0])
    assert result["equity"]["model"][2] == 2.8
    for k,b in result["equity"]["benchmarks"].items():
        assert b["valuation"]["nativePriceDates"] == b["dates"] == dates
        assert b["equity"][1] == pytest.approx(archive[k][1])
    with pytest.raises(ValueError, match="native"):
        bad = deepcopy(eq)
        bad["benchmarks"]["SPY"]["valuation"]["nativePriceDates"] = [start]
        restore(dict(equity=bad),[archive])
    with pytest.raises(ValueError, match="starting levels"):
        restore(dict(equity=dict(eq,model=[2.,2.8])),[archive])


def test_replay_cannot_overwrite_an_existing_close():
    dates = ["2026-12-24","2026-12-28","2026-12-29"]
    seed,release = fixture(dates)
    seed["end"] = dates[0]
    seed["replayed"] = {dates[1]:seed["history"].pop(dates[1])}
    book, cache = forward(seed,release,{})
    assert book[dates[1]]["nav"] == 101
    forward(seed,release,cache)
    with pytest.raises(ValueError,match="Conflicting"):
        forward(seed,release,{dates[1]:[101,.8,.2,0]})
    with pytest.raises(ValueError,match="Unexpected"):
        forward(dict(seed,replayed={dates[2]:cache[dates[2]]}),release,{})
