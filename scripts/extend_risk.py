"""Private risk insert only. Extend the frozen simulation in memory, never the booked ledger.
Python months are 1-indexed. Use US close dates throughout.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from matched_performance import published_nav, series
from nyse_sessions import _NYSE
from rolling_risk import STRATEGIES, build, require, study_trends

PORTFOLIO = "portfolio-multi-strategy-portfolio.json"
ROOT = Path(__file__).resolve().parents[1]
FROZEN_SIGNAL = "910a0bfc5df494767115f83098acb9f6952a5404"


def blob(repo, rev, name):
    return subprocess.check_output(["git", "-C", str(repo), "show", rev+":"+name])


def sentiment(repo, rev):
    raw = blob(repo, rev, "index.html").split(b'"weekly_overlay":', 1)[1]
    w = json.JSONDecoder().raw_decode(raw.lstrip().decode())[0]
    return pd.DataFrame({k:w[k] for k in ("average","desired")}, index=pd.to_datetime(w["dates"]))


def check_bands(frame, axis):
    """Apply only the second-last session reading of the preceding exchange week."""
    band = frame.desired.reindex(axis)
    require(band.isin([0,30,60]).all(), "Missing or invalid sentiment band")
    for i in range(2, len(axis)):
        reset = axis[i].isocalendar()[:2] != axis[i-1].isocalendar()[:2]
        value = frame.average.at[axis[i-2]]
        require(np.isfinite(value), "Missing prior signal")
        expected = (60 if value < 30 else 30 if value < 41.5 else 0) if reset else band.iloc[i-1]
        require(band.iloc[i] == expected, "Sentiment change outside approved schedule")
    return band


def replay(engine, crowd, data, study, book):
    """Replay the archived gap and check the overlap using the dated model decisions."""
    sys.path.insert(0, str(engine.resolve()))
    from model_book import mark, closing_exposure
    from watch import triggers, domestic_panel, positions

    first, last = min(book), max(book)
    require(study["end"] == "2026-11-17" and first == "2026-11-25", "Unexpected historical boundary")
    require(all(study["exhibit"]["exposure"][k][-1] == 0 for k in STRATEGIES[1:]),
            "Initial state would discard positions")
    closes = _NYSE.schedule(start_date="2026-11-12", end_date=last).index
    axis = closes[closes >= study["end"]]
    old = sentiment(crowd, FROZEN_SIGNAL)
    current = sentiment(crowd, "HEAD")
    band = check_bands(current, closes)
    require(old.desired.reindex(closes[closes <= first]).equals(band.loc[:first]),
            "Revised signal at simulation boundary")
    inputs = pd.read_parquet(engine/"private/us_constituent_inputs.parquet").loc[:last]
    require(inputs.index.intersection(axis).equals(axis), "Missing domestic closes")
    changes = inputs[["SPY","SHY"]].astype(float).reindex(closes).pct_change(fill_method=None)
    require(np.isfinite(changes.loc[axis]).all().all(), "Missing ETF return")
    for signal in triggers(domestic_panel(inputs).score):
        entry, _, exit_i, _ = positions(inputs.index, signal, months=5)
        require(not inputs.index[entry:exit_i].intersection(axis).size, "Rebuild with breadth positions")
    # This extension starts with a flat overlay and ends before any new breadth position.
    # Dated holdings and the opening vintage supply the six previously uncovered returns.
    opening = book[first]
    def archive(rev):
        return json.loads(blob(ROOT, rev, "docs/data/"+PORTFOLIO))
    base = archive(opening["core_revision"])
    core = published_nav(base["equity"])
    require(core.at[pd.Timestamp(first)] == opening["core_index"], "Different opening core vintage")
    snapshots = [(pd.Timestamp(anchor), archive(rev)) for anchor,rev in
                 [("2026-11-16","78b3639"), ("2026-11-23","d83dfc4")]]
    bills = data["equity"]["benchmarks"]["BIL"]
    bill = series(bills["dates"], bills["equity"]).reindex(closes).pct_change(fill_method=None)
    require(np.isfinite(bill.loc[axis]).all(), "Missing funding history")
    simulated, prior, check = {}, None, None
    errors = []
    for i, t in enumerate(axis):
        day = t.date().isoformat()
        row = book.get(day)
        following = row["next_close"] if row else axis[i+1].date().isoformat()
        if row:
            require(row["next_request"] == 0 and row["balances"]["future"] == 0
                    and row["balances"]["cash"] == 0, "Funding or breadth regime changed")
            eq = row["core_equity"]/row["balances"]["core"]
            mix = row["core_mix"]
            # All overlap resets have surplus Treasury capacity. Confirm against actual
            # funding and reject a change of regime instead of assuming full substitution.
            shy = mix.get("SHY", 0)
            index = row["core_index"]
            bridge = row.get("core_restatement")
            prev = bridge["revised_index"] if bridge else (prior["core_index"] if prior else index)
            rev = row["core_revision"]
            approved = row["next_band"]
            if day != last:
                require(approved == band.at[pd.Timestamp(following)], "Different dated sentiment decision")
        else:
            anchor, snapshot = max((a,p) for a,p in snapshots if a <= t)
            weights = snapshot["weights"]["rows"]
            mix = {k["ticker"]:k["weight"] for k in weights}
            marked = {}
            for k in weights:
                if k["assetClass"] != "Equity":
                    name = k["ticker"]
                    prices = snapshot["holdings_prices"][name]
                    px = series(prices["dates"], prices["close"])
                    marked[name] = mix[name]*px.at[t]/px.at[anchor]*core.at[anchor]/core.at[t]
            eq, shy = 1-sum(marked.values()), marked["SHY"]
            index, prev = core.at[t], core.at[closes[closes.get_loc(t)-1]]
            bridge, rev, approved = None, opening["core_revision"], band.at[axis[i+1]]
        src = dict(observed_close=day, execution_close=following, marked_equity=eq, shy_weight=shy,
                   core_index=index, prior_index=prev, core_revision=rev, core_restatement=bridge,
                   crowd_revision=row["crowd_revision"] if row else FROZEN_SIGNAL,
                   core_mix=mix, effective_pct=band.at[t], approved_pct=approved, bill_return=bill.at[t])
        def close(previous, start):
            return mark(src, previous, 0, 0, changes.SPY.at[t], changes.SHY.at[t], inception=start)
        prior = simulated[day] = close(prior, study["end"])
        closing_exposure(prior)
        require(prior["balances"]["future"] == 0, "Unexpected synthetic financing")
        if row:
            check = close(check, first)
            closing_exposure(row)
            errors.append(abs(check["nav"]/row["nav"]-1)*10000)
            require(check["reason"] == row["reason"] and errors[-1] < .1,
                    f"Forward replay mismatch on {day} ({errors[-1]:.4f} bp)")
    return simulated, inputs.SPY.astype(float), max(errors)


def link(study, simulated, book, standalone, *, use_book=True):
    """Chain returns only. The opening allocation changes the next session's exposure."""
    result = {k:study[k] for k in ("start","end","sessions","core_carry")}
    curve = result["curve"] = {k:list(study["curve"][k]) for k in ("dates","core","combined")}
    daily = {k:list(study["exhibit"]["daily"][k]) for k in ("dates","sentiment","thrust")}
    exposure = deepcopy(study["exhibit"]["exposure"])
    result["exhibit"] = dict(daily=daily, exposure=exposure)
    opening = min(book)
    require(min(simulated) == study["end"] < opening and max(book) == max(simulated),
            "Incomplete simulation overlap")
    require(set(book) == {d for d in simulated if d >= opening}, "Missing forward close")
    for day in sorted(simulated)[1:]:
        prev = curve["dates"][-1]
        source = book if use_book and day > opening else simulated
        row = source[day]
        rate = row["nav"]/source[prev]["nav"]-1
        parts = row["attribution"]["daily_pp"]
        require(abs(sum(parts.values())/100-rate) < 1e-9, "Inconsistent return components")
        nav = curve["combined"][-1]
        for k in STRATEGIES[1:]:
            daily[k].append(daily[k][-1]+nav*parts[k]/100)
        daily["dates"].append(day)
        curve["dates"].append(day)
        curve["combined"].append(nav*(1+rate))
        core_rate = (standalone.at[pd.Timestamp(day)]/standalone.at[pd.Timestamp(prev)]
                     if day > opening else row["core_index"]/source[prev]["core_index"])
        curve["core"].append(curve["core"][-1]*core_rate)
        closing = book[day] if use_book and day >= opening else row
        exposure["date"].append(day)
        exp = closing["attribution"]["exposure_pct"]
        for k in STRATEGIES:
            exposure[k].append(exp[k])
        exposure["total"].append(closing["risk"]["exposure_pct"])
        exposure["breach"].append(closing["risk"]["breach"])
    points = {k:daily[k][-1] for k in STRATEGIES[1:]}
    points["core"] = curve["combined"][-1]-100-sum(points.values())
    result.update(attribution=points, sessions=len(curve["dates"]), end=curve["dates"][-1])
    return result


def extend(engine, crowd, folder):
    def read(path):
        return json.loads(path.read_bytes())
    data = read(folder/PORTFOLIO)
    release = read(folder/"combined-model.json")
    study = read(folder/"combined-backtest.json")
    book = read(engine/"private/combined_model_closes.json")
    z = build(data, release, book)
    simulated, spy, error = replay(engine, crowd, data, study, book)
    standalone = published_nav(data["equity"])
    linked = study_trends(data, link(study, simulated, book, standalone), spy)
    shadow = study_trends(data, link(study, simulated, book, standalone, use_book=False), spy)
    first, last = min(book), max(book)
    entry = next(d for d in sorted(simulated) if simulated[d]["attribution"]["exposure_pct"]["sentiment"] > 0)
    require(entry < first and simulated[entry]["reason"] == "Weekly reset" and simulated[entry]["fee"] > 0,
            "Unexpected sentiment entry or missing turnover costs")
    linked.update(frozen_end=pd.Timestamp(study["end"]), handover=pd.Timestamp(first), entry=pd.Timestamp(entry),
                  sim_return=simulated[last]["nav"]/simulated[first]["nav"]-1,
                  forward_return=book[last]["nav"]/book[first]["nav"]-1,
                  replay_error=error, sim_beta=shadow["beta"].combined.iloc[-1],
                  sim_share=shadow["shares"].sentiment.iloc[-1])
    return z, linked


def checkpoint(engine, crowd, folder):
    """Build the one-time private aggregate archive. No prices, trades or account data."""
    from hosted_risk import encode, point
    z, linked = extend(engine, crowd, folder)
    study = json.loads((folder/"combined-backtest.json").read_bytes())
    book = json.loads((engine/"private/combined_model_closes.json").read_bytes())
    simulated, _, _ = replay(engine, crowd, json.loads((folder/PORTFOLIO).read_bytes()), study, book)
    dates = sorted(simulated)
    hand = min(book)
    gap = {}
    for day in dates:
        if day > hand:
            break
        row = simulated[day]
        gap[day] = dict(nav=row["nav"], core_index=row["core_index"],
                        attribution={k:row["attribution"][k] for k in ("daily_pp","exposure_pct")},
                        risk=dict(exposure_pct=row["risk"]["exposure_pct"], breach=bool(row["risk"]["breach"])))
    return encode(dict(version=1, opening=hand, end=max(book), gap=gap,
                       entry=str(linked["entry"].date()), overlap=linked["sim_return"],
                       beta={str(t.date()):[round(r.combined,9),round(r.core,9)]
                             for t,r in linked["beta"].loc[:hand].iterrows()},
                       history={d:point(r["nav"],r["attribution"]["cumulative"]) for d,r in book.items()}))


if __name__ == "__main__":
    from risk_page import draw
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--crowd", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=ROOT/"docs/data")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    z, linked = extend(args.engine, args.crowd, args.data)
    draw(z, args.output, linked)
