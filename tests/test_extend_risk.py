"""Report-only simulation and forward boundary checks. Python months are 1-indexed."""
from pathlib import Path
import sys
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from extend_risk import check_bands, link


@pytest.mark.parametrize("dates", [
    ["2026-11-25","2026-11-27","2026-11-30","2026-12-01"],
    ["2026-12-30","2026-12-31","2027-01-04","2027-01-05"],
])
def test_signal_precedes_weekly_fill(dates):
    axis = pd.to_datetime(dates)
    frame = pd.DataFrame(dict(average=[40,29,42,42],desired=[0,0,30,30]),index=axis)
    assert list(check_bands(frame, axis)) == [0,0,30,30]
    frame.loc[axis[2],"desired"] = 60
    with pytest.raises(ValueError,match="schedule"):
        check_bands(frame, axis)


def test_handover_uses_simulated_return_and_booked_closing_position():
    start, opening, end = dates = ["2026-11-24","2026-11-25","2026-11-27"]
    def row(nav, rate, weight):
        parts = dict(core=rate,sentiment=0,thrust=0)
        weights = dict(core=55,sentiment=weight,thrust=0)
        return dict(nav=nav,core_index=nav,attribution=dict(daily_pp=parts,exposure_pct=weights),
                    risk=dict(exposure_pct=sum(weights.values()),breach=False))
    sim = {start:row(200,0,30),opening:row(202,1,29),end:row(202,0,29)}
    booked = {opening:row(100,0,30),end:row(102,2,30)}
    study = dict(start=start,end=start,core_carry=0,sessions=1,
                 curve=dict(dates=[start],core=[100],combined=[400]),
                 exhibit=dict(daily=dict(dates=[start],sentiment=[0],thrust=[0]),
                              exposure=dict(date=[start],core=[55],sentiment=[30],thrust=[0],
                                            total=[85],breach=[False])))
    core = pd.Series([100,101,100],index=pd.to_datetime(dates))
    joined = link(study,sim,booked,core)
    assert joined["curve"]["combined"] == pytest.approx([400,404,412.08])
    assert joined["exhibit"]["exposure"]["sentiment"] == [30,30,30]
    assert link(study,sim,booked,core,use_book=False)["curve"]["combined"][-1] == 404
    assert study["curve"]["dates"] == [start] and booked[opening]["nav"] == 100
    booked[end]["nav"] = 110
    with pytest.raises(ValueError,match="components"):
        link(study,sim,booked,core)
