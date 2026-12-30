"""Realised USD risk for a private report preview. Never splice the study into the book.

Pandas and Python calendar months are 1-indexed. All windows end on a close.
"""
import numpy as np
import pandas as pd

from matched_performance import published_nav, series
from nyse_sessions import _NYSE

STRATEGIES = ("core", "sentiment", "thrust")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def matched_days(core, spy):
    sessions = _NYSE.schedule(start_date=core.index[0], end_date=core.index[-1]).index
    levels = pd.DataFrame(dict(core=core, spy=spy)).reindex(sessions)
    returns = levels.pct_change(fill_method=None).iloc[1:]
    return returns.replace([np.inf, -np.inf], np.nan).dropna()


def rolling(frame, n):
    x, y = frame["core"], frame["spy"]
    rx, ry = x.rolling(n), y.rolling(n)
    variance = ry.var()
    cov = rx.cov(y)
    beta = cov / variance.where(variance > 1e-16)
    share = cov * beta / rx.var().where(rx.var() > 1e-16)
    return pd.DataFrame(dict(beta=beta, vol=rx.std()*np.sqrt(252),
                             tracking=(x-y).rolling(n).std()*np.sqrt(252),
                             share=share), index=frame.index)


def attribution(parts, combined):
    """Sum of signed daily cross-products equals the window variance denominator."""
    require(parts.index.equals(combined.index) and np.isfinite(parts.values).all()
            and np.isfinite(combined.values).all()
            and np.allclose(parts.sum(axis=1), combined, atol=1e-9, rtol=0),
            "Daily strategy contributions do not reconcile")
    centred = combined-combined.mean()
    total = centred.dot(centred)
    require(total > 1e-16, "Undefined risk shares")
    daily = (parts-parts.mean()).mul(centred, axis=0)/total
    shares = daily.sum()
    require(abs(shares.sum()-1) < 1e-6, "Risk shares do not reconcile")
    return daily, shares


def forward_panel(frame, parts, release):
    market = frame["spy"]
    beta = parts.apply(lambda s:s.cov(market)/market.var())
    require(abs(beta.sum()-frame.combined.cov(market)/market.var()) < 1e-7,
            "Strategy betas do not reconcile")
    short = frame[["combined","core"]].rolling(10).cov(market).div(
        market.rolling(10).var(),axis=0).iloc[9:]
    require(np.isfinite(short.values).all(), "Undefined 10-session beta")
    levels = pd.DataFrame(release["exposure"]).set_index("date").tail(21)
    levels.index = pd.to_datetime(levels.index)
    require(levels.index[1:].equals(frame.index) and
            np.isfinite(levels[["total",*STRATEGIES]].values).all() and
            np.allclose(levels[list(STRATEGIES)].sum(axis=1), levels.total, rtol=0, atol=1e-6),
            "Exposure dates or totals disagree")
    target = None
    if release.get("action") == "reset" and not release.get("valuation_only"):
        next_close = pd.Timestamp(release["next_close"])
        require(next_close > levels.index[-1], "Invalid next target date")
        target = (next_close, release["strategies"]["sentiment"]["target_pct"]/100)
    return dict(beta=beta, short=short, levels=levels[["total",*STRATEGIES]]/100, target=target)


def build(dataset, release, book):
    day = dataset["meta"]["live_asOf"]
    eq = dataset["equity"]
    core = published_nav(eq)
    b = eq["benchmarks"]["SPY"]
    spy = series(b["dates"], b["equity"])
    observed = b["valuation"]["nativePriceDates"]
    spy = spy.loc[spy.index.isin(pd.to_datetime(observed))]
    health = dataset["health"]
    ancillary = health["level"] == "warn" and health.get("dashboard_only_history_warnings")
    require((health["level"] == "ok" or ancillary) and day == str(core.index[-1].date())
            and day == release["as_of"] == max(book), "Unverified or mismatched close")
    returns = matched_days(core, spy)
    end = pd.Timestamp(day)
    require(len(returns) >= 273 and returns.index[-1] == end, "Missing risk history")
    start = end - pd.DateOffset(years=3)
    charts = {n:rolling(returns, n).loc[start:] for n in (63, 252)}
    require(all(np.isfinite(c.iloc[-22:].values).all() for c in charts.values()),
            "Insufficient history or undefined market beta")
    dates = sorted(book)
    expected = _NYSE.schedule(start_date=release["inception"], end_date=day).index
    require(dates == list(expected.strftime("%Y-%m-%d")) == release["exposure"]["date"]
            and all(book[d]["day"] == d for d in dates), "Incomplete forward record")
    nav = series(dates, [book[d]["nav"] for d in dates])
    require(abs(nav.iloc[-1]-release["nav"]) < 1e-7 and abs(nav.iloc[0]-100) < 1e-7,
            "Different forward NAV")
    require(len(nav) >= 21 and expected[-20:].equals(returns.index[-20:]),
            "Need 20 consecutive matched forward returns")
    window = expected[-20:]
    parts = pd.DataFrame([{k:book[d]["attribution"]["daily_pp"][k]/100 for k in STRATEGIES}
                          for d in dates[-20:]], index=window)
    combined = nav.pct_change(fill_method=None).loc[window]
    for k in STRATEGIES:
        require(abs(parts[k].iloc[-1]*100-release["strategies"][k]["daily_pp"]) < 1e-7,
                "Different published attribution")
    daily, shares = attribution(parts, combined)
    frame = returns.loc[window].assign(combined=combined)
    market = frame["spy"]
    require(market.var() > 1e-16, "Undefined short-window beta")
    metrics = {name:dict(beta=r.cov(market)/market.var(), vol=r.std()*np.sqrt(252),
                         tracking=(r-market).std()*np.sqrt(252))
               for name,r in frame.items()}
    # Exposure is measured before each return. It is neither capital invested nor risk.
    exposure = {k:np.mean(release["exposure"][k][-21:-1])/100 for k in STRATEGIES}
    require(np.isfinite(list(exposure.values())).all()
            and abs(sum(exposure.values())-np.mean(release["exposure"]["total"][-21:-1])/100)<1e-7,
            "Opening exposures do not reconcile")
    return dict(day=end, start=nav.index[-21], charts=charts, metrics=metrics, exposure=exposure,
                forward=forward_panel(frame, parts, release),
                daily=daily, shares=shares, count=len(nav)-1, observations=len(charts[63].dropna()),
                opening=dates[0], opening_sentiment=release["exposure"]["sentiment"][0]/100, excluded=int(len(_NYSE.schedule(
                    start_date=returns.index[-252], end_date=end))-252))


def study_spy(axis, reference, local):
    """Use one continuous return source for every session. Never drop a gap inside a window."""
    if local is None:
        local = reference
    local = local.loc[local.index.isin(axis)]
    levels = series(local.index, local.values).reindex(axis)
    require(levels.notna().all(), "Complete study SPY history required")
    observed = reference.reindex(axis).pct_change(fill_method=None).dropna()
    # Cross-check adjusted returns, since historical price levels can be rebased.
    require(len(observed) > 0 and np.allclose(
        levels.pct_change(fill_method=None).loc[observed.index], observed, rtol=0, atol=1e-5),
        "Study SPY return mismatch")
    return levels


def study_trends(dataset, study, local_spy=None, archived_beta=None):
    """Read the existing after-cost study. No strategy replay or synthetic forward dates."""
    curve, exhibit = study["curve"], study["exhibit"]
    dates = curve["dates"]
    require(dates == exhibit["daily"]["dates"] == exhibit["exposure"]["date"]
            and len(dates) == study["sessions"] and dates[0] == study["start"]
            and dates[-1] == study["end"], "Study axes disagree")
    nav = series(dates, curve["combined"])
    axis = nav.index
    require(axis.equals(_NYSE.schedule(start_date=axis[0], end_date=axis[-1]).index),
            "Study missing a scheduled close")
    # Daily exhibit values are cumulative NAV points, including financing and turnover.
    points = pd.DataFrame({k:exhibit["daily"][k] for k in ("sentiment", "thrust")}, index=axis)
    points["core"] = nav-100-points.sum(axis=1)
    for k in STRATEGIES:
        require(abs(points[k].iloc[0]) < 1e-6 and
                abs(points[k].iloc[-1]-study["attribution"][k]) < 1e-5,
                "Study attribution does not reconcile")
    parts = points.diff().div(nav.shift(), axis=0).iloc[1:]
    r = nav.pct_change(fill_method=None).iloc[1:]
    require(np.isfinite(parts.values).all() and np.allclose(parts.sum(axis=1), r, atol=1e-10, rtol=0),
            "Study daily P&L mismatch")
    variance = r.rolling(63).var()
    shares = parts.rolling(63).cov(r).div(variance.where(variance > 1e-16), axis=0).iloc[62:]
    require(np.isfinite(shares.values).all() and np.allclose(shares.sum(axis=1), 1, rtol=0, atol=1e-7),
            "Study variance shares do not reconcile")
    exp = pd.DataFrame({k:exhibit["exposure"][k] for k in STRATEGIES}, index=axis)/100
    require(np.isfinite(exp.values).all() and
            np.allclose(exp.sum(axis=1)*100, exhibit["exposure"]["total"], atol=1e-6, rtol=0),
            "Study exposure mismatch")
    start = axis[-1]-pd.DateOffset(years=3)
    b = dataset["equity"]["benchmarks"]["SPY"]
    spy = series(b["dates"],b["equity"])
    spy = spy.loc[spy.index.isin(pd.to_datetime(b["valuation"]["nativePriceDates"]))]
    # Private preparation supplies derived history only. Recompute from public
    # closes across the handover and check the common endpoint before joining.
    if archived_beta is None:
        prices = study_spy(axis, spy, local_spy)
    else:
        boundary = archived_beta.index[-1]
        require(archived_beta.index.is_unique and archived_beta.index.is_monotonic_increasing
                and boundary in axis and axis.get_loc(boundary) >= 63, "Bad beta archive")
        tail = axis[axis.get_loc(boundary)-63:]
        prices = spy.reindex(tail)
        require(prices.notna().all(), "Missing native benchmark close")
    levels = pd.DataFrame(dict(combined=nav, core=series(dates,curve["core"]), spy=prices))
    matched = levels.pct_change(fill_method=None).iloc[1:]
    benchmark = matched["spy"]
    beta = matched[["combined","core"]].rolling(63).cov(benchmark).div(
        benchmark.rolling(63).var(), axis=0)
    if archived_beta is not None:
        require(np.allclose(beta.loc[boundary], archived_beta.loc[boundary], atol=1e-4, rtol=0),
                "Handover beta mismatch")
        beta.loc[:boundary] = archived_beta.reindex(beta.loc[:boundary].index)
    beta = beta.loc[start:]
    require(np.isfinite(beta.values).all() and beta.index[-1] == axis[-1], "Study beta unavailable")
    last_dates = matched.index[-63:]
    market = benchmark.loc[last_dates]
    component_beta = parts.loc[last_dates].apply(lambda s: s.cov(market)/market.var())
    require(abs(component_beta.sum()-beta.combined.iloc[-1]) < 1e-7,
            "63-session beta contributions do not reconcile")
    first = axis[axis.get_loc(last_dates[0])-1]
    overlay_off = exp.loc[first:, ["sentiment","thrust"]].abs().max().max() < 1e-8
    opening = exp.shift(1)
    average = opening.rolling(63).mean().loc[start:]
    require(beta.index.equals(shares.loc[start:].index) and beta.index.equals(average.index)
            and np.isfinite(average.values).all(), "Different study risk windows")
    return dict(overlay_off=overlay_off, component_beta=component_beta, beta=beta, shares=shares.loc[start:], exposure=average,
                closing=exp.loc[start:], local_spy=local_spy is not None,
                end=axis[-1], start=start, carried=study["core_carry"], study_start=axis[0])


def six_month_panel(study, linked, benchmark):
    """Plot six calendar months of rolling beta. Compute the full-window beta separately.

    Python months are 1-indexed. Anchor to the last US close on or before
    the calendar anniversary, including month-end and holiday adjustments.
    """
    end = study["end"]
    anchor = end - pd.DateOffset(months=6)
    calendar = _NYSE.schedule(start_date=anchor-pd.Timedelta(days=14), end_date=end).index
    axis = calendar[calendar.searchsorted(anchor, side="right")-1:]
    require(len(axis)>63 and axis[0]<=anchor and axis[-1]==end, "Invalid six-month dates")
    native = pd.to_datetime(benchmark["valuation"]["nativePriceDates"])
    require(axis.isin(native).all(), "Missing six-month benchmark observation")
    curve = linked["curve"]
    returns = pd.DataFrame({k:series(curve["dates"], curve[k]) for k in ("combined","core")})
    returns["spy"] = series(benchmark["dates"], benchmark["equity"])
    returns = returns.reindex(axis).pct_change(fill_method=None).iloc[1:]
    beta = study["beta"].reindex(axis)
    closing = study["closing"].reindex(axis)
    require(all(np.isfinite(frame.values).all() for frame in (returns,beta,closing)),
            "Incomplete six-month window")
    require(returns.spy.var()>1e-16, "Undefined six-month beta")
    full = returns.cov().spy / returns.spy.var()
    last = returns.tail(63)
    require(np.allclose(last.cov().spy[["combined","core"]]/last.spy.var(),
                        beta[["combined","core"]].iloc[-1],rtol=0,atol=1e-7),
            "Latest rolling beta does not match the chart")
    equity = pd.DataFrame(dict(core=closing.core,combined=closing[list(STRATEGIES)].sum(axis=1)))
    # Estimate market sensitivity at the close. The core already includes its
    # defensive assets. Only the two incremental S&P exposures enter at beta one.
    # Each point is the estimate for the next session as of this close.
    # Do not shift exposures or apply the latest positions to historical dates.
    beta = beta.assign(ex_ante=beta.core + closing.sentiment + closing.thrust)
    require(np.isfinite(beta.ex_ante).all(), "Invalid historical ex-ante beta")
    current = closing.loc[end]
    snapshot = dict(core=float(beta.loc[end, "core"]), sentiment=float(current.sentiment),
                    thrust=float(current.thrust))
    snapshot["combined"] = float(beta.loc[end, "ex_ante"])
    return dict(snapshot=snapshot, beta=beta, equity=equity, full=full, handover=study["handover"],
                start=axis[0],end=end,count=len(returns))
