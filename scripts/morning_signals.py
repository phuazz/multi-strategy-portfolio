"""Owner report section built from the deployed combined-model release."""
from datetime import date, datetime, time, timezone
from math import isclose, isfinite

import requests

from morning_report import PAGE
from nyse_sessions import next_session_close, sessions_behind


def close_label(value):
    # ISO dates and Python calendar months are 1-indexed. Use the US valuation date.
    day = date.fromisoformat(value)
    return f'{day.day} {day:%b %Y (%a)}'


PERIODS = ('1 session', '1 week', '1 month', '3 months', 'MTD', 'QTD', 'YTD', '1 year', 'Since inception')


def combined_performance(data, day, spy):
    """Use only forward ledger returns and SPY adjusted levels on both exact dates."""
    observed = data['as_of']
    if data['version'] != 1 or observed > day:
        raise ValueError('Unexpected combined close')
    if observed < day:
        return {'rows': [], 'note': f'Combined return pending for {close_label(day)}. Latest combined close {close_label(observed)}.'}
    if not data.get('performance'):
        return {'rows': [], 'note': f'No published forward return for {close_label(day)}.'}
    dates, levels = spy.get('dates', []), spy.get('equity', [])
    if len(dates) != len(levels) or len(set(dates)) != len(dates):
        raise ValueError('Ambiguous SPY levels')
    prices = dict(zip(dates, levels))
    rows = {}
    for item in data['performance']:
        period, start, end, model = (item[k] for k in ('period', 'start', 'end', 'model'))
        if (period not in PERIODS or period in rows or end != day or
                not date.fromisoformat(data['inception']) <= date.fromisoformat(start) < date.fromisoformat(end)
                or not isfinite(model) or model <= -1):
            raise ValueError('Invalid forward period')
        if period == 'Since inception' and (start != data['inception'] or not isclose(
                model, data['nav']/100-1, abs_tol=1e-8, rel_tol=0)):
            raise ValueError('Forward NAV mismatch')
        a, b = prices.get(start), prices.get(end)
        benchmark = b/a-1 if all(isinstance(v, (int, float)) and isfinite(v) and v > 0 for v in (a,b)) else None
        rows[period] = dict(period=period, start=start, end=end, model=model, SPY=benchmark)
    inception = rows.get('Since inception')
    for period in PERIODS[:-1]:
        row = rows.get(period)
        if row and inception and row['start'] == inception['start']:
            if not isclose(row['model'], inception['model'], abs_tol=1e-10, rel_tol=0):
                raise ValueError('Identical dates have different forward returns')
            if period in ('3 months', 'QTD'):
                continue  # Preserve inception in the shorter email table.
            row['since_inception'] = True
            del rows['Since inception']
            break
    return {'rows': [rows[k] for k in PERIODS if k in rows], 'note': ''}


def signal_lines(data, performance_day):
    # Python months are 1-indexed. Measure lag in completed NYSE sessions across holidays.
    observed = date.fromisoformat(data['as_of'])
    performance = date.fromisoformat(performance_day)
    if observed > performance or data['version'] != 1:
        raise ValueError('Invalid combined-model vintage')
    lag = sessions_behind(observed, performance)
    if lag > 1:
        return [f'Last combined model close {close_label(data["as_of"])}. The {close_label(performance_day)} update is pending.']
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
        header = f'One US session behind. The {close_label(data["as_of"])} model targeted {data["target_pct"]:.2f}% equity for {close_label(data["next_close"])}. The new target is pending.'
    else:
        header = f'At the {close_label(data["as_of"])} close, combined equity was {data["equity_pct"]:.2f}% of NAV. Target for {close_label(data["next_close"])}: {data["target_pct"]:.2f}%.'
    details = ' + '.join(f'{names[k]} {weights[k]:.2f}% on {close_label(dates[k])}' for k in names)
    lines = [header, 'Target components and signal dates: '+details+'.']
    if not lag and data['equity_pct'] > 150:
        lines.append(f'Closing equity exceeded 150%. Scheduled reduction: {data["trim_pct"]:.2f} percentage points of NAV.')
    return lines


class CombinedPending(ValueError):
    """Safe reason for holding the scheduled report or notifying its recipients."""


def fetch_combined(day, now, spy, *, required_periods=None, core_blob=None):
    """Scheduled delivery requires the same combined release that supplies the report rows."""
    errors = (requests.RequestException, KeyError, TypeError, ValueError, OverflowError)
    result = {'combined_signals': [f'Combined signals unavailable for {close_label(day)}.'],
              'combined_performance': {'rows': [], 'note': f'Combined return unavailable for {close_label(day)}.'}}
    try:
        response = requests.get(PAGE+'data/combined-model.json', params={'mail_check':now.isoformat()}, timeout=12)
        response.raise_for_status()
        data = response.json()
    except errors:
        if required_periods is not None:
            raise CombinedPending(f'Combined close unavailable for {close_label(day)}.') from None
        return result
    try:
        result['combined_signals'] = signal_lines(data, day)
        if core_blob and data["as_of"] < day:
            from hosted_valuation import check_release
            try:
                response = requests.get(PAGE+'data/combined-valuation.json', params={'mail_check':now.isoformat()}, timeout=12)
                response.raise_for_status()
                release = response.json()
                check_release(release,data,day,core_blob)
            except errors:
                # Retain the primary pending verdict and the existing delivery deadline.
                pass
            else:
                data = release
                dates = data["signal_dates"]
                result["combined_signals"] = [
                    f"Valued through {close_label(day)} using verified positions. Next target pending.",
                    f"Last signals from Sentiment {close_label(dates['sentiment'])} and US breadth {close_label(dates['thrust'])}."
                ]
    except errors:
        if required_periods is not None:
            raise CombinedPending(f'Combined close or signals could not be verified for {close_label(day)}.') from None
    try:
        result['combined_performance'] = combined_performance(data, day, spy)
    except errors:
        if required_periods is not None:
            raise CombinedPending(f'Combined returns could not be verified for {close_label(day)}.') from None
    if data.get("valuation_only"):
        result["combined_performance"]["note"] = "Hosted valuation from verified positions. No new target."
    if required_periods is not None:
        section = result['combined_performance']
        if not section['rows']:
            raise CombinedPending(section['note'])
        available = {r['period']: r for r in section['rows']}
        needed = {r['period']: r for r in required_periods if r['start'] >= data['inception']}
        if ('1 session' not in needed or any(name not in available or
                (available[name]['start'], available[name]['end']) != (r['start'], day)
                for name, r in needed.items())):
            raise CombinedPending(f'Combined returns are awaiting matched valuation dates for {close_label(day)}.')
        if any(r['SPY'] is None for r in section['rows']):
            raise CombinedPending(f'Combined returns are awaiting matched S&P 500 proxy prices for {close_label(day)}.')
    if result["combined_performance"]["rows"]:
        from combined_history import report_history
        section = result["combined_performance"]
        # Verify all eligible periods before limiting the email to its usual horizons.
        section["pdf_rows"] = [r for r in section["rows"] if r["period"] in ("3 months", "QTD")]
        section["rows"] = [r for r in section["rows"] if r["period"] not in ("3 months", "QTD")]
        result["_risk_release"] = data
        history = report_history(data.get("inception"))
        if history:
            result["combined_performance"]["history"] = history
    return result
