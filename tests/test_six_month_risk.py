"""Rolling chart and mail integrity. Python calendar months are 1-indexed."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from morning_mime import compose, inline_parts, verify_message
from nyse_sessions import _NYSE
from risk_page import email_beta_image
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


def test_missing_or_disagreeing_series():
    study,linked,spy=sample("2026-12-24")
    study["beta"].iloc[-1,0]=.2
    with pytest.raises(ValueError,match="Latest rolling"):
        six_month_panel(study,linked,spy)
    spy["valuation"]["nativePriceDates"].pop(-90)
    with pytest.raises(ValueError,match="Missing six-month"):
        six_month_panel(study,linked,spy)


def test_inline_chart_round_trip():
    image=email_beta_image(six_month_panel(*sample("2026-12-24")))
    assert '0.70' in image["alt"] and 'simulation' in image["alt"]
    html=f'<img src="{image["src"]}" alt="{image["alt"]}">'
    verify_message(image["alt"]+"\n"+image["caption"],html,b"%PDF")
    with pytest.raises(ValueError,match="one inline"):
        inline_parts(html+html,'duplicate')
    with pytest.raises(ValueError,match="Invalid"):
        inline_parts('<img src="data:image/png;base64,?">','bad')


def test_notice_keeps_plain_and_html_without_attachments():
    msg=compose("Pending","<p>Pending</p>",None,"<test@portfolio.invalid>")
    assert [p.get_content_type() for p in msg.walk()]==["multipart/alternative","text/plain","text/html"]
