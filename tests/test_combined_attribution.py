"""Matched period and historical allocation checks. Python months are 1-indexed."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
from combined_attribution import complete, frozen, STRATEGIES, summarise
from render_morning import period_label, combined_email, excess


@pytest.mark.parametrize("days",[
    ["2026-11-27","2026-11-30","2026-12-01"],
    ["2026-12-30","2026-12-31","2027-01-04"]])
def test_handover_preserves_matched_periods(days):
    start,opening,end=days
    week=dict(period="1 week",start=start,end=end,model=.01,SPY=.02)
    day=dict(period="1 session",start=opening,end=end,model=.02,SPY=.01)
    booked=dict(day,model=.03)
    section=dict(rows=[booked],pdf_rows=[],note="")
    report=dict(nav_date=end,performance=[day,week],combined_performance=section)
    linked=dict(curve=dict(dates=days,combined=[200,220,226.6]),
                exhibit=dict(daily=dict(dates=days,sentiment=[10,15,17.2],thrust=[8,7,7])))
    complete(report,{},linked,opening)
    one,long=section["rows"]
    assert one["model"]==.03 and period_label(one)=="1D"
    assert one["sentiment"]==pytest.approx(.01)
    assert long["model"]==pytest.approx(.133) and period_label(long)=="1W*"
    assert long["sentiment"]==pytest.approx(.036) and long["thrust"]==pytest.approx(-.005)
    assert excess(long).text=="+11.30pp"
    html,plain=combined_email(section,report['performance'])
    assert html.count('<table')==1 and html.count('scope="row"')==2
    assert 'Combined<br>excess' in html and 'Core<br>excess' in html
    assert any('1D | ' in line and line.endswith('+3.00% | +2.00% | +1.00% | +2.00 | +1.00') for line in plain)
    assert any('1W* | ' in line and line.endswith('+13.30% | +1.00% | +2.00% | +11.30 | -1.00') for line in plain)
    for invalid_peer,reason in [(dict(day,start=start),'dates'),(dict(day,SPY=.02),'benchmark')]:
        with pytest.raises(ValueError,match=reason):
            combined_email(section,[invalid_peer,week])
    assert all("Includes simulation" in value for value in [html," ".join(plain)])
    for invalid in [[],[dict(booked,model=.04)],[dict(booked,SPY=.011)],[booked,week]]:
        report["combined_performance"]=dict(rows=invalid)
        with pytest.raises(ValueError):
            complete(report,{},linked,opening)


def test_frozen_backtest_reconciles_independently():
    study=json.loads((ROOT/"docs/data/combined-backtest.json").read_bytes())
    stats=frozen(study)
    rows=stats["rows"]
    assert stats["count"]==len(study["curve"]["dates"])-1
    for field in ("contribution","beta","share"):
        assert sum(rows[k][field] for k in STRATEGIES)==pytest.approx(rows["combined"][field],abs=1e-7)
    for k in STRATEGIES:
        assert rows[k]["contribution"]==pytest.approx(study["attribution"][k]/100)
    assert rows["sentiment"]["beta"]==pytest.approx(.212239,abs=1e-6)
    assert rows["sentiment"]["share"]==pytest.approx(.252969,abs=1e-6)
    study["curve"]["combined"][-1]+=1
    with pytest.raises(ValueError,match="another study"):
        frozen(study)


def test_component_beta_and_risk_share_are_signed():
    days=["2026-12-30","2026-12-31","2027-01-04","2027-01-05"]
    px=pd.Series([100.,103,101,105],index=pd.to_datetime(days))
    ref=dict(dates=days,equity=list(px),valuation=dict(nativePriceDates=days))
    points=px.to_numpy()-100
    stats=dict(cagr=.1,mean=95)
    study=dict(start=days[0],end=days[-1],sessions=4,core_carry=0,
               curve=dict(dates=days,combined=list(px)),
               exhibit=dict(daily=dict(dates=days,sentiment=list(-points/5),thrust=[0]*4),
                            exposure=dict(date=days,sentiment=[30]*4)),
               attribution=dict(core=6,sentiment=-1,thrust=0),
               stats=dict(matched=stats,sentiment_matched=stats))
    rows=summarise(study,px,ref)["rows"]
    assert np.allclose([rows[k]["beta"] for k in STRATEGIES],[1.2,-.2,0])
    assert rows["sentiment"]["share"]==pytest.approx(-.2)
    with pytest.raises(ValueError,match="Complete study"):
        summarise(study,px.iloc[1:],ref)
