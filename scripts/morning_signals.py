"""Owner report section built from the deployed combined-model release."""
from datetime import date, datetime, time, timezone
from math import isclose, isfinite

import requests

from morning_report import PAGE
from nyse_sessions import next_session_close, sessions_behind


def signal_lines(data, performance_day):
    # Python months are 1-indexed. Measure lag in completed NYSE sessions across holidays.
    observed = date.fromisoformat(data['as_of'])
    performance = date.fromisoformat(performance_day)
    if observed > performance or data['version'] != 1:
        raise ValueError('Invalid combined-model vintage')
    lag = sessions_behind(observed, performance)
    if lag > 1:
        return [f'Last combined model close {observed}. The {performance} update is pending.']
    next_close = next_session_close(datetime.combine(observed, time.max, timezone.utc)).date()
    if data['next_close'] != next_close.isoformat():
        raise ValueError('Invalid execution close')
    names = {'core':'Breadth ETF core','sentiment':'Crowd Sentiment','thrust':'US breadth'}
    dates, rows = data['signal_dates'], data['strategies']
    weights = {k:rows[k]['target_pct'] for k in names}
    if (any(not isfinite(v) or v < 0 for v in weights.values())
            or not 0 <= data['target_pct'] <= 145 or not isclose(sum(weights.values()),data['target_pct'],abs_tol=1e-6)
            or not isfinite(data['equity_pct']) or not isfinite(data['nav']) or data['nav'] <= 0
            or any(date.fromisoformat(dates[k]) > observed for k in names) or dates['thrust'] != data['as_of']):
        raise ValueError('Invalid aggregate targets or source dates')
    if lag:
        header = f'One US session behind. The {observed} model targeted {data["target_pct"]:.2f}% equity for {next_close}. The new target is pending.'
    else:
        header = f'At the {observed} close, combined equity was {data["equity_pct"]:.2f}% of NAV. Target for {next_close}: {data["target_pct"]:.2f}%.'
    details = ' + '.join(f'{names[k]} {weights[k]:.2f}% ({dates[k]})' for k in names)
    lines = [header, 'Target components and signal dates: '+details+'.']
    if not lag and data['equity_pct'] > 150:
        lines.append(f'Closing equity exceeded 150%. Scheduled reduction: {data["trim_pct"]:.2f} percentage points of NAV.')
    return lines


def fetch_signal_lines(performance_day, now):
    try:
        response = requests.get(PAGE+'data/combined-model.json',params={'mail_check':now.isoformat()},timeout=12)
        response.raise_for_status()
        return signal_lines(response.json(),performance_day)
    except (requests.RequestException, KeyError, TypeError, ValueError, OverflowError):
        return [f'Combined signals unavailable for {performance_day}. The performance figures cover the verified Breadth ETF core.']
