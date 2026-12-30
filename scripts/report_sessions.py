"""Restore an observed US return omitted when a weekly multi-venue grid replaces live history."""
from bisect import bisect_left
from copy import deepcopy
import math

from nyse_sessions import _NYSE

# Last verified publication before the next US close. Pairs are index levels,
# never estimates. The return is applied to the refreshed common starting level.
# Python and pandas calendar months are 1-indexed.
ARCHIVES = (
    dict(revision="56fc6631ce4203ed77e015da1d78fa6cc629447d",
         start="2026-12-23", close="2026-12-24", following="2026-12-28",
         model=(2.748846, 2.758528), SPY=(3.068905, 3.093099),
         AOR=(1.892999, 1.900400), BIL=(1.240532, 1.241075)),
)


def restore(data, archives=ARCHIVES):
    """Return a report-only copy. Never fill a missing latest close or replace an observed mark."""
    for record in archives:
        start, day, after = (record[k] for k in ("start", "close", "following"))
        dates = data.get("equity", {}).get("dates", [])
        if not dates or dates[-1] < after or day in dates or dates[0] > start:
            continue
        if list(_NYSE.schedule(start_date=start, end_date=after).index.strftime("%Y-%m-%d")) != [start,day,after]:
            raise ValueError("Archive does not cover a single US session")
        data = deepcopy(data)
        eq = data["equity"]
        for key in ("model", "SPY", "AOR", "BIL"):
            benchmark = key != "model"
            series = eq["benchmarks"][key] if benchmark else eq
            axis = series["dates"]
            values = series["equity" if benchmark else "model"]
            i = bisect_left(axis, day)
            if (axis[i-1:i+1] != [start,after] or len(axis) != len(values)
                    or not all(math.isfinite(x) and x > 0 for x in values[i-1:i+1])):
                raise ValueError("Unmatched archive anchors")
            first, last = record[key]
            if not (math.isfinite(last) and last > 0 and first > 0 and abs(values[i-1]/first-1) <= .00001):
                raise ValueError("Archive and published starting levels differ")
            if benchmark:
                native = series["valuation"]["nativePriceDates"]
                j = bisect_left(native, day)
                if native[j-1:j+1] != [start,after]:
                    raise ValueError("Unmatched native benchmark dates")
                native.insert(j, day)
            values.insert(i, values[i-1]*(last/first))
            axis.insert(i, day)
        data.setdefault("report_archives", {})[day] = record["revision"]
    return data
