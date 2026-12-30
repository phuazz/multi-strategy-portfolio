"""Synthetic authorised positions. Python calendar months are 1-indexed."""
from datetime import date
import json
from unittest.mock import Mock

import pandas as pd
import pytest

import hosted_valuation as hv
from funding_marks import distributions, verified_price, funding_returns
from valuation_book import mark
from morning_signals import fetch_combined, CombinedPending


def book():
    return dict(day="2026-12-23", next_close="2026-12-24", next_reason="Carry",
                nav=100., core_index=2., core_mix={"A":1.}, overlap_return=0.,
                balances=dict(core=100., spot=10., shy_sold=10., future=20., cash=0.),
                next_request=0, next_band=30, risk={"breach":False},
                attribution=dict(sentiment_cash=0., sentiment_fraction=1.,
                                 cumulative=dict(core=0., sentiment=0., thrust=0.)))


def inputs():
    return dict(day="2026-12-24", following="2026-12-28", core_factor=1.01,
                core_index=2.02, core_mix={"A":1.}, bill_return=.0001,
                marked_equity=.6, shy_weight=.1)


@pytest.mark.parametrize("move",[-.023,0.,.041])
@pytest.mark.parametrize("cash",[-.5,0.,.7])
def test_independent_futures_cash_and_financing(move,cash):
    prev, src = book(), inputs()
    prev["day"] = "2026-12-24"
    prev["next_close"] = src["day"] = "2026-12-28"
    src["following"] = "2026-12-29"
    prev["balances"].update(core=100-cash,cash=cash)
    prev["attribution"]["sentiment_cash"] = cash
    prev["attribution"]["sentiment_fraction"] = .65
    close = mark(prev,src,move,.002)
    days = (date.fromisoformat(src["day"])-date.fromisoformat(prev["day"])).days
    assert days == 4
    borrow = .0001 + .005 * days/365
    variation = 20*(move-borrow)
    cash_income = cash*(borrow if cash<0 else .0001)
    # An index future contributes only variation to NAV. Its notional affects exposure.
    expected = 100+(100-cash)*.01 + 10*(move-.002) + variation + cash_income
    assert close["nav"] == pytest.approx(expected, abs=1e-10)
    assert close["balances"]["cash"] == pytest.approx(cash+cash_income+variation)
    assert close["balances"]["future"] == pytest.approx(20*(1+move))
    assert close["risk"]["exposure_pct"] == pytest.approx(100*((100-cash)*1.01*.6+30*(1+move))/expected)
    assert sum(close["attribution"]["daily_pp"].values()) == pytest.approx(expected-100)
    assert close["fee"] == 0


def test_reset_exits_future_after_earning_the_day_and_charges_external_turnover():
    prev,src = book(),inputs()
    prev.update(next_band=0, next_reason="Weekly reset")
    row = mark(prev,src,.02,.001)
    gross = 101+10*(.02-.001)+20*(.02-.0001-.005/365)
    # Solve N = gross - 0.001 * ((N-101) + sold spot + restored funding + closed future).
    net = (gross+.001*(101-10.2-10.01-20.4))/1.001
    assert row["nav"] == pytest.approx(net,abs=1e-10)
    assert row["fee"] == pytest.approx(gross-net)
    assert row["balances"]["future"] == 0
    assert sum(row["attribution"]["costs"].values()) == pytest.approx(gross-net)
    with pytest.raises(ValueError):
        mark(prev,src,.02,None)


def test_distribution_ex_date_and_corroborated_half_cent():
    html = '<tr><td class="_ws-colExDate">Dec 01, 2026</td><td class="_ws-colTotalDistribution">$0.252420</td></tr>'
    payments = distributions(html)
    schedule = hv._NYSE.schedule(start_date="2026-11-30",end_date="2026-12-02")
    daily = pd.DataFrame({"Close":[81.53,81.13,81.11],"Adj Close":[81.012268,80.864746,80.844818],
                          "Dividends":[0,.252,0],"Stock Splits":[0,0,0]},index=schedule.index)
    bars = pd.DataFrame(index=schedule.market_close, data={"Open":[81.53,81.13,81.105]})
    bars["Close"] = bars["Open"]
    early = bars.copy()
    early.index -= pd.Timedelta(minutes=5)
    bars = pd.concat([bars,early])
    actual = funding_returns(schedule,daily,bars,payments)
    assert actual["2026-12-01"] == pytest.approx(81.13/(81.53-.25242)-1)
    assert actual["2026-12-02"] == pytest.approx(81.105/81.13-1)
    assert verified_price(81.43,81.38,81.38) == 81.43
    assert verified_price(81.11,81.10,81.105) == 81.11
    with pytest.raises(ValueError):
        funding_returns(schedule,daily,bars,{})
    with pytest.raises(ValueError):
        distributions(html+html.replace("252420","252430"))


def test_no_inferred_signal_after_a_week_or_possible_entry():
    prev = book()
    seed = dict(day="2026-12-22",first_unknown="2026-12-28")
    hv.permitted(seed,prev,"2026-12-24")
    with pytest.raises(ValueError):
        hv.permitted(dict(seed,first_unknown="2026-12-24"),prev,"2026-12-24")
    prev.update(day="2026-12-24",next_close="2026-12-28")
    with pytest.raises(ValueError):
        hv.permitted(dict(seed,first_unknown="2027-01-05"),prev,"2026-12-28")
    prev["next_reason"]="Weekly reset"
    hv.permitted(dict(seed,day=prev["day"]),prev,"2026-12-28")
    assert hv.calendar("2027-01-04")[1] == "2026-12-31"
    assert hv.calendar("2026-12-01")[1] == "2026-11-30"


def dataset():
    days = ["2026-12-22","2026-12-23","2026-12-24"]
    return dict(meta=dict(asOf=days[-1],live_asOf=days[-1],portfolio_anchor=days[-1],
                          base_currency="USD",source_commit="abc",status="paper",
                          id="multi-strategy-portfolio",source_repo="phuazz/breadth-thrust-etf"),
                health=dict(source_commit="abc",consistency_ok=True,reconcile_ok=True),
                matched_performance=[dict(period="1 session",start=days[1],end=days[2],model=.01)],
                pnl={"1D":{"BIL":.0001}},
                weights=dict(rows=[dict(ticker="A",weight=1.,assetClass="Equity")],by_asset_class={"Equity":1}),
                equity=dict(dates=days,model=[2.,2.,2.02],benchmarks=dict(
                    SPY=dict(dates=days,equity=[100.,100.,101.]),
                    BIL=dict(dates=days,equity=[100.,100.,100.01]))))


def test_restatement_and_corrupt_cash_return_are_blocked():
    d = dataset()
    d["equity"]["model"][1] = 2.001
    d["matched_performance"][0]["model"] = 2.02/2.001-1
    with pytest.raises(ValueError, match="restatement"):
        hv.source_for(d,book(),"2026-12-24")
    d["equity"]["model"][0] = 2.001
    assert hv.source_for(d,book(),"2026-12-24")["core_factor"] == 2.02/2.001
    d["pnl"]["1D"]["BIL"] = .004
    with pytest.raises(ValueError, match="Bill"):
        hv.source_for(d,book(),"2026-12-24")


def test_isolated_publication_and_read_only_retry(monkeypatch):
    from cryptography.fernet import Fernet
    prev = book()
    day, start = prev["next_close"], prev["day"]
    prev["balances"].update(spot=0.,shy_sold=0.)
    base = dict(version=1,as_of=start,inception=start,nav=100,next_close=day,
                exposure={k:[start if k=="date" else 0] for k in ("date","core","sentiment","thrust","total","breach")},
                signal_dates=dict.fromkeys(hv.NAMES,start),target_pct=90,equity_pct=90,
                strategies={k:{"target_pct":30} for k in hv.NAMES})
    state = dict(book=prev,day=start,first_unknown="2026-12-30",navs={start:100.})
    seed = dict(day=start,state=state,base=base,key=Fernet.generate_key().decode())
    d = dataset()
    ledger = Mock()
    ledger.read.return_value = (None,None)
    monkeypatch.setattr(hv,"get_file",lambda *a: ({},None))
    result = hv.continue_book(ledger,seed,base,d,day,"c",dry=True)
    ledger.write.assert_not_called()
    assert "balances" not in json.dumps(result) and "target_pct" not in json.dumps(result)
    with pytest.raises(ValueError):
        hv.check_release(result,base,day,"other")
    with pytest.raises(ValueError):
        hv.check_release(dict(result,nav=99),base,day,"c")
    monkeypatch.setattr(hv,"get_file",lambda *a: (result,"prev"))
    ledger.read.return_value=({"token":Fernet(seed["key"].encode()).encrypt(
        json.dumps(hv.advance(state,base,d,day,"c")).encode()).decode()},"state")
    assert hv.continue_book(ledger,seed,base,d,day,"c") == result
    ledger.write.assert_not_called()
    ledger.request.assert_not_called()
    def get(url,**kwargs):
        return Mock(json=lambda:result if "valuation" in url else base)
    monkeypatch.setattr(hv.requests,"get",get)
    def report(blob):
        return fetch_combined(day,hv.datetime.now(hv.timezone.utc),d["equity"]["benchmarks"]["SPY"],
                              required_periods=d["matched_performance"],core_blob=blob)
    assert report("c")["combined_performance"]["rows"][0]["model"] == result["performance"][0]["model"]
    assert "pending" in report("c")["combined_signals"][0]
    with pytest.raises(CombinedPending):
        report("wrong")


def test_encrypted_checkpoint_recovery_after_interrupted_publication(monkeypatch):
    from cryptography.fernet import Fernet
    prev = book()
    prev["balances"].update(spot=0.,shy_sold=0.)
    day,start=prev["next_close"],prev["day"]
    base = dict(version=1,as_of=start,inception=start,nav=100,next_close=day,
                exposure={k:[start if k=="date" else 0] for k in ("date","core","sentiment","thrust","total","breach")},
                signal_dates=dict.fromkeys(hv.NAMES,start))
    seed = dict(day=start,base=base,key=Fernet.generate_key().decode(),
                state=dict(book=prev,day=start,first_unknown="2026-12-30",navs={start:100.}))
    store = {}
    class Ledger:
        def read(self,name):
            return store.get(name),None
        def write(self,name,value,sha):
            assert name not in store and "balances" not in json.dumps(value)
            store[name] = value
        def request(self,verb,path,**kwargs):
            if verb=="GET":
                return Mock(json=lambda:{"sha":"c"})
            assert verb=="PUT" and path=="/contents/"+hv.OUTPUT
            if "interrupted" not in store:
                store["interrupted"]=True
                raise TimeoutError
            store[hv.OUTPUT]=json.loads(hv.base64.b64decode(kwargs["json"]["content"]))
            return Mock()
    monkeypatch.setattr(hv,"get_file",lambda ledger,path: (base if path==hv.BASE else store.get(path,{}),None))
    args=Ledger(),seed,base,dataset(),day,"c"
    with pytest.raises(TimeoutError):
        hv.continue_book(*args)
    release=hv.continue_book(*args)
    assert release==store[hv.OUTPUT] and "balances" not in json.dumps(release)
    assert hv.continue_book(*args)==release
    with pytest.raises(ValueError):
        hv.continue_book(*args[:-1],"revised")


def test_pages_readback_is_required(monkeypatch):
    ledger=Mock()
    ledger.request.return_value.json.return_value={"status":"built"}
    monkeypatch.setattr(hv.time,"sleep",lambda seconds: None)
    responses=iter([{}, {}, {"as_of":"ready"}])
    monkeypatch.setattr(hv.requests,"get",lambda *a,**k:Mock(ok=True,json=lambda:next(responses)))
    hv.ensure_deployed(ledger,{"as_of":"ready"})
    ledger.request.assert_called_with("POST","/pages/builds")
    monkeypatch.setattr(hv.requests,"get",lambda *a,**k:Mock(ok=False))
    with pytest.raises(ValueError,match="deployed"):
        hv.ensure_deployed(ledger,{"as_of":"ready"})


def test_read_only_reprice_uses_prior_instructions_and_rejects_a_different_nav():
    before, d = book(), dataset()
    day = before["next_close"]
    src = hv.source_for(d,before,day)
    expected = mark(before,src,src["spy"],.0002)["nav"]
    seed = dict(verify_open=before,base={"nav":expected})
    assert hv.verify_booked(seed,d,day,{day:.0002}) == pytest.approx(0)
    seed["base"]["nav"] += .01
    with pytest.raises(ValueError,match="Diagnostic return"):
        hv.verify_booked(seed,d,day,{day:.0002})


def test_run_checks_upstream_changes_before_advancing(monkeypatch):
    """A same-day replay never reaches the live source comparison."""
    import base64
    import zlib
    import source_revision
    import deliver_morning

    base = {"as_of":"2026-12-23"}
    seed = {"day":base["as_of"],"base":base}
    monkeypatch.setenv("COMBINED_MARK_SEED", base64.urlsafe_b64encode(
        zlib.compress(json.dumps(seed).encode())).decode())
    monkeypatch.setenv("VERIFY_ONLY","true")
    monkeypatch.setattr(hv,"last_completed_session",lambda now:date.fromisoformat("2026-12-24"))
    monkeypatch.setattr(hv,"get_file",lambda *args:(base,"sha"))
    monkeypatch.setattr(deliver_morning,"GitHubLedger", Mock())
    monkeypatch.setattr(deliver_morning,"freshness",lambda *a:[])
    response = Mock(content=b"example")
    response.json.return_value = {"meta":{"source_blobs":{"nav":"old"}}}
    monkeypatch.setattr(hv.requests,"get",Mock(return_value=response))
    snapshot = {"files":{"nav":"new"}}
    monkeypatch.setattr(source_revision,"resolve_snapshot",lambda source:snapshot)
    continuation = Mock()
    monkeypatch.setattr(hv,"continue_book",continuation)
    monkeypatch.setattr(hv,"ensure_deployed",Mock(side_effect=AssertionError("Dry run attempted publication")))
    with pytest.raises(ValueError,match="Waiting for published core"):
        hv.run()
    continuation.assert_not_called()
    snapshot["files"]["nav"] = "old"
    hv.run()
    continuation.assert_called_once()
    assert continuation.call_args.kwargs["dry"]
