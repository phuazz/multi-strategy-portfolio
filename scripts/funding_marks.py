"""Treasury funding total returns from exact session closes and issuer distributions."""
from datetime import datetime, timedelta
from math import isfinite
import re

import pandas as pd
import requests

from nyse_sessions import _NYSE

ISSUER = "https://www.ishares.com/us/products/239452/ishares-1-3-year-treasury-bond-etf"


def require(test, message):
    if not test:
        raise ValueError(message)


def distributions(html):
    # Python calendar months are 1-indexed. Reinvestment uses the ex-date.
    values = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", html, flags=re.S | re.I):
        def cell(name):
            match = re.search(r'<td\b[^>]*\b_ws-col' + name + r'\b[^>]*>([^<]+)</td>', row)
            return match[1].strip() if match else None
        ex, total = cell("ExDate"), cell("TotalDistribution")
        if not ex or not total:
            continue
        day = datetime.strptime(ex, "%b %d, %Y").date()
        value = float(total.lstrip("$"))
        require(isfinite(value) and value > 0 and values.setdefault(day, value) == value,
                "Conflicting issuer distribution")
    require(values, "Missing issuer distribution table")
    return values


def verified_price(close, last_regular, boundary):
    """Refine only a half-cent lost to rounding. Never substitute an after-hours move."""
    require(all(isfinite(v) and v > 0 for v in (close, last_regular, boundary)), "Missing close")
    price = round(float(close), 4)
    if abs(last_regular - boundary) < .00005:
        half = round(float(boundary) * 200) / 200
        if (round(half * 200) % 2 == 1 and abs(half - boundary) < .00005
                and abs(abs(price - half) - .005) < .00005):
            return half
    return price


def funding_returns(schedule, daily, intraday, payments):
    require(not daily.index.has_duplicates and not intraday.index.has_duplicates, "Ambiguous funding dates")
    days = schedule.index.date
    require(list(daily.index.date) == list(days), "Non-matching funding dates")
    result, levels = {}, []
    for i, day in enumerate(days):
        end = schedule.market_close.iloc[i]
        bar = daily.iloc[i]
        closing = verified_price(bar.Close, intraday.loc[end - timedelta(minutes=5), "Close"],
                                 intraday.loc[end, "Open"])
        levels.append(closing)
        require(bar["Stock Splits"] == 0 and not bar.get("Capital Gains", 0), "Corporate action needs review")
        if not i:
            continue
        distribution = payments.get(day, 0.)
        published = bar.Dividends
        require(isfinite(published) and published >= 0 and bool(published) == bool(distribution)
                and abs(distribution - published) <= .00051, "Unconfirmed Treasury distribution")
        # The total-return series adjusts the previous close down on the ex-date.
        require(0 <= distribution < levels[-2], "Invalid distribution basis")
        ret = closing / (levels[-2] - distribution) - 1
        prior = daily.iloc[i-1]
        require(min(prior["Adj Close"], bar["Adj Close"]) > 0 and abs(ret) < .1
                and abs(bar["Adj Close"] / prior["Adj Close"] - 1 - ret) < .00016,
                "Adjusted funding series disagrees")
        result[day.isoformat()] = ret
    return result


def fetch_returns(first, last):
    import yfinance as yf
    schedule = _NYSE.schedule(start_date=first, end_date=last)
    require(len(schedule) >= 2 and schedule.index[0].date().isoformat() == first
            and schedule.index[-1].date().isoformat() == last, "Invalid Treasury window")
    args = dict(start=first, end=(schedule.index[-1].date()+timedelta(days=1)).isoformat(),
                auto_adjust=False, actions=True, timeout=15)
    fund = yf.Ticker("SHY")
    daily = fund.history(**args)
    intraday = fund.history(**args, interval="5m", prepost=True)
    response = requests.get(ISSUER, timeout=15)
    response.raise_for_status()
    return funding_returns(schedule, daily, intraday, distributions(response.text))
