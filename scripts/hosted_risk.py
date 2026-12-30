"""Daily combined risk. Only public close aggregates enter the persistent cache.
Python calendar months are 1-indexed. No desktop engine or price feed is used here.
"""
import base64
import json
import os
from pathlib import Path
import zlib

import numpy as np
import pandas as pd

from extend_risk import link
from matched_performance import published_nav
from nyse_sessions import _NYSE
from rolling_risk import STRATEGIES, build, require, study_trends, six_month_panel

ROOT = Path(__file__).resolve().parents[1]
CACHE = "risk-public-closes-v1"


def encode(data):
    raw = json.dumps(data, separators=(",",":"), allow_nan=False).encode()
    return base64.b64encode(zlib.compress(raw, 9)).decode()


def decode(value):
    data = json.loads(zlib.decompress(base64.b64decode(value.strip(), validate=True)))
    require(data["version"] == 1 and min(data["history"]) == data["opening"]
            and max(data["history"]) == data["end"] and max(data["gap"]) == data["opening"]
            and max(data["beta"]) == data["opening"], "Invalid risk checkpoint")
    return data


def point(nav, totals):
    # Since-inception contributions are in points on an opening NAV of 100.
    values = [nav, *(totals[k] for k in STRATEGIES)]
    require(np.isfinite(values).all() and nav > 0 and abs(sum(values[1:])+100-nav) < 5e-7,
            "Combined NAV and attribution differ")
    return values


def public_point(release):
    return point(release["nav"], {k:release["strategies"][k]["inception_pp"] for k in STRATEGIES})


def recover(ledger, missing, history):
    """Recover published intervening closes after an outage, without inventing a price."""
    for path in ("docs/data/combined-model.json","docs/data/combined-valuation.json"):
        if not missing:
            break
        response = ledger.request("GET", "/commits", params={"sha":"main","path":path,"per_page":32})
        response.raise_for_status()
        for version in response.json():
            r = ledger.request("GET", "/contents/"+path, params={"ref":version["sha"]})
            if r.status_code == 404:
                continue
            r.raise_for_status()
            snapshot = json.loads(base64.b64decode(r.json()["content"]))
            day = snapshot.get("as_of")
            if day in missing:
                history[day] = public_point(snapshot)
                missing.remove(day)
            if not missing or (day and day < min(missing)):
                break
    require(not missing, "Missing published combined attribution")


def forward(seed, release, cache, ledger=None):
    day = release["as_of"]
    dates = release["exposure"]["date"]
    require(day >= seed["end"] and release["inception"] == seed["opening"]
            and dates == list(_NYSE.schedule(start_date=seed["opening"],end_date=day).index.strftime("%Y-%m-%d")),
            "Invalid forward calendar")
    require(all(seed["end"] < t <= day for t in cache), "Unexpected cached close")
    history = {**seed["history"], **cache}
    # An approved private replay can book intervening closes without issuing
    # intermediate releases. Never overwrite a public or previously cached point.
    for t, row in seed.get("replayed", {}).items():
        require(seed["end"] < t < day and t in dates and len(row) == 4,
                "Unexpected replayed session")
        point(row[0], dict(zip(STRATEGIES, row[1:], strict=True)))
        if t in history:
            require(np.allclose(history[t],row,atol=1e-7,rtol=0), "Conflicting replayed close")
        else:
            history[t] = row
    latest = public_point(release)
    if day in history:
        require(np.allclose(history[day],latest,atol=1e-7,rtol=0), "Conflicting booked close")
    else:
        history[day] = latest
    missing = set(dates)-history.keys()
    if missing and ledger:
        recover(ledger, missing, history)
    require(set(history) == set(dates), "Incomplete booked history")
    book = {}
    for i,d in enumerate(dates):
        nav,*cumulative = history[d]
        point(nav,dict(zip(STRATEGIES,cumulative)))
        require(i or (abs(nav-100)<1e-7 and max(map(abs,cumulative))<1e-7), "Invalid opening")
        daily = {k:100*(v-history[dates[i-1]][j+1])/history[dates[i-1]][0] if i else 0.
                 for j,(k,v) in enumerate(zip(STRATEGIES,cumulative))}
        x = release["exposure"]
        book[d] = dict(day=d,nav=nav,attribution=dict(daily_pp=daily,
                       exposure_pct={k:x[k][i] for k in STRATEGIES}),
                       risk=dict(exposure_pct=x["total"][i],breach=x["breach"][i]))
    for r in release["performance"]:
        require(r["end"] == day and abs(nav/book[r["start"]]["nav"]-1-r["model"]) < 1e-7,
                "Published period differs from forward ledger")
    return book, {d:history[d] for d in dates if d > seed["end"]}


def calculate(data, release, seed, cache, ledger=None):
    book, updated = forward(seed,release,cache,ledger)
    z = build(data,release,book)
    original = json.loads((ROOT/"docs/data/combined-backtest.json").read_bytes())
    linked = link(original, {**book,**seed["gap"]}, book, published_nav(data["equity"]))
    archived = pd.DataFrame.from_dict(seed["beta"],orient="index",columns=["combined","core"])
    archived.index = pd.to_datetime(archived.index)
    s = study_trends(data, linked, archived_beta=archived)
    s["linked"] = linked
    s.update(handover=pd.Timestamp(seed["opening"]), entry=pd.Timestamp(seed["entry"]),
             frozen_end=pd.Timestamp(original["end"]), overlap_end=pd.Timestamp(seed["end"]),
             sim_return=seed["overlap"],forward_return=book[seed["end"]]["nav"]/100-1)
    s["six_month"] = six_month_panel(s,linked,data["equity"]["benchmarks"]["SPY"])
    dates = sorted(book)
    start = book[dates[-21]]["nav"]
    pnl = sum(book[t]["attribution"]["daily_pp"]["sentiment"]*book[prev]["nav"]/start
              for prev,t in zip(dates[-21:-1],dates[-20:]))
    combined = book[dates[-1]]["nav"]/start-1
    z["sentiment_pp"] = pnl
    z["combined_return"] = combined
    return z,s,updated


def attach(report, data, release, ledger, out, *, dry=False):
    from risk_page import draw, email_beta_image
    seed = decode(os.environ["MORNING_RISK_HISTORY"])
    existing,sha = ledger.read(CACHE)
    cache = existing["rows"] if existing else {}
    z,s,updated = calculate(data,release,seed,cache,ledger)
    require(report["nav_date"] == release["as_of"], "Different risk and report dates")
    from combined_attribution import complete, frozen
    complete(report,data,s["linked"],seed["opening"])
    report["backtest_attribution"] = frozen(json.loads((ROOT/"docs/data/combined-backtest.json").read_bytes()))
    draw(z,out/"combined-risk.pdf",s)
    panel = s["six_month"]
    snap = panel["snapshot"]
    require(all(abs(snap[k] - release["exposure"][k][-1]/100) < 1e-7
                for k in ("sentiment", "thrust")), "Beta snapshot differs from closing overlays")
    report["risk_update"] = [
        f"Estimated beta now {snap['combined']:.2f} (63-session core {snap['core']:.2f}, "
        f"sentiment {snap['sentiment']:+.2f}, breadth {snap['thrust']:+.2f}). "
        f"Realised 63-session beta {panel['beta'].combined.iloc[-1]:.2f}.",
        f"20-session sentiment contribution {z['sentiment_pp']:+.2f} pp of {z['combined_return']:+.2%}, "
        f"{z['shares'].sentiment:.1%} of variance.",
    ]
    report["beta_image"] = email_beta_image(s["six_month"])
    if updated != cache and not dry:
        ledger.write(CACHE, {"status":"verified","rows":updated},sha)
