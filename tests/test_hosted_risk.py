"""Offline risk report guards. Python calendar months are 1-indexed."""
from copy import deepcopy
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from hosted_risk import STRATEGIES, forward, point, encode, decode


def fixture(dates):
    opening,previous,end = dates
    levels = {opening:[100,0,0,0],previous:[101,.7,.3,0]}
    seed = dict(version=1, opening=opening, end=previous, history=levels,
                gap={opening:{}}, beta={opening:[.3,.3]})
    exposure = dict(date=dates,core=[50]*3,sentiment=[30,30,0],thrust=[0]*3,
                    total=[80,80,50],breach=[False]*3)
    release = dict(inception=opening, as_of=end, exposure=exposure, nav=102,
                   strategies={k:dict(inception_pp=v) for k,v in zip(STRATEGIES,[1.4,.6,0])},
                   performance=[dict(start=previous,end=end,model=102/101-1)])
    return seed,release


@pytest.mark.parametrize("dates", [
    ["2026-11-27","2026-11-30","2026-12-01"],
    ["2026-12-30","2026-12-31","2027-01-04"],
])
def test_offline_daily_cache_and_exit(dates):
    seed,release = fixture(dates)
    copy = deepcopy(seed)
    book,cache = forward(decode(encode(seed)),release,{})
    assert seed == copy and cache == {dates[-1]:[102,1.4,.6,0]}
    row = book[dates[-1]]["attribution"]
    assert row["exposure_pct"]["sentiment"] == 0
    assert row["daily_pp"]["sentiment"] == pytest.approx(30/101)
    assert forward(seed,release,cache) == (book,cache)
    cache[dates[-1]] = [102,1.5,.5,0]
    with pytest.raises(ValueError, match="Conflicting"):
        forward(seed,release,cache)


def test_missing_or_revised_return_is_never_filled():
    dates = ["2026-12-23","2026-12-24","2026-12-28"]
    seed,r = fixture(dates)
    r["performance"][0]["model"] = 0.
    with pytest.raises(ValueError, match="period"):
        forward(seed,r,{})
    del seed["history"][dates[1]]
    with pytest.raises(ValueError, match="Incomplete"):
        forward(seed,r,{})
    with pytest.raises(ValueError, match="attribution"):
        point(100,dict(core=1,sentiment=0,thrust=0))


def test_recover_omitted_publication_from_published_aggregate_only():
    import base64,json
    dates = ["2026-12-23","2026-12-24","2026-12-28"]
    seed,r = fixture(dates)
    del seed["history"][dates[1]]
    seed["end"] = dates[0]
    archive = dict(as_of=dates[1],nav=101,strategies={
        k:dict(inception_pp=v) for k,v in zip(STRATEGIES,[.7,.3,0])})
    ledger = Mock()
    versions,blob = Mock(),Mock()
    versions.json.return_value = [{"sha":"version"}]
    blob.json.return_value = {"content":base64.b64encode(json.dumps(archive).encode())}
    ledger.request.side_effect = [versions,blob]
    book,cache = forward(seed,r,{},ledger)
    assert cache[dates[1]] == [101,.7,.3,0]
    assert book[dates[-1]]["nav"]==102
    ledger.write.assert_not_called()
