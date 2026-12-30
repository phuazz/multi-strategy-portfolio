"""Render an unsent paper-portfolio risk page from local, reconciled records."""
import argparse
import json
import math
from pathlib import Path

import pandas as pd
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas

from rolling_risk import build, study_trends, STRATEGIES

INK, MUTED, RULE = '#172a3b', '#4d6071', '#d7dfe4'
TEAL, SLATE, GOLD, PLUM = '#006c63', '#445a82', '#bd580d', '#814575'
NAMES = ('ETF core', 'Crowd Sentiment', 'US breadth')
PALETTE = (SLATE, GOLD, PLUM)
W,H = A4
L,R = 34,W-34


def stamp(d):
    # Python months are 1-indexed. Weekdays are US valuation weekdays.
    return f'{d.day} {d:%b %Y (%a)}'


def six_month_chart(c,h,x,y,w,depth,panel,mode,large=False):
    import numpy as np
    first,last = panel["start"],panel["end"]
    frame = panel[mode]
    pct=mode=='equity'
    def label(xx,yy,t,sz,colour=INK,bold=False,right=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica",sz)
        c.setFillColor(HexColor(colour))
        (c.drawRightString if right else c.drawString)(xx,h-yy,t)
    def line(xa,ya,xb,yb,col,sw):
        c.setStrokeColor(HexColor(col))
        c.setLineWidth(sw)
        c.line(xa,h-ya,xb,h-yb)
    left=x+(48 if large else 28)
    right=x+w-6
    top=y+(65 if large else 33)
    floor=y+depth-(25 if large else 16)
    lo=min(0,math.floor(frame.min().min()*5)/5)
    hi=max(.4,math.ceil(frame.max().max()/.4)*.4)
    px=lambda dt:left+(right-left)*(dt-first)/(last-first)
    py=lambda v:floor-(floor-top)*(v-lo)/(hi-lo)
    title='Closing equity exposure' if pct else 'Ex-ante vs realised beta'
    label(x,y,title,20 if large else 11,INK,True)
    if large:
        label(x+w,y,"% of NAV" if pct else "vs SPY",16,MUTED,True,True)
    keys = ([('combined','Combined',TEAL),('core','Core',SLATE)] if pct else
            [('ex_ante','Ex-ante',GOLD),('combined','63D combined',TEAL),('core','63D core',SLATE)])
    for i,(name,caption,col) in enumerate(keys):
        value=frame[name].iloc[-1]
        desc=caption+' '+(f'{value:.1%}' if pct else f'{value:.2f}')
        at=x+w*((0,.53) if pct else (0,.30,.70))[i]
        key=y+(32 if large else 17)
        c.saveState()
        if name=='core': c.setDash(5 if large else 3,3 if large else 2)
        line(at,key-4,at+(18 if large else 10),key-4,col,3 if large else 2)
        c.restoreState()
        label(at+(23 if large else 14),key,desc,16 if large else 8.6,col,True)
    # Python months are 1-indexed. Shading marks the origin of each closing point.
    b=px(max(panel["handover"],first))
    c.setFillColor(HexColor("#e2f3ef"))
    c.rect(b,h-floor,right-b,floor-top,fill=1,stroke=0)
    for v in np.linspace(lo,hi,4):
        line(left,py(v),right,py(v),RULE,1 if large else .6)
        label(left-6,py(v)+(5 if large else 3),f'{v:.0%}' if pct else f'{v:.1f}',16 if large else 8.5,MUTED,right=True)
    c.saveState()
    c.setDash(3,3)
    line(b,top,b,floor,TEAL,1 if large else .7)
    c.restoreState()
    for j in range(7):
        dt=last-pd.DateOffset(months=6-j)
        mark=dt.strftime('%b')
        width=c.stringWidth(mark,'Helvetica',16 if large else 8.5)
        tick=max(left,min(right-width,px(dt)-width/2))
        label(tick,floor+(23 if large else 14),mark,16 if large else 8.5,MUTED)
    for key,_,col in reversed(keys):
        c.saveState()
        if key=='core': c.setDash(5 if large else 3,3 if large else 2)
        c.setStrokeColor(HexColor(col))
        c.setLineWidth((3.2 if large else 1.65) if key=='ex_ante' else (2.5 if large else 1.2))
        c.setLineJoin(1)
        path=c.beginPath()
        for i,(dt,v) in enumerate(frame[key].items()):
            # A closing change takes effect on its own date, including after weekends.
            if i and key=='ex_ante':
                path.lineTo(px(dt),h-py(previous))
            (path.lineTo if i else path.moveTo)(px(dt),h-py(v))
            previous=v
        c.drawPath(path)
        c.restoreState()
        c.setFillColor(HexColor(col))
        c.circle(right,h-py(frame[key].iloc[-1]),4 if large else 2,stroke=0,fill=1)

def verify_beta_paths(page, count, *, with_equity=False):
    """Verify one horizontal segment per interval, even when beta stays flat."""
    from rolling_risk import require
    gold = HexColor(GOLD).rgb()
    paths = [p for p in page.get_drawings() if len(p['items']) >= count]
    steps = [p for p in paths if p.get('color') and
             all(abs(a-b)<1e-5 for a,b in zip(p['color'],gold))]
    require(len(steps)==1, "Missing ex-ante beta path")
    # PDF readers can discard zero-length vertical lines between equal closes.
    horizontal = 0
    for segment in steps[0]['items']:
        require(segment[0]=='l', "Unexpected ex-ante curve")
        _,a,b=segment
        require(a.x==b.x or (b.x>a.x and a.y==b.y), "Invalid closing step")
        horizontal += b.x>a.x
    require(horizontal==count, "Incomplete historical ex-ante beta")
    others=[len(p['items']) for p in paths if p is not steps[0]]
    require(others==[count]*(4 if with_equity else 2), "Incomplete rolling or exposure series")


def email_chart(panel,mode):
    """Render the same vector chart to an inline PNG with a readable text fallback."""
    import base64
    from io import BytesIO
    import pymupdf
    buffer=BytesIO()
    from rolling_risk import require
    canvas=Canvas(buffer,pagesize=(500,252))
    six_month_chart(canvas,252,6,22,488,222,panel,mode,True)
    canvas.save()
    with pymupdf.open(stream=buffer.getvalue(),filetype='pdf') as doc:
        if mode=='beta':
            verify_beta_paths(doc[0],panel['count'])
        else:
            paths=[len(p['items']) for p in doc[0].get_drawings() if len(p['items'])>10]
            require(paths==[panel['count']]*2, "Incomplete equity exposure image")
        png=doc[0].get_pixmap(matrix=pymupdf.Matrix(2.4,2.4)).tobytes("png")
    last=panel[mode].iloc[-1]
    if mode=='beta':
        alt=(f"Estimated beta {last.ex_ante:.2f}. Realised 63-session beta vs SPY "
             f"{last.combined:.2f} combined and {last.core:.2f} core.")
    else:
        alt=f"Closing equity exposure as a share of NAV was {last.combined:.1%} combined and {last.core:.1%} core."
    return dict(src="data:image/png;base64,"+base64.b64encode(png).decode(),alt=alt)


def contribution_rows(z):
    """Use one set of formatted strategy figures in the email and PDF."""
    forward=z['forward']
    for i,k in enumerate((*STRATEGIES,'total')):
        total=k=='total'
        vals=[forward['levels'][k].iloc[-1],
              sum(z['exposure'].values()) if total else z['exposure'][k],
              z['metrics']['combined']['beta'] if total else forward['beta'][k],
              1. if total else z['shares'][k]]
        yield ['Combined' if total else NAMES[i]] + [
            format(0. if abs(v)<.00005 else v,'.3f' if j==2 else '.1%') for j,v in enumerate(vals)]


def email_risk_panel(z,panel):
    from rolling_risk import require
    require(z['day']==panel['end'], "Mismatched risk and chart dates")
    snap=panel['snapshot']
    m=z['metrics']
    measures=[('Ex-ante beta',f"{snap['combined']:.2f}",f"63D core {snap['core']:.2f}")]
    for name,k,fmt in [('20D beta','beta','.2f'),('20D ann. vol.','vol','.1%'),('20D tracking error','tracking','.1%')]:
        measures.append((name,format(m['combined'][k],fmt),'Core '+format(m['core'][k],fmt)))
    basis=(f"Forward record shaded from {stamp(panel['handover'])}. Earlier data simulated."
           if panel["start"]<panel["handover"] else "Forward paper record.")
    return dict(metrics=measures,rows=list(contribution_rows(z)),
                window=f"20 sessions through {stamp(z['day'])} | S&P 500 total-return proxy (SPY)",
                charts=[email_chart(panel,k) for k in ('beta','equity')],
                caption=f"Six months from {stamp(panel['start'])}. {basis}",
                count=panel['count'])


def draw(z,path,study=None):
    c = Canvas(str(path),pagesize=A4)
    c.setTitle('Rolling risk | Multi-Strategy Portfolio | '+stamp(z['day']))

    def text(x,top,s,size=9,colour=INK,bold=False,right=False,font=None):
        face = font or ('Helvetica-Bold' if bold else 'Helvetica')
        w = stringWidth(s,face,size)
        if right:
            x -= w
        if x < 20 or x+w > W-20:
            raise ValueError('Risk page label exceeds margins')
        c.setFillColor(HexColor(colour))
        c.setFont(face,size)
        c.drawString(x,H-top,s)

    def line(x,y,x2,y2,col=RULE,width=.55):
        c.setStrokeColor(HexColor(col))
        c.setLineWidth(width)
        c.line(x,H-y,x2,H-y2)

    def block(x,y,w,h,col):
        c.setFillColor(HexColor(col))
        c.rect(x,H-y-h,w,h,fill=1,stroke=0)

    def pair(x,title,frame,key,percent):
        text(x,202,title,11,INK,True)
        left,right=x+29,x+245
        step=.2
        low=math.floor(min(0.0,frame[[key,'core']].min().min())/step)*step
        high=max(step,math.ceil(frame[[key,'core']].max().max()/step)*step)
        def point(i): return left+(right-left)*i/(len(frame)-1)
        def height(v): return 328-88*(v-low)/(high-low)
        def fmt(v): return f'{v:.1%}' if percent else f'{v:.2f}'
        text(x,220,'Combined   '+fmt(frame[key].iloc[-1]),9.5,TEAL,True)
        text(x+133,220,'Core   '+fmt(frame.core.iloc[-1]),9.5,SLATE,True)
        for tick in (low,(low+high)/2,high):
            line(left,height(tick),right,height(tick))
            text(left-5,height(tick)+3,f'{tick:.0%}' if percent else f'{tick:.2f}',8.5,MUTED,right=True)
        for i in [0,(len(frame)-1)//2,len(frame)-1]:
            text(point(i)-13,343,frame.index[i].strftime('%d %b'),8.5,MUTED)
        for name,col in [('core',SLATE),(key,TEAL)]:
            c.setLineWidth(1.55)
            c.setStrokeColor(HexColor(col))
            path=c.beginPath()
            for i,v in enumerate(frame[name]):
                (path.lineTo if i else path.moveTo)(point(i),H-height(v))
            c.drawPath(path)
            c.setFillColor(HexColor(col))
            c.circle(right,H-height(frame[name].iloc[-1]),2.2,stroke=0,fill=1)

    panel = (study or {}).get('six_month')
    text(L,32,'MULTI-STRATEGY PORTFOLIO   /   '+('PAPER MODEL' if panel else 'FORWARD PAPER MODEL'),8.6,MUTED,True)
    text(R,32,stamp(z['day'])+'   /   USD',9,MUTED,True,True)
    line(L,41,R,41,INK,1)
    text(L,70,'Combined portfolio risk',25,font='Times-Roman')
    text(L,89,'Realised risk over 20 sessions   /   '+stamp(z['start'])+' to '+stamp(z['day'])+'   /   S&P 500 total-return proxy (SPY)',9.5,MUTED)
    forward=z['forward']
    metrics=z['metrics']
    block(L,104,R-L,73,'#edf5f5')
    for i,(label,k,fmt) in enumerate([('Beta vs SPY','beta','.2f'),('Annualised volatility','vol','.1%'),
                                       ('Tracking error vs SPY','tracking','.1%')]):
        x=L+12+(130*(i+1) if panel else 175*i)
        text(x,120,('20D '+label if panel else label),9,MUTED,True)
        text(x,147,format(metrics['combined'][k],fmt),21,TEAL,True)
        text(x,164,'Core alone   '+format(metrics['core'][k],fmt),9.5,INK)
    if panel:
        if panel["end"] != z["day"]:
            raise ValueError("Mismatched six-month risk date")
        snap=panel["snapshot"]
        text(L+12,120,"Ex-ante beta at close",9,INK,True)
        text(L+12,147,f"{snap['combined']:.2f}",21,GOLD,True)
        text(L+12,164,f"63-session core   {snap['core']:.2f}",9,INK)
        text(L,187,f"At close   /   Core {snap['core']:.2f}    Sentiment {snap['sentiment']:+.2f}    US breadth {snap['thrust']:+.2f}    =    Estimated beta {snap['combined']:.2f}",9,INK,True)
        six_month_chart(c,H,34,201,247,136,panel,"beta")
        six_month_chart(c,H,311,201,248,136,panel,"equity")
        full=panel["full"]
        text(L,355,f"Six months   /   {stamp(panel['start'])} to {stamp(panel['end'])}   /   {panel['count']} returns     Combined beta {full.combined:.2f}     Core {full.core:.2f}",9.1,INK,True)
        basis=(f"Shading marks the forward record from {stamp(panel['handover'])}. Earlier observations use the after-cost simulation."
               if panel["start"] < panel["handover"] else "Both charts cover the forward paper record.")
        text(L,369,basis,8.7,MUTED)
        text(L,382,"Each close uses 63-session core beta plus closing overlays at beta 1. Estimates ignore funding, drift and changes in the core mix.",8.7,MUTED)
    else:
        pair(L,'Rolling 10-session beta',forward['short'],'combined',False)
        pair(313,'Closing equity exposure',forward['levels'],'total',True)
        text(L,362,'Headline metrics use 20 daily returns. Each beta chart point uses 10 returns and can change sharply after a single session.',8.7,MUTED)
        text(L,375,'The core line on the right shows its equity exposure within the combined book. The gap represents the two overlays.',8.7,MUTED)

    text(L,404,'What contributed to combined risk?',13,INK,True)
    text(L,421,'Equity exposure as a percentage of NAV, beta contribution and share of realised variance.',9,MUTED)
    line(L,431,R,431)
    xs=[L+13,265,354,456,R-5]
    for i,label in enumerate(('Strategy','Latest close','20D average','Beta contribution','Risk share')):
        text(xs[i],446,label,8.8,MUTED,True,i>0)
    line(L,453,R,453)
    for i,row in enumerate(contribution_rows(z)):
        top=470+24*i
        total=i==len(STRATEGIES)
        if total:
            block(L,top-15,R-L,23,'#edf5f5')
        else:
            block(L+1,top-7,7,7,PALETTE[i])
        text(xs[0],top,row[0],9.5,INK,True)
        for j,v in enumerate(row[1:],1):
            text(xs[j],top,v,10,TEAL if total else INK,total or j==4,True)
        line(L,top+8,R,top+8)
    text(L,567,'Average exposure uses the opening position for each return. Beta contributions use the booked strategy returns after costs.',8.5,MUTED)
    text(L,579,'The standalone core can differ slightly from its contribution within the combined book. Figures may differ due to rounding.',8.5,MUTED)
    if forward['target']:
        date,target=forward['target']
        text(L,594,f"Next model reset on {stamp(date)}   /   Crowd Sentiment target {target:.1%} of NAV. The table shows the last close.",9,TEAL,True)
    text(L,618,'Daily share of combined variance',13,INK,True)
    daily=z['daily']
    total=daily.sum(axis=1)
    peak=total.nlargest(2)
    text(L,639,f"{peak.index[0]:%d %b} and {peak.index[1]:%d %b} contributed {peak.sum():.1%} of combined variance.",10,INK,True)
    left=L+30
    stride=(R-left)/len(daily)
    low=min(-.02,float(daily.clip(upper=0).sum(axis=1).min()))
    high=float(daily.clip(lower=0).sum(axis=1).max())
    py=lambda v:724-(v-low)/(high-low)*70
    for v in [0,high/2,high]:
        line(left,py(v),R,py(v),MUTED if v==0 else RULE)
        text(left-5,py(v)+3,f'{v:.0%}',8.5,MUTED,right=True)
    for i,(date,row) in enumerate(daily.iterrows()):
        x=left+(i+.5)*stride
        neg=pos=0.
        for k,col in zip(STRATEGIES,PALETTE):
            value=row[k]
            if value>=0:
                top=pos+value
                pos=top
            else:
                top=neg
                neg+=value
            block(x-7,py(top),14,abs(py(value)-py(0)),col)
        if i in (0,4,9,14,19):
            text(x-12,739,date.strftime('%d %b'),8.5,MUTED)
    text(L,756,'Bars split the 20-session variance by day and strategy. A negative segment offsets risk. Each share equals the covariance',8.6,MUTED)
    text(L,768,'of the strategy contribution and combined return divided by combined variance. Exposure is a percentage of opening NAV.',8.6,MUTED)
    line(L,780,R,780)
    text(L,795,f"Forward paper ledger after costs   /   {z['count']} returns available   /   Short sample. Estimates can change substantially.",8.6,MUTED)
    text(L,808,'Realised risk reflects changing positions. It does not estimate the risk of holding current weights constant.',8.6,MUTED)
    c.showPage()
    if study and 'handover' in study:
        beta,shares,closing = study['beta'],study['shares'],study['closing']
        hand,entry,end = study['handover'],study['entry'],study['end']
        if end != z['day'] or hand != pd.Timestamp(z['opening']):
            raise ValueError("Different risk cut-offs")
        recent = beta.index[-28]
        overlap = study.get('overlap_end',end)
        active20 = int((closing.sentiment.shift().iloc[-20:] > 1e-8).sum())
        n = int((beta.index[-63:]>hand).sum())
        active = int((closing.sentiment.shift().iloc[-63:] > 1e-8).sum())
        last = beta.iloc[-1]
        sent = shares.sentiment.iloc[-1]
        tint = '#e4f3ee'
        text(L,32,'COMBINED PORTFOLIO    /    SIMULATION AND FORWARD RECORD',8.6,MUTED,True)
        text(R,32,stamp(end)+'   /   USD',9,MUTED,True,True)
        line(L,41,R,41,INK,1)
        text(L,69,'How sentiment changed portfolio risk',24,font='Times-Roman')
        text(L,89,f"63-session beta   /   Combined {last.combined:.3f}    Core {last.core:.3f}    Sentiment {study['component_beta'].sentiment:+.3f} over {active} active sessions",10.1,INK,True)
        text(L,104,f"Last 20 sessions   /   Combined beta {z['metrics']['combined']['beta']:.2f}    Core {z['metrics']['core']['beta']:.2f}    Sentiment active for {active20} sessions",9.4,MUTED)
        block(L,117,12,9,tint)
        line(L,117,L,126,TEAL,1)
        text(L+18,125,f"Shaded from {stamp(hand)} (forward opening). Latest 63 returns include {63-n} simulated and {n} booked.",9,TEAL,True)

        def key(y, items):
            x=L
            for label, values, col in items:
                line(x,y-3,x+13,y-3,col,2)
                text(x+18,y,label,9,col,True)
                x+=stringWidth(label,'Helvetica-Bold',9)+37

        def chart(x1,x2,y,h,start,items,ticks,pct=True,detail=False,wide=False):
            # Python months are 1-indexed. All three details use the same calendar spacing.
            px=lambda t:x1+(t-start)/(end-start)*(x2-x1)
            pieces=[v.loc[start:] for _,v,_ in items]
            lo=min(ticks[0],min(v.min() for v in pieces))
            hi=max(ticks[-1],max(v.max() for v in pieces))
            if pct:
                lo,hi=min(-.025,lo),max(hi,ticks[-1]+.025)
            py=lambda v:y+h-(v-lo)/(hi-lo)*h
            block(px(max(hand,start)),y,x2-px(max(hand,start)),h,tint)
            for t in ticks:
                line(x1,py(t),x2,py(t))
                text(x1-5,py(t)+2.8,f'{t:.0%}' if pct else f'{t:.2f}',8.5,MUTED,right=True)
            if detail:
                dates=[start]
                if wide and px(entry) > x1+60:
                    dates.extend([entry,hand])
                elif x1+35 < px(hand) < x2-52:
                    dates.append(hand)
                if wide:
                    for dt in pd.date_range(start,end,freq='W-MON'):
                        if px(dates[-1])+54 < px(dt) < x2-42:
                            dates.append(dt)
                elif len(dates)==1:
                    dates.append(beta.index[-14])
                dates.append(end)
            else:
                dates=[start,*pd.date_range(start,end,freq='2QS'),end]
                dates=[t for t in dates if t in (start,end) or x1+47 < px(t) < x2-47]
            for t in dates:
                if t not in (start,end,hand):
                    line(px(t),y,px(t),y+h)
                label=t.strftime('%d %b' if detail else "%b '%y")
                offset=0 if t==start else -stringWidth(label,'Helvetica',8.5) if t==end else -stringWidth(label,'Helvetica',8.5)/2
                if detail and t == hand and t != start:
                    offset=0
                if wide and t not in (start,end) and t in (entry,hand):
                    offset=-stringWidth(label,'Helvetica',8.5) if t==entry else 0
                text(px(t)+offset,y+h+14,label,8.5,MUTED)
            c.saveState()
            c.setDash(2,2)
            if hand >= start:
                line(px(hand),y,px(hand),y+h,TEAL,.85)
            c.restoreState()
            for (label,values,col),v in zip(items,pieces):
                c.setStrokeColor(HexColor(col))
                c.setLineWidth(1.55 if detail else 1.15)
                path=c.beginPath()
                previous=None
                for date,value in v.items():
                    if previous is None:
                        path.moveTo(px(date),H-py(value))
                    else:
                        if wide and values is items[0][1]:
                            path.lineTo(px(date),H-py(previous))
                        path.lineTo(px(date),H-py(value))
                    previous=value
                c.drawPath(path)
                if detail:
                    c.setFillColor(HexColor(col))
                    c.circle(x2,H-py(v.iloc[-1]),1.95,fill=1,stroke=0)

        def panels(y,title,items,left_ticks,right_ticks,pct):
            text(L,y,title,12,INK,True)
            key(y+18,items)
            text(R,y+18,'Recent detail' if pct else 'Recent detail  /  enlarged scale',8.5,MUTED,True,True)
            chart(L+30,346,y+33,97,beta.index[0],items,left_ticks,pct)
            chart(390,R-4,y+33,97,recent,items,right_ticks,pct,True)

        def ticks(values, minimum_step):
            low,high = min(v.min() for v in values),max(v.max() for v in values)
            step=max(minimum_step,math.ceil((high-low)*100/4)/100)
            lo=math.floor(low/step)*step
            return [lo+i*step for i in range(max(4,math.ceil((high-lo)/step))+1)]

        panels(155,'01    Rolling 63-session beta to the S&P 500 total-return proxy',[
            (f'ETF core   {last.core:.3f}',beta.core,SLATE),
            (f'Combined   {last.combined:.3f}',beta.combined,TEAL)],
            [0,.3,.6,.9,1.2],ticks([beta.core.loc[recent:],beta.combined.loc[recent:]],.03),False)
        scale=[0,.25,.5,.75,1]
        panels(335,'02    Rolling 63-session share of combined variance',[
            (f'{label}   {shares[k].iloc[-1]:.1%}',shares[k],col)
            for label,k,col in zip(NAMES,STRATEGIES,PALETTE)],scale,scale,True)
        text(L,515,'03    Recent Crowd Sentiment exposure and risk',12,INK,True)
        avg=study['exposure'].sentiment
        recent_lines=[(f'Closing exposure   {closing.sentiment.iloc[-1]:.1%}',closing.sentiment,TEAL),
                      (f'63-session average opening exposure   {avg.iloc[-1]:.1%}',avg,SLATE),
                      (f'63-session risk share   {sent:.1%}',shares.sentiment,GOLD)]
        key(534,recent_lines)
        chart(L+30,R-4,561,115,recent,recent_lines,ticks([v.loc[recent:].clip(lower=0) for _,v,_ in recent_lines],.10),True,True,True)
        if recent < entry:
            text(L+30,552,f'{entry:%d %b}   /   {closing.sentiment.at[entry]:.0%} entry at close',9,INK,True)
            text(222,552,f'{hand:%d %b}   /   Forward record opens',9,TEAL,True)
        else:
            text(L+30,552,f'Last 28 closes   /   {stamp(recent)} to {stamp(end)}',9,INK,True)
        if 'sentiment_pp' in z:
            text(L,715,f"Last 20 sessions   /   Crowd Sentiment contributed {z['sentiment_pp']:+.2f} pp to a combined return of {z['combined_return']:+.2%} after costs.",9.2,INK,True)
        else:
            text(L,715,f"Simulation entry on {stamp(entry)}. Forward record opened on {stamp(hand)}.",9.2,INK)
        line(L,731,R,731)
        text(L,749,f"Overlap check   /   {hand:%d %b} to {overlap:%d %b %Y} after costs     Simulation {study['sim_return']:+.3%}     Forward {study['forward_return']:+.3%}     Difference {(study['sim_return']-study['forward_return'])*10000:+.2f} bp",9.1,INK,True)
        text(L,764,'The simulation carried the position from entry. The forward book opened at target. The charts use booked returns after that close.',8.6,MUTED)
        text(L,779,'Risk share measures each strategy’s covariance with the portfolio divided by portfolio variance. Negative shares offset risk.',8.6,MUTED)
        text(L,794,f"Sources   /   Archived model, dated signals, forward paper ledger and adjusted SPY closes. {len(beta)} dates with 63 matched returns each.",8.6,MUTED)
        text(L,809,f"The frozen study carried forward {study['carried']} core marks through {stamp(study['frozen_end'])}. The extension uses every subsequent US close.",8.6,MUTED)
        c.showPage()
    elif study:
        def trend(y, title, lines, percent=True):
            text(L,y,title,12,bold=True)
            x=L
            for label,values,col in lines:
                line(x,y+15,x+14,y+15,col,2)
                text(x+19,y+18,label,9,col,True)
                x+=stringWidth(label,'Helvetica-Bold',9)+39
            low=min(0,min(v.min() for _,v,_ in lines))
            high=max(v.max() for _,v,_ in lines)
            step=.25 if percent else .3
            hi=math.ceil((high-0.003)/step)*step
            lo=math.floor((low+0.003)/step)*step
            hi=max(step,hi)
            left,right=L+32,R-4
            start,end=study['start'],study['end']
            px=lambda t:left+(t-start)/(end-start)*(right-left)
            py=lambda value:y+145-(value-lo)/(hi-lo)*111
            for i in range(round((hi-lo)/step)+1):
                value=lo+i*step
                line(left,py(value),right,py(value))
                label=f'{value:.0%}' if percent else f'{value:.1f}'
                text(left-6,py(value)+3,label,8.5,MUTED,right=True)
            for dt in pd.date_range(start,end,freq='2QS'):
                if left+42 < px(dt)<right-42:
                    line(px(dt),py(0),px(dt),py(hi))
                    text(px(dt)-18,y+161,dt.strftime('%b %Y'),8.5,MUTED)
            text(left,y+161,start.strftime('%b %Y'),8.5,MUTED)
            text(right,y+161,end.strftime('%b %Y'),8.5,MUTED,right=True)
            for label,values,col in lines:
                c.setStrokeColor(HexColor(col))
                c.setLineWidth(1.35)
                series=c.beginPath()
                for i,(date,v) in enumerate(values.items()):
                    (series.lineTo if i else series.moveTo)(px(date),H-py(v))
                c.drawPath(series)

        beta,shares,exposure = study['beta'],study['shares'],study['exposure']
        peak=shares.sentiment.idxmax()
        text(L,32,'COMBINED BACKTEST    /    HISTORICAL SIMULATION',8.6,MUTED,True)
        text(R,32,'Study ends '+stamp(study['end'])+'   /   USD',9,MUTED,True,True)
        line(L,41,R,41,INK,1)
        text(L,69,'How the overlays changed risk',24,font='Times-Roman')
        last=beta.iloc[-1]
        text(L,88,f"At {stamp(study['end'])}, 63-session beta was {last.combined:.2f} for combined and {last.core:.2f} for core.",10.2)
        if study['overlay_off']:
            text(L,103,f"Both overlays were off for all 63 sessions. The forward book opened on {stamp(pd.Timestamp(z['opening']))} with {z['opening_sentiment']:.0%} in sentiment.",9.3,MUTED)
        trend(133,'01    Rolling 63-session beta to the S&P 500 total-return proxy',[
            ('ETF core alone',beta.core,SLATE),('Combined',beta.combined,TEAL)],False)
        trend(337,'02    Rolling 63-session share of combined variance',[
            (label,shares[k],col) for label,k,col in zip(NAMES,STRATEGIES,PALETTE)])
        text(L,520,f"On {stamp(peak)}, sentiment was {study['closing'].loc[peak,'sentiment']:.1%} at the close but accounted for {shares.loc[peak,'sentiment']:.1%} of variance over the prior 63 sessions.",9,INK,True)
        trend(548,'03    Crowd Sentiment exposure and risk share',[
            ('Closing exposure',study['closing'].sentiment,'#89999f'),
            ('63-session average opening exposure',exposure.sentiment,SLATE),
            ('63-session risk share',shares.sentiment,GOLD)])
        line(L,730,R,730)
        text(L,748,f"Historical simulation after costs. All {len(beta)} chart dates use the same 63 consecutive NYSE returns for beta and risk shares.",8.7,MUTED)
        source = 'Local adjusted SPY closes, checked against the published benchmark on common dates.' if study['local_spy'] else 'Published SPY adjusted closes.'
        text(L,760,'Benchmark: '+source,8.7,MUTED)
        text(L,772,'Closing exposure shows the position on each date. The rolling figures also reflect earlier positions, including those since closed.',8.7,MUTED)
        text(L,784,f"The study carried forward {study['carried']} core marks between {stamp(study['study_start'])} and {stamp(study['end'])}.",8.7,MUTED)
        text(L,805,'The forward record starts '+stamp(pd.Timestamp(z['opening']))+'. No returns are assumed between the two records.',8.7,INK,True)
        c.showPage()
    c.save()


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--book', type=Path, required=True)
    parser.add_argument('--data', type=Path, default=Path('docs/data'))
    parser.add_argument('--study-spy', type=Path, help='Private adjusted SPY parquet for all study sessions')
    parser.add_argument('--output', type=Path, required=True)
    args=parser.parse_args()
    def read(path):
        return json.loads(path.read_bytes())
    dataset=read(args.data/'portfolio-multi-strategy-portfolio.json')
    draw(build(dataset, read(args.data/'combined-model.json'), read(args.book)), args.output,
         study_trends(dataset, read(args.data/'combined-backtest.json'),
                      pd.read_parquet(args.study_spy,columns=['SPY']).SPY if args.study_spy else None))
