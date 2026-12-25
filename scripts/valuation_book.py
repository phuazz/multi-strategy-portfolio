"""Accounting for already authorised paper positions. No signal calculation."""
from datetime import date
from math import isclose, isfinite

from funding_marks import require

FEE = .001
CORE_MARK_TOLERANCE = .00001


def amounts(s, equity_weight):
    nav = s["core"] + s["spot"] - s["shy_sold"] + s["cash"]
    equity = s["core"]*equity_weight + s["spot"] + s["future"]
    if not (isfinite(nav) and nav > 0 and isfinite(equity)):
        raise ValueError("Invalid combined NAV or exposure")
    return nav,equity


def trim(nav,equity):
    pct = 100*equity/nav
    breach = pct > 150 + 1e-10
    return dict(exposure_pct=pct,breach=breach,
                trim_pct=pct-145 if breach else 0.,trim_units=equity-1.45*nav if breach else 0.)


def weights(core_eq,band,thrust):
    room = max(0.,145-core_eq)
    mood = min(band,room)
    add = min(thrust,room-mood)
    return mood,add


def closing_exposure(row):
    parts = row["attribution"]["exposure_pct"]
    nav, balances, risk = row["nav"], row["balances"], row["risk"]
    core = 100 * row["core_equity"] / nav
    overlays = 100 * (balances["spot"] + balances["future"]) / nav
    if not (isclose(parts["core"], core, abs_tol=1e-8)
            and isclose(parts["sentiment"] + parts["thrust"], overlays, abs_tol=1e-8)
            and isclose(core + overlays, risk["exposure_pct"], abs_tol=1e-8)
            and risk["breach"] == (risk["exposure_pct"] > 150 + 1e-10)):
        raise ValueError("Closing equity allocation differs from marked holdings or limit rule")
    return dict(date=row["day"], core=round(core, 8), sentiment=round(parts["sentiment"], 8),
                thrust=round(parts["thrust"], 8), total=round(risk["exposure_pct"], 8), breach=bool(risk["breach"]))


def attribution(previous, before, after, core_equity, sentiment_fraction, fee, nav, cash_rate=0.):
    """Attribute actual pooled P&L. Internal ownership transfers incur no transaction cost."""
    names = ("core","sentiment","thrust")
    zero = dict.fromkeys(names,0.)
    pnl, costs = zero.copy(),zero.copy()
    overlay = after["spot"] + after["future"]
    exposure = dict(core=core_equity,sentiment=sentiment_fraction*overlay,
                    thrust=(1-sentiment_fraction)*overlay)
    prior_fraction = sentiment_fraction
    sentiment_cash = 0.
    if previous:
        old = previous["balances"]
        prior = previous["attribution"]
        prior_fraction = prior["sentiment_fraction"]
        pnl["core"] = before["core"]-old["core"]
        cash_interest = old["cash"]*cash_rate
        variation = before["cash"]-old["cash"]-cash_interest
        sentiment_cash = prior["sentiment_cash"]*(1+cash_rate)+prior_fraction*variation
        pooled = before["spot"]-old["spot"]-(before["shy_sold"]-old["shy_sold"])+variation
        pnl["sentiment"] = prior_fraction*pooled+prior["sentiment_cash"]*cash_rate
        pnl["thrust"] = (1-prior_fraction)*pooled+(old["cash"]-prior["sentiment_cash"])*cash_rate
        costs["core"] = FEE*abs(after["core"]-before["core"])
        for instrument in ("spot","shy_sold","future"):
            change = after[instrument]-before[instrument]
            if change == 0:
                continue
            sent = sentiment_fraction*after[instrument]-prior_fraction*before[instrument]
            # Only the owner trading in the direction of the external fill bears its cost.
            sent_external = min(abs(change),max(0.,sent if change>0 else -sent))
            costs["sentiment"] += FEE*sent_external
            costs["thrust"] += FEE*(abs(change)-sent_external)
        if abs(sum(costs.values())-fee)>1e-8:
            raise ValueError("Attributed costs do not match the external trades")
    for k in names:
        pnl[k] -= costs[k]
    cumulative = {k:pnl[k]+(previous["attribution"]["cumulative"][k] if previous else 0.) for k in names}
    if abs(sum(pnl.values())-(nav-(previous["nav"] if previous else 100.)))>1e-8 or abs(sum(cumulative.values())-(nav-100))>1e-7:
        raise ValueError("Strategy contributions do not reconcile to combined NAV")
    return dict(exposure_pct={k:100*v/nav for k,v in exposure.items()},
                daily_pp={k:100*v/previous["nav"] for k,v in pnl.items()} if previous else None,
                cumulative=cumulative if previous else zero, costs=costs, sentiment_fraction=sentiment_fraction,
                sentiment_cash=sentiment_cash if after is before else 0.)



def mark(previous, source, spy, funding):
    """Mark carried exposure, then settle only instructions authorised before this close."""
    day = source["day"]
    require(previous["next_close"] == day and previous["day"] < day, "Unexpected close")
    old = previous["balances"]
    opening, _ = amounts(old, 0)
    require(isclose(opening, previous["nav"], rel_tol=0, abs_tol=1e-8), "Opening NAV differs")
    eq = source["marked_equity"]
    require(0 <= eq <= 1 and 0 <= source["shy_weight"] <= 1-eq+1e-6, "Invalid marked weights")
    require(isfinite(spy) and spy > -1 and abs(source["bill_return"]) < .05,
            "Invalid equity or financing mark")
    # Python months are 1-indexed. The synthetic future earns the total return
    # less the bill rate and 50 bp annual financing on the opening notional.
    days = (date.fromisoformat(day) - date.fromisoformat(previous["day"])).days
    loan = source["bill_return"] + .005 * days / 365
    rate = source["bill_return"] if old["cash"] >= 0 else loan
    s = old.copy()
    s["cash"] += old["cash"] * rate + old["future"] * (spy - loan)
    s["future"] *= 1 + spy
    s["spot"] *= 1 + spy
    s["core"] *= source["core_factor"]
    if old["shy_sold"]:
        require(funding is not None and isfinite(funding) and funding > -1, "Missing funding mark")
        s["shy_sold"] *= 1 + funding
    before = s
    nav, _ = amounts(before, eq)
    reason = previous["next_reason"]
    if reason == "Carry" and source["core_mix"] != previous["core_mix"]:
        reason = "Core rebalance"
    require(reason in {"Carry", "Weekly reset", "Breadth transition", "Limit repair", "Core rebalance"},
            "Unknown instruction")
    fee = 0.
    fraction = previous["attribution"]["sentiment_fraction"]
    if reason != "Carry":
        post = nav
        mood, add = weights(100*eq, previous["next_band"], previous["next_request"])
        existing = before["spot"] + before["future"]
        for _ in range(20):
            overlay = post*(mood+add)/100
            if reason == "Core rebalance":
                overlay = min(existing, max(0., (1.50-eq)*post))
            if previous["risk"]["breach"]:
                if reason == "Limit repair":
                    overlay = existing
                overlay = min(overlay, existing, max(0., (1.45-eq)*post))
            spot = min(overlay, source["shy_weight"]*post)
            future = overlay-spot
            turnover = (abs(post-before["core"]) + abs(spot-before["spot"])
                        + abs(spot-before["shy_sold"]) + abs(future-before["future"]))
            fee = FEE * turnover
            if abs(post-(nav-fee)) <= 1e-14*nav:
                break
            post = nav-fee
        else:
            raise ValueError("Cost-adjusted sizing failed")
        s = dict(core=post, spot=spot, shy_sold=spot, future=future, cash=0.)
        budget = existing*fraction if reason in ("Core rebalance","Limit repair") else mood*post/100
        fraction = min(overlay,budget)/overlay if overlay else 0.
    marked, exposure = amounts(s, eq)
    require(abs(nav-fee-marked) <= 1e-9*nav and all(s[k]>=0 for k in ("spot","future","core","shy_sold")),
            "Holdings do not reconcile")
    attr = attribution(previous, before, s, s["core"]*eq, fraction, fee, marked, rate)
    risk = trim(marked, exposure)
    return dict(day=day, nav=marked, balances=s, fee=fee, reason=reason, risk=risk,
                core_index=source["core_index"], core_mix=source["core_mix"],
                core_equity=s["core"]*eq, attribution=attr, next_close=source["following"],
                next_band=previous["next_band"], next_request=previous["next_request"],
                next_reason="Limit repair" if risk["breach"] else "Carry")
