"""Close the authorised model book without inferring a new trading signal.

Python calendar months are 1-indexed. Session boundaries come from the NYSE.
"""
import base64
from datetime import date, datetime, timedelta, timezone
import json
from math import isfinite
import os
import time
import zlib

import pandas as pd
import requests

from funding_marks import fetch_returns, require
from matched_performance import quarter_anchors
from morning_risk_trial import git_blob
from nyse_sessions import _NYSE, last_completed_session
from valuation_book import mark, closing_exposure, CORE_MARK_TOLERANCE

NAMES = ("core", "sentiment", "thrust")
BASE = "docs/data/combined-model.json"
OUTPUT = "docs/data/combined-valuation.json"
CORE = "docs/data/portfolio-multi-strategy-portfolio.json"


def levels(series, field="equity"):
    dates, values = series["dates"], series[field]
    require(dates == sorted(set(dates)) and len(dates) == len(values), "Ambiguous levels")
    return dict(zip(dates, values))


def positive(values, key):
    value = values[key]
    require(isfinite(value) and value > 0, "Missing valuation")
    return value


def calendar(day):
    d = date.fromisoformat(day)
    axis = [x.isoformat() for x in _NYSE.schedule(start_date=d-timedelta(days=18),
            end_date=d+timedelta(days=12)).index.date]
    i = axis.index(day)
    return axis[i-2:i+2]


def source_for(d, previous, day):
    """Reconcile the core with its published overlapping returns before pricing."""
    earlier, prior, _, following = calendar(day)
    meta, health = d["meta"], d["health"]
    require(previous["day"] == prior and previous["next_close"] == day, "Non-adjacent book")
    require(meta["base_currency"] == "USD" and meta["status"] == "paper"
            and meta["id"] == "multi-strategy-portfolio" and meta["source_repo"] == "phuazz/breadth-thrust-etf"
            and meta["source_commit"] == health["source_commit"]
            and all(health[k] is True for k in ("consistency_ok","reconcile_ok")), "Unverified model")
    require(meta["live_asOf"] == meta["asOf"] == day,
            "Unmatched close")
    equity = d["equity"]
    nav = levels(equity, "model")
    live = equity.get("live")
    if live and live["dates"]:
        require(abs(nav[live["anchor_date"]]-live["anchor_equity"]) < .000002, "Anchor mismatch")
        nav.update(levels(live))
    end = positive(nav, day)
    start = positive(nav, prior)
    daily = end/start-1
    row, = [r for r in d["matched_performance"] if r["period"] == "1 session"]
    require((row["start"],row["end"]) == (prior,day) and abs(daily-row["model"]) <= 1e-10,
                "Mismatched core return")
    opening = previous["core_index"]
    if abs(opening/start-1) > CORE_MARK_TOLERANCE:
        revised = start/positive(nav, earlier)-1
        require(abs(revised-previous["overlap_return"]) <= CORE_MARK_TOLERANCE, "Core restatement needs review")
        opening = start
    anchor = meta["portfolio_anchor"]
    require(anchor <= day, "Future anchor")
    mix, classes = {}, {}
    defensive = shy = 0.
    for row in d["weights"]["rows"]:
        name, weight, kind = row["ticker"], row["weight"],row["assetClass"]
        require(name not in mix and 0 <= weight <= 1 and kind in
                ("Equity","Fixed Income","Commodity","Commodities","Cash","Crypto"), "Invalid core mix")
        mix[name] = weight
        classes[kind] = classes.get(kind, 0.) + weight
        if kind == "Equity" or not weight:
            continue
        if day != anchor:
            data = d["holdings_prices"][name]
            require(data["ccy"] == "USD", "Missing USD conversion")
            prices = levels(data, "close")
            weight *= positive(prices,day)/positive(prices,anchor)*positive(nav,anchor)/end
        defensive += weight
        if name == "SHY":
            shy = weight
    tol = .0000051*len(mix)
    published = d["weights"]["by_asset_class"]
    require(mix and abs(sum(mix.values())-1) <= tol and classes.keys() == published.keys()
            and all(abs(w-published[k]) <= tol for k,w in classes.items())
            and 0 <= defensive <= 1.00001, "Core weights do not reconcile")
    spy = levels(equity["benchmarks"]["SPY"])
    bill = d["pnl"]["1D"]["BIL"]
    bills = levels(equity["benchmarks"]["BIL"])
    require(abs(positive(bills,day)/positive(bills,prior)-1-bill) <= .000006, "Bill return mismatch")
    return dict(day=day, following=following, core_factor=end/opening, core_index=end,
                marked_equity=max(0.,1-defensive), shy_weight=shy, core_mix=mix, bill_return=bill,
                overlap_return=daily, spy=positive(spy,day)/positive(spy,prior)-1)


def permitted(seed, previous, day):
    prior = calendar(day)[1]
    require(previous["day"] == prior and previous["next_close"] == day and seed["day"] <= prior,
            "Missing intervening close")
    if prior == seed["day"]:
        require((date.fromisoformat(prior).isocalendar()[:2] != date.fromisoformat(day).isocalendar()[:2])
                == (previous["next_reason"] == "Weekly reset"), "Missing weekly instruction")
        return
    require(day < seed["first_unknown"] and previous["next_reason"] in ("Carry","Limit repair")
            and date.fromisoformat(prior).isocalendar()[:2] == date.fromisoformat(day).isocalendar()[:2],
            "New signal required")


def performance(navs):
    dates = sorted(navs)
    end = pd.Timestamp(dates[-1])
    windows = {"1 session": pd.Timestamp(dates[-2]), "1 week": end-pd.Timedelta(days=7),
               "1 month": end-pd.DateOffset(months=1),
               **quarter_anchors(end),
               "MTD": end.to_period("M").start_time-pd.Timedelta(days=1),
               "YTD": end.to_period("Y").start_time-pd.Timedelta(days=1),
               "1 year": end-pd.DateOffset(years=1), "Since inception": pd.Timestamp(dates[0])}
    rows = []
    for period, cutoff in windows.items():
        start = next((d for d in reversed(dates) if d <= cutoff.date().isoformat()),None)
        if start:
            rows.append(dict(period=period,start=start,end=dates[-1],
                             model=round(positive(navs,dates[-1])/positive(navs,start)-1,10)))
    return rows


def advance(state, base, dataset, day, blob, get_prices=fetch_returns):
    previous = state["book"]
    permitted(state,previous,day)
    require(base["as_of"] == state["day"] and abs(state["navs"][state["day"]]-base["nav"]) < 1e-7
            and state["navs"][previous["day"]] == previous["nav"], "Checkpoint mismatch")
    src = source_for(dataset,previous,day)
    funding = None
    if previous["balances"]["shy_sold"]:
        funding = get_prices(previous["day"],day)[day]
    book = mark(previous,src,src["spy"],funding)
    book["overlap_return"] = src["overlap_return"]
    point = closing_exposure(book)
    navs = {**state["navs"], day:book["nav"]}
    attr = book["attribution"]
    require(abs(sum(attr["cumulative"].values())-(book["nav"]-100)) < 1e-7,
            "Unreconciled cumulative attribution")
    daily = 100*(book["nav"]/previous["nav"]-1)
    require(abs(sum(attr["daily_pp"].values())-daily) < 1e-7, "Daily attribution differs")
    points = state.get("points", []) + [point]
    exposure = {k:base["exposure"][k]+[x[k] for x in points] for k in point}
    require(exposure["date"] == sorted(navs), "Incomplete exposure history")
    trail = state.get("trail", []) + [dict(day=day,nav=round(book["nav"],8),core_blob=blob)]
    release = dict(version=1, valuation_only=True, as_of=day, inception=base["inception"],
                   next_close=book["next_close"], decision_as_of=base["as_of"],
                   signal_dates=base["signal_dates"], core_blob=blob, trail=trail,
                   core_source=dataset["meta"]["source_commit"], nav=round(book["nav"],8),
                   equity_pct=point["total"], exposure=exposure, performance=performance(navs),
                   strategies={k:dict(equity_pct=point[k],daily_pp=round(attr["daily_pp"][k],8),
                                      inception_pp=round(attr["cumulative"][k],8)) for k in NAMES})
    return dict(state,book=book,navs=navs,trail=trail,points=points,release=release)


def check_release(release, base, day, blob):
    """A mark is never a new signal or authority to trade."""
    prior = base["as_of"]
    require(base["version"] == 1 and prior == base["signal_dates"]["thrust"]
            and all(date.fromisoformat(base["signal_dates"][k]) <= date.fromisoformat(prior) for k in NAMES),
            "Missing signal date")
    require(release["version"] == 1 and release["valuation_only"] is True and release["as_of"] == day
            and prior == release["decision_as_of"] < day and release["core_blob"] == blob
            and release["inception"] == base["inception"] and release["signal_dates"] == base["signal_dates"]
            and release["next_close"] == calendar(day)[-1] and "target_pct" not in release,
            "Mismatched valuation source")
    axis = [d.isoformat() for d in _NYSE.schedule(start_date=prior,end_date=day).index.date]
    trail = release["trail"]
    require([prior]+[r["day"] for r in trail] == axis and trail[-1]["core_blob"] == blob
            and trail[-1]["nav"] == release["nav"] and all(isfinite(r["nav"]) and r["nav"] > 0 for r in trail),
            "Invalid marks")
    last = trail[-2]["nav"] if len(trail)>1 else base["nav"]
    parts = release["strategies"]
    require(all("target_pct" not in parts[k] for k in NAMES)
            and release["exposure"]["date"] == base["exposure"]["date"] + axis[1:]
            and abs(release["exposure"]["total"][-1]-release["equity_pct"]) < 1e-7,
            "Invalid valuation exposure")
    r, = [r for r in release["performance"] if r["period"] == "1 session"]
    require(r["start"] == axis[-2] and abs(r["model"]-(release["nav"]/last-1)) < 1e-8
            and abs(sum(parts[k]["daily_pp"] for k in NAMES)-100*r["model"]) < 1e-6
            and abs(sum(parts[k]["inception_pp"] for k in NAMES)-(release["nav"]-100)) < 1e-6
            and abs(sum(parts[k]["equity_pct"] for k in NAMES)-release["equity_pct"]) < 1e-6,
            "Invalid attribution")


def get_file(ledger, path):
    response = ledger.request("GET", "/contents/"+path, params={"ref":"main"})
    if response.status_code == 404 and path == OUTPUT:
        return {}, None
    response.raise_for_status()
    obj = response.json()
    return json.loads(base64.b64decode(obj["content"])), obj["sha"]


def continue_book(ledger, seed, base, dataset, day, blob, *, dry=False):
    from cryptography.fernet import Fernet
    require(seed["day"] == base["as_of"] and seed["base"] == base, "Publication and authority differ")
    cipher = Fernet(seed["key"].encode())
    name = "valuation-"+seed["day"]
    receipt, sha = ledger.read(name)
    state = json.loads(cipher.decrypt(receipt["token"].encode())) if receipt else seed["state"]
    public, old_sha = get_file(ledger, OUTPUT)
    require(public.get("as_of","") <= day, "Newer valuation exists")
    if state["book"]["day"] != day:
        require(public.get("as_of","") <= state["book"]["day"], "Unreconciled previous valuation")
        state = advance(state,base,dataset,day,blob)
        check_release(state["release"],base,day,blob)
        if not dry:
            token = cipher.encrypt(json.dumps(state,allow_nan=False).encode()).decode()
            ledger.write(name,{"status":"marked","token":token},sha)
    release = state["release"]
    check_release(release,base,day,blob)
    if public.get("as_of") == day:
        require(public == release, "Published valuation differs")
    elif not dry:
        # Recheck both heads after pricing. Use a conditional write on the public summary.
        require(get_file(ledger,BASE)[0] == base, "Signal publication changed")
        latest = ledger.request("GET","/contents/"+CORE,params={"ref":"main"})
        latest.raise_for_status()
        require(latest.json()["sha"] == blob, "Core changed during valuation")
        payload = dict(message="Publish verified combined valuation "+day,branch="main",
                       content=base64.b64encode((json.dumps(release,indent=2,allow_nan=False)+"\n").encode()).decode())
        if old_sha:
            payload["sha"] = old_sha
        response = ledger.request("PUT","/contents/"+OUTPUT,json=payload)
        response.raise_for_status()
        require(get_file(ledger,OUTPUT)[0] == release, "Publication read-back failed")
    return release


def ensure_deployed(ledger, release):
    """Legacy Pages does not reliably build after an Actions token push."""
    from morning_report import PAGE
    def visible():
        response = requests.get(PAGE+"data/combined-valuation.json",
                                params={"check":time.time_ns()}, timeout=8)
        return response.ok and response.json() == release
    if visible():
        return
    latest = ledger.request("GET","/pages/builds/latest")
    if not latest.ok or latest.json().get("status") not in ("queued","building"):
        build = ledger.request("POST","/pages/builds")
        build.raise_for_status()
    for _ in range(8):
        time.sleep(5)
        if visible():
            return
    raise ValueError("Waiting for deployed valuation")


def verify_booked(seed, d, day, rates):
    """Reprice the most recent session without writing either ledger."""
    before = seed["verify_open"]
    require(before["day"] == calendar(day)[1], "Unexpected diagnostic opening date")
    src = source_for(d,before,day)
    row = mark(before,src,src["spy"],rates.get(day))
    diff = (row["nav"]-seed["base"]["nav"])/before["nav"]
    require(abs(diff) <= CORE_MARK_TOLERANCE, "Diagnostic return differs from the booked close")
    return diff*10000


def run():
    from deliver_morning import GitHubLedger, freshness, URL
    from source_revision import resolve_snapshot, changed_files
    from config import load_registry
    now = datetime.now(timezone.utc)
    day = last_completed_session(now).isoformat()
    ledger = GitHubLedger()
    base, _ = get_file(ledger,BASE)
    require(base["as_of"] <= day, "Future publication")
    secret = os.environ.get("COMBINED_MARK_SEED","")
    dry = os.environ.get("VERIFY_ONLY") == "true"
    if not secret:
        require(not dry, "No checkpoint")
        print("No private checkpoint. Normal signal publication required.")
        return
    seed = json.loads(zlib.decompress(base64.urlsafe_b64decode(secret)))
    require(seed["base"] == base and seed["day"] == base["as_of"], "Private checkpoint differs")
    if base["as_of"] == day:
        print("Private checkpoint matches the published close",day)
        if dry:
            # Exercise the full public price path and private-state encryption without writing.
            from cryptography.fernet import Fernet
            f = Fernet(seed["key"].encode())
            require(f.decrypt(f.encrypt(b"test")) == b"test","Private state unavailable")
            rates = fetch_returns(calendar(day)[1],day)
            require(isfinite(rates[day]),"Funding unavailable")
            print("Read-only funding and continuation checks passed")
            if "verify_open" in seed:
                r = requests.get(URL,params={"verification":now.isoformat()},timeout=45)
                r.raise_for_status()
                d = r.json()
                require(not freshness(d,now), "Core not ready for hosted replay")
                diff = verify_booked(seed,d,day,rates)
                print(f"Hosted replay matched {day} within {abs(diff):.6f} bp. No writes.")
            else:
                print("Latest close needs a separate restatement review for replay.")
        return
    r = requests.get(URL,params={"mark_check":now.isoformat()},timeout=45)
    r.raise_for_status()
    d = r.json()
    source = load_registry("multi-strategy-portfolio")["source"]
    require(not freshness(d,now) and not changed_files(d["meta"],resolve_snapshot(source),source),
            "Waiting for published core")
    release = continue_book(ledger,seed,base,d,day,git_blob(r.content),dry=dry)
    if not dry:
        ensure_deployed(ledger,release)
    print("Verified combined valuation", day, "read only" if dry else "published")


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        # Do not expose the private state in logs. A blocked valuation must still
        # reach the existing delivery gate for the independent delay notices.
        import traceback
        location = next((f.name for f in reversed(traceback.extract_tb(exc.__traceback__))
                         if f.filename.endswith(("funding_marks.py","hosted_valuation.py","valuation_book.py"))
                         and f.name != "require"),"other")
        print(f"::warning::Combined valuation held for verification ({location}, {type(exc).__name__})")
        if os.environ.get("VERIFY_ONLY") == "true":
            raise SystemExit(1)
