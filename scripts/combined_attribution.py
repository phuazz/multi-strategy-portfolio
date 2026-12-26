"""Attribution of the frozen simulation and returns spanning the forward opening.

All internal returns and shares are fractions. Python months are 1-indexed.
"""
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from matched_performance import published_nav, series
from morning_signals import PERIODS
from nyse_sessions import _NYSE
from rolling_risk import STRATEGIES, require, study_spy

SUMMARY = Path(__file__).with_name("backtest-contributions.json")


def digest(study):
    return sha256(json.dumps(study, sort_keys=True, separators=(",",":")).encode()).hexdigest()


def summarise(study, prices, benchmark):
    """One-time derived statistics only. No underlying private observations are exported."""
    curve = study["curve"]
    daily = study["exhibit"]["daily"]
    nav = series(curve["dates"], curve["combined"])
    axis = nav.index
    require(curve["dates"] == daily["dates"] == study["exhibit"]["exposure"]["date"]
            and axis.equals(_NYSE.schedule(start_date=study["start"],end_date=study["end"]).index)
            and len(axis)==study["sessions"] and nav.iloc[0]==100, "Invalid study axis")
    ref = series(benchmark["dates"], benchmark["equity"])
    ref = ref[ref.index.isin(pd.to_datetime(benchmark["valuation"]["nativePriceDates"]))]
    spy = study_spy(axis, ref, prices).pct_change(fill_method=None).iloc[1:]
    points = pd.DataFrame({k:daily[k] for k in STRATEGIES[1:]}, index=axis)
    points["core"] = nav-100-points.sum(axis=1)
    parts = points.diff().div(nav.shift(),axis=0).iloc[1:]
    total = nav.pct_change(fill_method=None).iloc[1:]
    require(spy.var()>0 and total.var()>0 and np.allclose(parts.sum(axis=1),total,rtol=0,atol=1e-10)
            and np.isfinite(parts.values).all(), "Invalid daily attribution")
    rows = {}
    for k in STRATEGIES:
        require(abs(points[k].iloc[0])<1e-7 and abs(points[k].iloc[-1]-study["attribution"][k])<1e-5,
                "Different cumulative contribution")
        rows[k] = dict(contribution=study["attribution"][k]/100,
                       beta=parts[k].cov(spy)/spy.var(),share=parts[k].cov(total)/total.var())
    rows["combined"] = dict(contribution=nav.iloc[-1]/100-1,beta=total.cov(spy)/spy.var(),share=1.)
    for name,value in rows["combined"].items():
        require(abs(sum(rows[k][name] for k in STRATEGIES)-value)<1e-7,"Unreconciled backtest metric")
    stats = study["stats"]
    require(abs(stats["matched"]["mean"]-stats["sentiment_matched"]["mean"])<1e-5,
            "Different control exposures")
    return dict(study=digest(study),start=study["start"],end=study["end"],count=len(total),
                carried=study["core_carry"],rows=rows,
                active=int((np.array(study["exhibit"]["exposure"]["sentiment"][:-1])>1e-6).sum()),
                cagr={k:v["cagr"]/100 for k,v in stats.items()},
                mean_equity=stats["matched"]["mean"]/100)


def frozen(study):
    result=json.loads(SUMMARY.read_bytes())
    require(result["study"]==digest(study), "Historical attribution belongs to another study")
    return result


def complete(report, data, linked, opening):
    """Retain every verified forward row. Only pre-opening periods may use simulation."""
    section = report["combined_performance"]
    rows = {r["period"]:dict(r) for r in section["rows"]+section.get("pdf_rows",[])}
    curve = linked["curve"]
    dates = curve["dates"]
    daily = linked["exhibit"]["daily"]
    end = report["nav_date"]
    require(dates==daily["dates"] and dates[-1]==end and opening in dates
            and len(set(dates))==len(dates), "Unmatched performance dates")
    indices = {t:i for i,t in enumerate(dates)}
    nav = curve["combined"]
    core = list(report["performance"])
    if "Since inception" in rows:
        eq = data["equity"]
        levels = published_nav(eq)
        require(rows["Since inception"]["start"]==opening, "Different inception")
        item = dict(period="Since inception",start=opening,end=end,
                    model=float(levels.at[pd.Timestamp(end)]/levels.at[pd.Timestamp(opening)]-1))
        for k in ("SPY","AOR"):
            b=eq["benchmarks"][k]
            marks=dict(zip(b["dates"],b["equity"],strict=True))
            if opening in marks and end in marks:
                item[k]=marks[end]/marks[opening]-1
        core.append(item)
        report["inception_core"]=item
    for item in core:
        period,start = item["period"],item["start"]
        require(item["end"]==end and start in indices and start<end, "Missing matched return endpoint")
        i = indices[start]
        model = nav[-1]/nav[i]-1
        if start < opening:
            require(period not in rows, "Simulation would displace a published period")
            rows[period]=dict(period=period,start=start,end=end,model=model,SPY=item.get("SPY"),linked=True)
        else:
            row = rows.get(period)
            require(row and row["start"]==start and row["end"]==end
                    and abs(row["model"]-model)<1e-7 and row.get("SPY") is not None
                    and item.get("SPY") is not None and abs(row["SPY"]-item["SPY"])<1e-8,
                    "Missing or conflicting forward period")
        # A cumulative point change is divided by the combined NAV at the period start.
        # A standalone core return is not the core's contribution to combined P&L.
        for k in STRATEGIES[1:]:
            value = (daily[k][-1]-daily[k][i])/nav[i]
            require(np.isfinite(value),"Missing period contribution")
            rows[period][k]=value
    require(set(rows)=={r["period"] for r in core} and set(rows)<=set(PERIODS),
            "Unexpected combined period")
    section["rows"]=[rows[k] for k in PERIODS if k in rows and k not in ("3 months","QTD")]
    section["pdf_rows"]=[rows[k] for k in ("3 months","QTD") if k in rows]
    section["opening"]=opening
    section["has_simulation"]=any(r.get("linked") for r in rows.values())
