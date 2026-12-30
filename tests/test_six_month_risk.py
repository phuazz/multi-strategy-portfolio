"""Rolling chart and mail integrity. Python calendar months are 1-indexed."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from morning_mime import compose, inline_parts, verify_message
from nyse_sessions import _NYSE
from risk_page import email_risk_panel
from render_morning import risk_digest
from rolling_risk import six_month_panel


def sample(end):
    dates = _NYSE.schedule(start_date="2025-10-01",end_date=end).index
    shock = np.cos(np.arange(len(dates))) * .01
    loading = np.ones(len(dates)) * .3
    loading[-63:] = .7
    labels = list(dates.strftime("%Y-%m-%d"))
    def levels(b):
        return list(100*np.cumprod(1+shock*b))
    linked = dict(curve=dict(dates=labels,core=levels(.3),combined=levels(loading)))
    study = dict(end=dates[-1],handover=dates[-21],
                 beta=pd.DataFrame(dict(combined=loading,core=.3),index=dates),
                 closing=pd.DataFrame(dict(core=.6,sentiment=.3,thrust=0.),index=dates))
    spy = dict(dates=labels,equity=levels(1),valuation=dict(nativePriceDates=labels.copy()))
    return study,linked,spy


@pytest.mark.parametrize("end,start",[
    ("2026-08-31","2026-02-27"),  # Shorter month ends on Saturday.
    ("2027-01-04","2026-07-02"),  # Observed holiday and weekend at the anniversary.
])
def test_prior_close_and_independent_beta(end,start):
    study,linked,spy = sample(end)
    panel = six_month_panel(study,linked,spy)
    assert panel["start"]==pd.Timestamp(start)
    assert panel["count"]==len(_NYSE.schedule(start_date=start,end_date=end))-1
    assert panel["equity"].combined.iloc[-1]==pytest.approx(.9)
    assert panel["full"].core==pytest.approx(.3)
    assert .3 < panel["full"].combined < .7
    assert panel["beta"].combined.iloc[-1]==pytest.approx(.7)


def test_estimate_uses_closing_overlay_without_rewriting_realised_beta():
    study,linked,spy = sample("2026-12-29")
    close=study["end"]
    for sentiment,thrust,expected in [(.3,.1,.7),(0.,.1,.4),(0.,0.,.3)]:
        study["closing"].loc[close,["sentiment","thrust"]]=[sentiment,thrust]
        panel=six_month_panel(study,linked,spy)
        assert panel["snapshot"]["combined"]==pytest.approx(expected)
        assert panel["beta"].combined.iloc[-1]==pytest.approx(.7)
    study["closing"].loc[close,"sentiment"]=np.nan
    with pytest.raises(ValueError,match="Incomplete"):
        six_month_panel(study,linked,spy)


@pytest.mark.parametrize("end",["2026-08-31","2027-01-04"])
def test_each_close_uses_its_own_core_and_overlays(end):
    study,linked,spy=sample(end)
    closing=study["closing"]
    cut=study["handover"]
    # Deliberately vary the historical estimates on both sides of the handover.
    study["beta"].loc[:cut,"core"]=.25
    closing.loc[:cut,"sentiment"]=0.
    closing.loc[cut,"thrust"]=.1
    closing.iloc[-2:,closing.columns.get_loc("sentiment")]=0.
    panel=six_month_panel(study,linked,spy)
    curve=panel["beta"].ex_ante
    assert len(curve)==panel["count"]+1
    assert curve.index.equals(panel["equity"].index)
    expected=study["beta"].core+closing.sentiment+closing.thrust
    np.testing.assert_allclose(curve,expected.loc[curve.index])
    assert curve.loc[cut]==pytest.approx(.35)
    assert list(curve.tail(3))==pytest.approx([.6,.3,.3])
    assert curve.iloc[-1]==panel["snapshot"]["combined"]
    closing.loc[study["end"],"sentiment"]=.4
    revised=six_month_panel(study,linked,spy)["beta"].ex_ante
    pd.testing.assert_series_equal(curve.iloc[:-1],revised.iloc[:-1])
    assert revised.iloc[-1]==pytest.approx(.7)
    closing.loc[cut,"thrust"]=np.nan
    with pytest.raises(ValueError,match="Incomplete"):
        six_month_panel(study,linked,spy)


def test_missing_or_disagreeing_series():
    study,linked,spy=sample("2026-12-24")
    study["beta"].iloc[-1,0]=.2
    with pytest.raises(ValueError,match="Latest rolling"):
        six_month_panel(study,linked,spy)
    spy["valuation"]["nativePriceDates"].pop(-90)
    with pytest.raises(ValueError,match="Missing six-month"):
        six_month_panel(study,linked,spy)


def test_risk_panel_metrics_strategy_and_two_chart_round_trip():
    panel=six_month_panel(*sample("2026-12-24"))
    z=dict(day=panel["end"],metrics=dict(combined=dict(beta=.6,vol=.135,tracking=.1),
           core=dict(beta=.3,vol=.09,tracking=.16)),
           exposure=dict(core=.60,sentiment=.28,thrust=0.),
           shares=dict(core=.55,sentiment=.45,thrust=0.),
           forward=dict(levels=pd.DataFrame([dict(core=.60,sentiment=.30,thrust=0.,total=.90)]),
                        beta=dict(core=.32,sentiment=.28,thrust=0.)))
    risk=email_risk_panel(z,panel)
    assert [m[1] for m in risk["metrics"]]==['0.60','0.60','13.5%','10.0%']
    assert risk["rows"][1]==['Crowd Sentiment','30.0%','28.0%','0.280','45.0%']
    assert risk["rows"][-1]==['Combined','90.0%','88.0%','0.600','100.0%']
    beta,equity=risk["charts"]
    assert '0.70' in beta["alt"] and '90.0%' in equity["alt"]
    assert 'simulated' in risk["caption"]
    html,lines=risk_digest(risk,['Model assumptions','Return contribution'])
    assert html.count('<img ')==2 and html.count('class="risk-stat"')==4
    assert all(' | '.join(row) in lines for row in risk['rows'])
    verify_message("\n".join(lines),html,b"%PDF")
    for bad in (html.replace(equity['src'],beta['src']),html+html,
                f'<img src="{beta["src"]}">'):
        with pytest.raises(ValueError,match="distinct beta and equity"):
            inline_parts(bad,'duplicate')
    with pytest.raises(ValueError,match="Invalid"):
        inline_parts('<img src="data:image/png;base64,?">','bad')
    with pytest.raises(ValueError,match="Mismatched"):
        email_risk_panel(dict(z,day=panel["start"]),panel)


def test_notice_keeps_plain_and_html_without_attachments():
    msg=compose("Pending","<p>Pending</p>",None,"<test@portfolio.invalid>")
    assert [p.get_content_type() for p in msg.walk()]==["multipart/alternative","text/plain","text/html"]
