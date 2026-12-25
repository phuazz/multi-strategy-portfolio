"""USD close-to-close returns on the core model's valuation dates."""
import numpy as np
import pandas as pd


def series(dates, values, minimum=2):
    if len(dates) != len(values) or len(dates) < minimum:
        raise ValueError('Incomplete date/value pairs')
    s = pd.Series(values, index=pd.to_datetime(dates), dtype=float)
    if not s.index.is_unique or not s.index.is_monotonic_increasing:
        raise ValueError('Dates must be unique and increasing')
    if not np.isfinite(s).all() or (s <= 0).any():
        raise ValueError('NAV must be positive and finite')
    return s


def published_nav(eq):
    s = series(eq['dates'], eq['model'])
    live = eq.get('live')
    if live and live.get('dates'):
        tail = series(live['dates'], live['equity'], minimum=1)
        anchor = pd.Timestamp(live['anchor_date'])
        if anchor not in s.index or not np.isclose(s.loc[anchor],live['anchor_equity'],atol=0.00001,rtol=0):
            raise ValueError('Live NAV anchor does not reconcile to history')
        overlap = s.index.intersection(tail.index)
        if len(overlap) and not np.allclose(s.loc[overlap], tail.loc[overlap], atol=0.00001, rtol=0):
            raise ValueError('Historical/live NAV overlap does not reconcile')
        s = pd.concat([s, tail.loc[tail.index > s.index[-1]]])
    return s


def quarter_anchors(end):
    # Pandas months are 1-indexed. Calendar QTD starts at the previous quarter close.
    return {'3 months': end - pd.DateOffset(months=3),
            'QTD': end.to_period('Q').start_time - pd.Timedelta(days=1)}


def matched_returns(s, benchmarks, *, include_quarters=False):
    end = s.index[-1]
    # Pandas calendar months are 1-indexed. DateOffset clamps month-end and leap dates.
    anchors = {'1 session': s.index[-2],
               '1 week': end - pd.Timedelta(days=7),
               '1 month': end - pd.DateOffset(months=1),
               'MTD': end.to_period('M').start_time - pd.Timedelta(days=1),
               'YTD': end.to_period('Y').start_time - pd.Timedelta(days=1),
               '1 year': end - pd.DateOffset(years=1)}
    if include_quarters:
        anchors.update(quarter_anchors(end))
    for name, anchor in anchors.items():
        base = s.loc[s.index <= anchor]
        if base.empty:
            continue
        start = base.index[-1]
        val = float(s.iloc[-1] / s.loc[start] - 1)
        item = {'period':name,'start':str(start.date()),'end':str(end.date()),'model':val}
        for key in ('SPY', 'AOR'):
            b = benchmarks.get(key)
            if b is not None and start in b.index and end in b.index:
                first, last = b.loc[start], b.loc[end]
                if np.isfinite([first, last]).all() and min(first, last) > 0:
                    item[key] = float(last / first - 1)
        yield item
