"""HTML email and A4 dossier, rendered from one verified report object."""
from __future__ import annotations

from html import escape
from pathlib import Path
from dataclasses import dataclass
import math

from morning_report import PAGE, URL, fmt
from morning_signals import close_label, PERIODS
from attribution_presentation import bp, comparison_rows, leaders, bridge_text, daily_drivers, etf_label
from return_context import rows as context_rows
from return_context_visuals import RiskMove, ETFMove, LIMIT
from portfolio_commentary import build as build_commentary, digest_view

INK, MUTED, GREEN, RED, BORDER = '#1a1a18', '#5c5c56', '#146c43', '#a93226', '#e2e0d8'
BLUE, CYAN, TRACK = '#1d4ed8', '#0e7490', '#eeeee8'
SPY_LABEL = 'S&P 500 TR proxy'
SPY_BASIS = 'S&P 500 total-return proxy: SPY adjusted close, including distributions and fund expenses; not the exact index return.'


@dataclass(frozen=True)
class ExcessValue:
    """Arithmetic excess in percentage points, without mixing bar scales."""
    value: float | None

    @property
    def text(self):
        return '-' if self.value is None else f'{self.value*100:+.2f}pp'

    @property
    def colour(self):
        return MUTED if self.value is None or self.value == 0 else GREEN if self.value > 0 else RED


def excess(row):
    return ExcessValue(None if row.get('SPY') is None else row['model']-row['SPY'])


@dataclass(frozen=True)
class BarValue:
    value: float | None
    scale: float
    kind: str = 'return'
    label: str | None = None

    @property
    def text(self):
        return self.label if self.label is not None else pct(self.value)

    @property
    def fraction(self):
        if self.value is None or not math.isfinite(self.value): return 0
        if self.scale <= 0 or abs(self.value) > self.scale + 1e-12:
            raise ValueError('Bar scale must contain the complete observation')
        return abs(self.value) / self.scale

    @property
    def colour(self):
        if self.kind == 'weight': return BLUE
        if self.kind == 'risk': return CYAN
        if self.value is None or self.value == 0: return MUTED
        return GREEN if self.value > 0 else RED


def bar_html(value):
    label=escape(value.text)
    if value.value is None:
        return f'<span style="color:{MUTED}">{label}</span>'
    return (f'<span style="color:{value.colour};font-weight:bold">{label}</span>'
            f'<div aria-hidden="true" style="height:4px;background:{TRACK};margin-top:5px;width:100%">'
            f'<div style="height:4px;width:{value.fraction*100:.4f}%;background:{value.colour}"></div></div>')


def return_scale(r):
    return max([abs(x[k]) for x in r['performance'] for k in ('model','SPY','AOR')
                if x.get(k) is not None] + [.000001])


def drawdown_bar(r):
    worst=abs(r['risk_rows'][0]['max_dd'])
    return BarValue(r['current_dd'],max(worst,abs(r['current_dd']),.000001),label=pct(r['current_dd']))


def pct(x):
    return fmt(x, True)


def number(x):
    return fmt(x)


def shell(title, content, wide=False):
    # Inline properties carry the layout in email clients; CSS adds phone refinements.
    width = 800 if wide else 640
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light"><title>{escape(title)}</title>
<style>html{{-webkit-text-size-adjust:100%}}body{{margin:0;background:#fafaf8;color:{INK};font:16px/1.6 Arial,sans-serif}}p{{max-width:70ch}}a{{color:#1d4ed8}}.wrap{{max-width:{width}px;margin:auto;padding:32px 24px}}.card{{border:1px solid {BORDER};border-radius:8px;padding:18px;background:#ffffff}}h1{{font:36px/1.15 Georgia,serif;margin:8px 0 16px}}h2{{font-size:18px;margin:26px 0 8px}}.small{{font-size:13px;color:{MUTED}}}@media(max-width:740px){{.risk-plot{{display:block!important;width:100%!important;max-width:500px!important;margin:12px auto!important}}.risk-stat{{width:50%!important}}}}@media(max-width:480px){{td.wrap{{padding:18px 14px!important;font-size:16px!important}}h1{{font-size:30px}}.card{{padding:12px}}th,td{{font-size:14px!important;padding:8px 4px!important}}}}@media(max-width:480px){{.risk-grid td,.risk-grid th{{font-size:12px!important;padding:7px 2px!important}}}}.perf th,.perf td{{padding:4px 6px;border-bottom:1px solid #e2e6e6;text-align:right;white-space:nowrap}}.perf th:first-child,.perf .start{{text-align:left}}.perf .start{{color:#506175;font-size:12px}}.perf .lead{{background:#edf6f5;font-weight:bold}}.perf thead th{{font-size:13px;color:#344c60}}@media(max-width:620px){{.perf .start{{display:none!important}}.perf td,.perf th{{font-size:12px!important;padding:5px 2px!important}}}}@media(max-width:370px){{.perf td,.perf th{{font-size:11px!important;padding:5px 1px!important}}}}</style></head>
<body style="margin:0;background:#fafaf8;color:{INK};font-family:Arial,sans-serif;font-size:16px;line-height:1.6"><table role="presentation" align="center" width="100%" style="width:100%;max-width:{width}px;margin:0 auto;border-collapse:collapse"><tr><td class="wrap" style="padding:20px 16px;background:#fff">
<p style="font-size:12px;letter-spacing:1.2px;color:{MUTED};margin:0">MULTI-STRATEGY PORTFOLIO / PAPER MODEL</p>{content}
<p class="small" style="font-size:13px;color:{MUTED};border-top:1px solid {BORDER};padding-top:18px"><a href="{PAGE}">Open dashboard</a> &nbsp;|&nbsp; <a href="{URL}">Source data</a><br>Personal model portfolio. USD. Hypothetical returns, not account performance.</p></td></tr></table></body></html>'''


def delay_html(expected, reasons):
    return shell('Portfolio data is delayed', '<h1 style="font-family:Georgia,serif;font-size:32px;line-height:1.2">The morning report is waiting for verified data.</h1>'
                 +f'<p>Expected US close: <strong>{escape(expected)}</strong>.</p>'
                 +'<div class="card" style="background:#ffffff;border:1px solid #e2e0d8;border-left:5px solid #b45309;padding:18px">'
                 +'<p style="margin-top:0">'+escape('; '.join(reasons))+'</p>'
                 +'<p style="margin-bottom:0">The full report and PDF will follow once the checks pass. No stale performance figures are being presented as overnight returns.</p></div>')


SHORT_PERIOD = {'1 session':'1D', '1 week':'1W', '1 month':'1M', '3 months':'3M', '1 year':'1Y', 'Since inception':'Inception'}


def period_label(row):
    return SHORT_PERIOD.get(row['period'], row['period']) + ('*' if row.get('linked') else '')


def impact(value):
    return '0.00' if abs(value)<.00005 else f'{value*100:+.2f}'


def basis_note(section):
    date = close_label(section["opening"])
    if section.get("has_simulation"):
        return f"* Includes simulation through {date}, then forward paper returns after costs."
    return f"Forward paper returns after costs from {date}."


def inception_note(section):
    return next((f"{period_label(row)} also covers the combined record since inception."
                 for row in section.get('rows', []) if row.get('since_inception')), '')


def combined_email(section, core_rows=()):
    """One row per matched valuation window, with one benchmark for both books."""
    rows=section['rows']
    core={row['period']:row for row in core_rows}
    body='<section id="combined-performance">'
    text=[]
    if rows:
        headers=('Period','Start','Combined','Core','SPY','Combined excess','Core excess')
        text.append(' | '.join(headers)+' (excess in pp)')
        body+=('<table class="perf" cellpadding="4" width="100%" style="width:100%;'
               'border-collapse:collapse;font-size:14px;line-height:1.25;color:#172a3b">'
               '<thead style="background:#f3f5f3"><tr>')
        classes=('','start','lead','','','lead','')
        for name,cls in zip(headers,classes):
            label=name.replace(' excess','<br>excess')
            body+=f'<th scope="col" class="{cls}">{label}</th>'
        body+='</tr></thead><tbody>'
        for row in rows:
            peer=core.get(row['period'])
            if peer is not None:
                if (peer['start'],peer['end'])!=(row['start'],row['end']):
                    raise ValueError('Email performance dates differ')
                if (peer.get('SPY') is None)!=(row.get('SPY') is None) or (
                        row.get('SPY') is not None and not math.isclose(peer['SPY'],row['SPY'],abs_tol=1e-8)):
                    raise ValueError('Email benchmark returns differ')
            start=close_label(row['start'])
            model=row['model']
            rel,core_rel=excess(row),excess(peer or {})
            values=[period_label(row),start,pct(model),pct(peer['model']) if peer else '-',
                    pct(row['SPY']) if row.get('SPY') is not None else '-',
                    rel.text.removesuffix('pp'),core_rel.text.removesuffix('pp')]
            text.append(' | '.join(values))
            body+=f'<tr><th scope="row" title="{start}">{values[0]}</th>'
            colours=[None,GREEN if model>0 else RED if model<0 else INK,None,None,rel.colour,core_rel.colour]
            for value,cls,colour in zip(values[1:],classes[1:],colours):
                style=f' style="color:{colour}"' if colour else ''
                body+=f'<td class="{cls}"{style}>{value}</td>'
            body+='</tr>'
        body+='</tbody></table>'
        key='SPY is the S&P 500 total-return proxy. Excess in pp.'
        body+=f'<p class="small" style="margin:5px 0 0;line-height:1.35">{escape(key)}</p>'
        text.append(key)
    if section.get("has_simulation"):
        basis=basis_note(section)
        body+='<p class="small" style="margin:2px 0;line-height:1.35;max-width:78ch">'+escape(basis)+'</p>'
        text.append(basis)
    note = section['note'] or inception_note(section)
    if rows and any(row['SPY'] is None for row in rows):
        note = (note+' SPY unavailable on matched closes.').strip()
    if note:
        body += '<p class="small">'+escape(note)+'</p>'
        text.append(note)
    return body+'</section>', text


def daily_result(r):
    for row in r.get('combined_performance', {}).get('rows', []):
        if row['period'] == '1 session':
            return 'Combined', row
    return 'Core', next(row for row in r['performance'] if row['period'] == '1 session')


def report_subject(r):
    label, row = daily_result(r)
    result = f'{label} {pct(row["model"])}'
    if row.get('SPY') is not None:
        result += f' vs S&P 500 proxy {pct(row["SPY"])}'
    return f'[Multi-Strategy Portfolio] {result} | {close_label(r["nav_date"])}'


def historical_line(history):
    full = history["rows"][-1]
    return (f"Combined backtest · {close_label(full['start'])} to {close_label(full['end'])}. "
            f"USD CAGR after costs {pct(full['model'])} vs {pct(full['SPY'])} for the S&P 500 TR proxy (SPY).")


def risk_digest(panel,notes):
    """Keep figures and strategy rows available even when images are blocked."""
    heading='Combined portfolio risk'
    small='font-size:13px;color:#4d6071;line-height:1.4;margin:5px 0'
    body=[f'<section id="combined-risk"><h2 style="margin:16px 0 2px">{heading}</h2>',
          f'<p style="{small}">{escape(panel["window"])}</p>',
          '<div style="background:#edf5f5;margin:10px 0 4px">']
    plain=['',heading,panel['window']]
    for index,(name,value,comparison) in enumerate(panel['metrics']):
        colour='#a94906' if index==0 else '#006c63'
        body.append('<div class="risk-stat" style="display:inline-block;width:25%;vertical-align:top">'
                    '<div style="padding:10px 8px;font-size:13px;line-height:1.4;color:#344c60">'
                    f'<b>{escape(name)}</b><br><strong style="font-size:24px;color:{colour}">{value}</strong>'
                    f'<br>{comparison}</div></div>')
        plain.append(f'{name} {value} | {comparison}')
    body.append(f'</div><p style="{small}">{escape(notes[0])}</p>')
    plain.extend([notes[0],''])
    for i,chart in enumerate(panel['charts']):
        gap='3%' if i==0 else '0'
        body.append(f'<img class="risk-plot" width="368" style="width:48%;height:auto;vertical-align:top;margin:16px {gap} 4px 0" '
                    f'src="{chart["src"]}" alt="{escape(chart["alt"],quote=True)}">')
        plain.append(chart['alt'])
    body.append(f'<p style="{small}">{escape(panel["caption"])}</p>')
    title='20-session risk contributions'
    body.append(f'<h3 style="font-size:16px;margin:16px 0 6px">{title}</h3>')
    plain.extend([panel['caption'],'',title])
    headers=['Strategy','Latest equity','Avg. equity','Beta contrib.','Risk share']
    body.append('<table class="risk-grid" style="width:100%;border-collapse:collapse;font-size:14px;line-height:1.3">')
    for i,row in enumerate([headers,*panel['rows']]):
        total=i==len(panel['rows'])
        bg='#edf5f5' if total else '#fff'
        colour='#006c63' if total else '#172a3b' if i else '#4d6071'
        body.append(f'<tr style="background:{bg};color:{colour}">')
        for j,item in enumerate(row):
            tag='th' if not i or not j else 'td'
            scope=' scope="col"' if not i else ' scope="row"' if not j else ''
            align='left' if not j else 'right'
            weight='bold' if total or not i or j==4 else 'normal'
            marker=''
            if not j and i and not total:
                marker='border-left:3px solid '+('#445a82','#bd580d','#814575')[i-1]+';'
            body.append(f'<{tag}{scope} style="{marker}border-bottom:1px solid #d7dfe4;text-align:{align};'
                        f'font-weight:{weight};padding:7px 4px">{escape(item)}</{tag}>')
        body.append('</tr>')
        plain.append(' | '.join(row))
    foot='Equity is shown as % of NAV. Averages use opening positions. Risk share is the share of realised variance.'
    body.extend(['</table>',f'<p style="{small}">{foot}</p>',
                 f'<p style="font-size:14px;margin:8px 0">{escape(notes[1])}</p></section>'])
    return ''.join(body),plain+[foot,'',notes[1]]


def email_digest(r, preview=False):
    """Render the same morning readout for HTML and plain-text MIME parts."""
    one = next(row for row in r['performance'] if row['period'] == '1 session')
    label, daily = daily_result(r)
    title = f'{label} {pct(daily["model"])} (1D)'
    date_line = f'US close {close_label(r["nav_date"])} · USD'
    body = '<h1 style="margin:4px 0;font:28px/1.18 Georgia,serif">' + escape(title) + '</h1>'
    body += '<p style="margin:0 0 10px;color:#525650">' + escape(date_line) + '</p>'
    text = [title, date_line]
    if preview:
        body = '<p style="color:#805200">Design preview</p>' + body
        text.insert(0, 'Design preview')
    if r.get('combined_performance'):
        peers=list(r['performance'])
        if r.get('inception_core'):
            peers.append(r['inception_core'])
        block, lines = combined_email(r['combined_performance'],peers)
        body += block
        text.extend(['', *lines])

    if not r.get('combined_performance',{}).get('rows'):
        periods = {row['period']: row for row in r['performance']}
        body += '<table style="width:100%;max-width:540px;border-collapse:collapse"><thead><tr>'
        headers = ('Period', 'Core', 'S&P 500 TR proxy', 'Excess')
        for index, header in enumerate(headers):
            align = 'right' if index else 'left'
            body += f'<th scope="col" style="text-align:{align};padding:4px;font-size:13px;color:{MUTED}">{escape(header)}</th>'
        body += '</tr></thead><tbody>'
        text.append(' · '.join(headers))
        for key, label in [('1 session', '1D'), ('1 week', '1W'), ('YTD', 'YTD')]:
            row = periods.get(key, {})
            relative = excess(row)
            model = pct(row['model']) if 'model' in row else '–'
            proxy = pct(row['SPY']) if row.get('SPY') is not None else '–'
            values = (model, proxy, relative.text)
            cell = f'padding:5px 4px;border-top:1px solid {BORDER}'
            body += f'<tr><th scope="row" style="{cell};text-align:left">{label}</th>'
            for value, colour in zip(values, (INK, MUTED, relative.colour)):
                body += f'<td style="{cell};text-align:right;white-space:nowrap;color:{colour}">{value}</td>'
            body += '</tr>'
            text.append(' · '.join((label, *values)))
        body += '</tbody></table>'

    if r.get('risk_update'):
        block,lines=risk_digest(r['risk_panel'],r['risk_update'])
        body+=block
        text.extend(lines)
    history = r.get('combined_performance', {}).get('history')
    if history:
        line = historical_line(history)
        body += f'<p style="font-size:13px;color:{MUTED}">{escape(line)}</p>'
        text.extend(['', line])

    if r.get('combined_signals'):
        heading = 'Combined model signals'
        body += '<h2>'+heading+'</h2>'
        text.extend(['',heading])
        for line in r['combined_signals']:
            body += '<p style="margin:4px 0;max-width:68ch">'+escape(line)+'</p>'
            text.append(line)

    period = r['attribution']['periods']['1D']
    selected, bridge = daily_drivers(r['attribution'], r.get('etf_return_context'), one)
    heading = 'Daily drivers of core excess return' if bridge else 'Largest daily core ETF contributions'
    body += f'<h2>{heading}</h2>'
    text.extend(['', heading])
    coverage = period.get('coverage')
    if period['status'] != 'unavailable' and coverage is not None and coverage < 1:
        missing = sorted((row for row in period['etf'] if row['contrib'] is None and row['avg_weight'] > 0),
                         key=lambda row: (-row['avg_weight'], row['ticker']))
        notice = f'{coverage:.1%} of held weight priced.'
        if missing:
            missing_weight = sum(row['avg_weight'] for row in missing)
            tickers = ', '.join(f'{row["ticker"]} {row["avg_weight"]:.2%}' for row in missing)
            notice += f' Missing marks on {missing_weight:.2%} of starting NAV ({tickers}).'
        body += ('<p style="margin:8px 0;padding:8px 10px;background:#fff5de;color:#634700">'
                 '<strong>Attribution provisional</strong> · ' + escape(notice) + '</p>')
        text.append('Attribution provisional · ' + notice)
    if selected:
        headers = ('ETF', '1D return', 'Start wt.', 'Impact') + (('Active',) if bridge else ())
        body += '<table style="width:100%;max-width:600px;border-collapse:collapse"><thead><tr>'
        for i, header in enumerate(headers):
            align = 'right' if i else 'left'
            body += f'<th scope="col" style="padding:4px;text-align:{align};font-size:13px;color:{MUTED}">{header}</th>'
        body += '</tr></thead><tbody>'
        text.append(' · '.join(headers))
    for row in selected:
        holding = etf_label(row['ticker'], row['name'])
        etf_return = pct(row['usd_return']) if row['usd_return'] is not None else '–'
        weight = f'{row["avg_weight"]:.2%}'
        impact = bp(row['contrib'])
        colour = GREEN if row['contrib'] > 0 else RED
        cell = f'padding:6px 4px;border-top:1px solid {BORDER};vertical-align:top'
        body += f'<tr><th scope="row" style="{cell};text-align:left;font-weight:normal">{escape(holding)}</th>'
        for value in (etf_return, weight):
            body += f'<td style="{cell};text-align:right;white-space:nowrap">{value}</td>'
        body += f'<td style="{cell};text-align:right;white-space:nowrap;color:{colour}">{impact}</td>'
        values = [holding, etf_return, weight, impact]
        if bridge:
            active = bp(row['active'])
            colour = GREEN if row['active'] > 0 else RED
            body += f'<td style="{cell};text-align:right;white-space:nowrap;color:{colour}"><strong>{active}</strong></td>'
            values.append(active)
        body += '</tr>'
        text.append(' · '.join(values))
    if selected:
        body += '</tbody></table>'
    notes = []
    if period['status'] == 'unavailable':
        notes.append('Daily ETF attribution is unavailable.')
    elif bridge:
        if selected and selected[0]['ticker'] == 'SHY':
            holding = selected[0]
            notes.append(f'The {holding["avg_weight"]:.1%} allocation to {etf_label("SHY")} had the largest '
                         f'measured active impact ({bp(holding["active"])} versus SPY).')
        notes.append('Active = start weight × (ETF USD return in the model − SPY return). Ranked by absolute active impact.')
        if period.get('includes_live_tail') and period.get('holiday_carries'):
            notes.append('On local exchange holidays the live model carries the last USD close, including its exchange rate.')
        notes.append(f'Shown {bp(bridge["shown"])} · other priced {bp(bridge["other"])} · '
                     f'unassigned {bp(bridge["unassigned"])} = model excess {bp(bridge["total"])}.')
    elif not selected:
        notes.append('No signed contribution among priced holdings.')
    else:
        net = bp(sum(row['contrib'] for row in selected))
        notes.append(f'Combined impact {net}, versus {bp(period["model_return"])} for the model. '
                     'Matched daily benchmark attribution unavailable.')
    if period['status'] == 'review':
        notes.append(f'Attribution under review. ETF residual {bp(period["etf_residual"])}, '
                     f'strategy residual {bp(period["strategy_residual"])}.')
    note = ' '.join(notes)
    body += '<p style="margin:8px 0;color:#525650;font-size:13px">' + escape(note) + '</p>'
    text.append(note)

    trial = r.get('risk_trial')
    if trial:
        body += '<h2>' + escape(trial['heading']) + '</h2>'
        text.extend(['', trial['heading']])
        for line in trial['lines']:
            body += '<p style="margin:4px 0;max-width:68ch">' + escape(line) + '</p>'
            text.append(line)

    market = None if r.get('portfolio_only') else build_commentary(r).get('spotlight')
    if market:
        timing = ' · after the US close' if market['after_close'] else ''
        heading = 'Market watch' + timing
        body += '<section id="market-watch"><h2>' + heading + '</h2>'
        body += ('<p style="margin:0;max-width:68ch"><strong>' + escape(market['title']) +
                 '</strong> (' + escape(market['confidence']) + ').</p>')
        exposure = digest_view(market)
        body += '<p style="margin:4px 0">' + escape(exposure) + '</p>'
        holdings = 'Linked holdings: ' + ', '.join(market['held'])
        links = [f'<a href="{escape(s["url"], quote=True)}">Source {i}</a>' for i,s in enumerate(market['sources'],1)]
        body += '<p style="margin:4px 0;font-size:13px">' + escape(holdings) + ' · ' + ' / '.join(links) + '</p></section>'
        text.extend(['', heading, f'{market["title"]} ({market["confidence"]}).', exposure, holdings])
        text.extend(s['publisher'] + ' · ' + s['url'] for s in market['sources'])
    if r.get('dashboard_note'):
        body += '<p style="font-size:13px;color:#525650">' + escape(r['dashboard_note']) + '</p>'
        text.append(r['dashboard_note'])
    attachment = 'Attached PDF · ETF and strategy attribution, performance and risk.'
    body += '<p style="border-top:1px solid #deded8;padding-top:12px"><strong>' + escape(attachment) + '</strong></p>'
    basis = 'S&P 500 total-return proxy uses SPY adjusted close.'
    body += '<p style="margin:0;font-size:13px;color:#525650">' + basis + '</p>'
    text.extend(['', attachment, basis, 'Personal paper portfolio · USD', 'Dashboard: ' + PAGE, 'Source data: ' + URL])
    return shell(title, body, wide=True), '\n'.join(text)


def report_html(r, preview=False):
    return email_digest(r, preview)[0]


def report_pdf(r, path, preview=False, *, separate_market=False):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable
    class PDFBar(Flowable):
        def __init__(self,value,width,compact=False):
            super().__init__(); self.value=value; self.width=width; self.height=17 if compact else 20
        def draw(self):
            c=self.canv; v=self.value
            c.setFont('Helvetica-Bold',9)
            c.setFillColor(colors.HexColor(INK if v.kind=='component' else v.colour))
            c.drawString(0,self.height-10,v.text)
            if v.value is None: return
            c.setFillColor(colors.HexColor(TRACK)); c.rect(0,1,self.width,3,stroke=0,fill=1)
            c.setFillColor(colors.HexColor(CYAN if v.kind=='component' else v.colour)); c.rect(0,1,self.width*v.fraction,3,stroke=0,fill=1)
    class PDFRiskMove(Flowable):
        def __init__(self,value,width):
            super().__init__();self.value=value;self.width=width;self.height=43
        def draw(self):
            c=self.canv;v=self.value.value
            c.setFont('Helvetica-Bold',8.5);c.setFillColor(colors.HexColor(INK));c.drawString(0,31,self.value.text)
            if v is None:return
            for lo,hi,bg in [(-LIMIT,LIMIT,'#f5f5f0'),(-2,2,'#edf2f7'),(-1,1,'#dce8f4')]:
                c.setFillColor(colors.HexColor(bg));c.rect((lo+LIMIT)/(2*LIMIT)*self.width,16,(hi-lo)/(2*LIMIT)*self.width,8,stroke=0,fill=1)
            clipped=max(-LIMIT,min(LIMIT,v));a,b=sorted((0,clipped))
            c.setFillColor(colors.HexColor(GREEN if v>=0 else RED));c.rect((a+LIMIT)/(2*LIMIT)*self.width,16,(b-a)/(2*LIMIT)*self.width,8,stroke=0,fill=1)
            c.setFillColor(colors.HexColor(MUTED));c.setStrokeColor(colors.HexColor(MUTED));c.setFont('Helvetica',8.5)
            for tick in [-2,-1,0,1,2]:
                x=(tick+LIMIT)/(2*LIMIT)*self.width;c.line(x,14,x,26);c.drawCentredString(x,2,f'{tick:+d}' if tick else '0')
    class PDFETFMove(Flowable):
        def __init__(self,value,width):
            super().__init__();self.value=value;self.width=width;self.height=38
        def draw(self):
            c=self.canv;r=self.value.detail or {};v=r.get('units')
            c.setFont('Helvetica-Bold',8.5);c.setFillColor(colors.HexColor(INK))
            c.drawString(0,29,bp(self.value.contribution)+' impact')
            ret='-' if r.get('return') is None else f'{r["return"]:+.2%}'
            sd='-' if r.get('one_sd') is None else f'{r["one_sd"]:.2%}'
            c.setFont('Helvetica',8.5);c.drawString(0,19,f'ETF {ret} / SD {sd}')
            if v is None:
                c.drawString(0,6,'Risk units unavailable');return
            c.setFont('Helvetica-Bold',8.5);c.drawRightString(self.width,29,RiskMove(v).text)
            for lo,hi,bg in [(-LIMIT,LIMIT,'#f5f5f0'),(-2,2,'#edf2f7'),(-1,1,'#dce8f4')]:
                c.setFillColor(colors.HexColor(bg));c.rect((lo+LIMIT)/(2*LIMIT)*self.width,6,(hi-lo)/(2*LIMIT)*self.width,5,stroke=0,fill=1)
            a,b=sorted((0,max(-LIMIT,min(LIMIT,v))))
            c.setFillColor(colors.HexColor(GREEN if v>=0 else RED));c.rect((a+LIMIT)/(2*LIMIT)*self.width,6,(b-a)/(2*LIMIT)*self.width,5,stroke=0,fill=1)
            c.setFillColor(colors.HexColor(MUTED));c.setStrokeColor(colors.HexColor(MUTED));c.setFont('Helvetica',8.5)
            for tick in [-2,-1,0,1,2]:
                x=(tick+LIMIT)/(2*LIMIT)*self.width;c.line(x,4,x,13)
    styles={
        'title':ParagraphStyle('title',fontName='Times-Roman',fontSize=27,leading=30,textColor=colors.HexColor(INK),spaceAfter=12),
        'h':ParagraphStyle('h',fontName='Helvetica-Bold',fontSize=12,leading=16,spaceBefore=14,spaceAfter=7),
        'p':ParagraphStyle('p',fontName='Helvetica',fontSize=10,leading=14,spaceAfter=7),
        'small':ParagraphStyle('small',fontName='Helvetica',fontSize=8.5,leading=11,textColor=colors.HexColor(MUTED),spaceAfter=6),
        'cell':ParagraphStyle('cell',fontName='Helvetica',fontSize=9,leading=12),
    }
    flow=[]
    def p(text,style='p'):
        flow.append(Paragraph(text,styles[style]))
    def t(headers,rows,widths,padding=5,compact=False,tight=False):
        style = ParagraphStyle('tight',parent=styles['cell'],fontSize=8.5,leading=11) if tight else styles['cell']
        # Equal pixel lengths per unit within a table, even if text-column widths differ.
        bar_width=min([widths[i]-12 for row in rows for i,x in enumerate(row) if isinstance(x,BarValue)]+[width])
        data=[[PDFETFMove(x,widths[i]-12) if isinstance(x,ETFMove) else PDFRiskMove(x,widths[i]-12) if isinstance(x,RiskMove) else PDFBar(x,bar_width,compact) if isinstance(x,BarValue) else Paragraph(f'<font color="{x.colour}"><b>{x.text}</b></font>' if isinstance(x,ExcessValue) else escape(str(x)).replace('\n','<br/>'),style) for i,x in enumerate(row)] for row in [headers]+rows]
        tb=Table(data,colWidths=widths,repeatRows=1,hAlign='LEFT')
        tb.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#f5f5f0')),('LINEBELOW',(0,0),(-1,-1),.4,colors.HexColor(BORDER)),('VALIGN',(0,0),(-1,-1),'TOP'),('TOPPADDING',(0,0),(-1,-1),padding),('BOTTOMPADDING',(0,0),(-1,-1),padding)]))
        if tight:
            tb.setStyle(TableStyle([('LEFTPADDING',(0,0),(-1,-1),2),('RIGHTPADDING',(0,0),(-1,-1),2),
                                    ('BACKGROUND',(3,0),(3,-1),colors.HexColor('#eaf5f2')),
                                    ('BACKGROUND',(8,0),(8,-1),colors.HexColor('#eaf5f2'))]))
        if headers[0]=='Strategy' and 'Beta contribution' in headers:
            tb.setStyle(TableStyle([('BACKGROUND',(0,2),(-1,2),colors.HexColor('#eaf5f2')),
                                    ('LINEABOVE',(0,-1),(-1,-1),.7,colors.HexColor(MUTED))]))
        flow.append(tb)
    width=A4[0]-36*mm
    p('MULTI-STRATEGY PORTFOLIO / PAPER MODEL','small')
    if preview: p('DESIGN PREVIEW - sample only; not a scheduled delivery.','h')
    label, daily = daily_result(r)
    p(f'{label} {pct(daily["model"])} for the session','title')
    p(f'USD | Close of {close_label(r["nav_date"])} | Paper portfolio','small')
    p(f'Core drawdown: <b>{pct(r["current_dd"])}</b>. Time below the high-water mark: <b>{r["underwater_days"]} calendar days</b>.')
    flow.append(PDFBar(drawdown_bar(r),width))
    p(f'Drawdown track: zero to historical maximum {pct(r["risk_rows"][0]["max_dd"])} through {r["nav_date"]}; not a loss limit.','small')
    p('Performance on matched valuation dates','h')
    section = r.get('combined_performance', {})
    combined_rows = {(x['period'], x['start']):x for x in section.get('rows', []) + section.get('pdf_rows', [])}
    core_rows = {(x['period'], x['start']):x for x in r['performance']}
    scale = max([return_scale(r)] + [abs(x[k]) for x in combined_rows.values()
                                     for k in ('model','SPY') if x.get(k) is not None])
    table_rows = []
    detailed = bool(section.get("opening"))
    if r.get("inception_core"):
        item = r["inception_core"]
        core_rows[item["period"],item["start"]] = item
        scale = max(scale,abs(item["model"]),abs(item.get("AOR",0)))
    for key in sorted(core_rows.keys() | combined_rows.keys(), key=lambda k:(PERIODS.index(k[0]), k[1])):
        core, combined = core_rows.get(key), combined_rows.get(key)
        benchmark = (combined or core).get('SPY')
        row = [period_label(combined or core),close_label(key[1]),
               BarValue(core['model'],scale) if core else '-',
               BarValue(combined['model'],scale) if combined else '-',
               BarValue(benchmark,scale),excess(core or {}),excess(combined or {}),
               BarValue(core.get('AOR'),scale) if core else '-']
        if detailed:
            row[4:4]=[impact(combined[k]) for k in ("sentiment","thrust")]
        table_rows.append(row)
    headers=['Period','Start','Core','Combined','S&P 500\nTR proxy','Core\nexcess','Combined\nexcess','Global\n60/40']
    if detailed:
        headers[4:4]=['Sentiment\n(pp)','Breadth\n(pp)']
        t(headers,table_rows,[44,85,44,50,47,41,46,45,49,42],padding=1.5,compact=True,tight=True)
        p(f'USD through {close_label(r["nav_date"])}. Excess is return minus SPY in percentage points. Bars share a 0–{scale:.1%} scale. Global 60/40 uses AOR.','small')
        p(escape(basis_note(section))+' Sentiment and US breadth show contributions within Combined. The standalone core can differ from its contribution.'+
          ' '+escape(section.get('note') or inception_note(section) or ''),'small')
    else:
        t(headers,table_rows,[width*x for x in (.11,.205,.09,.12,.115,.115,.135,.11)],padding=1.5,compact=True)
        p(f'All periods end {close_label(r["nav_date"])}. USD returns. Excess is each model minus SPY in percentage points. Bars share a 0–{scale:.1%} scale. Global 60/40 uses AOR.','small')
        source = 'Published core NAV, combined forward NAV after costs and adjusted ETF closes.'
        if section.get('history'):
            source += ' Combined starts '+close_label(section['history']['inception'])+'. Earlier windows show a dash.'
        p(source+' '+escape(section.get('note') or inception_note(section) or ''),'small')
    if any(row.get('SPY') is None for row in combined_rows.values()):
        p('SPY unavailable on matched closes.','small')
    history = section.get('history')
    def historical_table(rows):
        p('Combined backtest · annualised USD returns after costs', 'h')
        cap = max(abs(row[k]) for row in rows for k in ('core','model','SPY'))
        t(['Period','Start','Core','Combined','S&P 500 TR proxy','Excess (pp)'],
          [[row['period'],close_label(row['start']),BarValue(row['core'],cap),
            BarValue(row['model'],cap),BarValue(row['SPY'],cap),excess(row)] for row in rows],
          [width*x for x in (.09,.215,.145,.17,.205,.175)],padding=2)
        p(f"Simulation through {close_label(rows[-1]['end'])}. Forward record starts {close_label(history['inception'])}. "
          f"Source: combined study with {history['carried']} carried core marks. Excess is combined CAGR minus SPY adjusted CAGR.",'small')

    market_appendix = None
    appendix = history and not r.get('portfolio_only') and r.get('market_context')
    if appendix:
        p(escape(historical_line(history)), 'small')
    elif history:
        historical_table(history['rows'])
    if not r.get('portfolio_only'):
        commentary=build_commentary(r)
        box_rows=[[Paragraph('Portfolio manager commentary',ParagraphStyle('commentary-h',parent=styles['h'],spaceBefore=0,spaceAfter=3))]]
        for label,text in commentary['paragraphs']:
            box_rows.append([Paragraph('<b>'+escape(label)+'.</b> '+escape(text),styles['cell'])])
        provenance=escape(commentary['provenance'])
        if commentary['sources']:
            # Compact citations keep all three developments and sources on page 1.
            provenance='US session '+r['nav_date']+'; cutoff '+r['market_context']['cutoff_utc']+'. X briefing claims; interpretation is not causal attribution.'
            provenance+=' Sources: '+' '.join('<link href="'+escape(s['url'],quote=True)+'" color="#1d4ed8">['+s['citation']+']</link>' for s in commentary['sources'])+'.'
        box_rows.append([Paragraph(provenance,styles['small'])])
        box=Table(box_rows,colWidths=[width],hAlign='LEFT')
        box.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,-1),colors.HexColor('#f0f5fa')),('BOX',(0,0),(-1,-1),.5,colors.HexColor('#d6e2ed')),('LINEBEFORE',(0,0),(0,-1),3,colors.HexColor(BLUE)),('LEFTPADDING',(0,0),(-1,-1),10),('RIGHTPADDING',(0,0),(-1,-1),10),('TOPPADDING',(0,0),(-1,-1),3),('BOTTOMPADDING',(0,0),(-1,-1),3)]))
        if separate_market:
            market_appendix = box
            label, _ = commentary['paragraphs'][0]
            p('<b>Portfolio manager commentary</b> | '+escape(label)+'. See the final page for all developments and sources.', 'small')
        else:
            flow.append(box)
    p(f'<link href="{PAGE}" color="#1d4ed8">Open dashboard</link> | <link href="{URL}" color="#1d4ed8">Open source dataset</link>','p')
    if r.get('dashboard_note'):
        p(escape(r['dashboard_note']), 'small')
    flow.append(PageBreak())
    p('What drove the return?','title')
    w,g=r['weights'],r['regime']
    p(f'Model holdings anchor: {r["meta"].get("portfolio_anchor",r["meta"]["asOf"])}. Gate: {escape(g["state"])}. Breadth {g["breadth"]:.1%} at {g["panel_end_date"]}. Defensive allocation {w["cash_pct"]:.1%}; top-five weight {w["concentration"]["top5"]:.1%}.','p')
    attr=r['attribution']
    p('Largest ETF contributors and detractors','h')
    p('Up to five gains and five drags per period in portfolio bp, including exits. Full holdings follow in the appendix.','small')
    p(' | '.join(h+': '+(attr['periods'][h]['start'] or 'Unavailable')+' to '+attr['periods'][h]['end'] for h in ('1D','1M')),'small')
    selected={}
    for hz in ('1D','1M'):
        ranked=leaders(attr,hz)
        selected[hz]=ranked['positive'][:5]+ranked['negative'][:5]
    leader_scale=max([abs(x['contrib']) for rows in selected.values() for x in rows]+[.000001])
    leader_rows=[]
    for i in range(max(len(rows) for rows in selected.values())):
        cells=[]
        for hz in ('1D','1M'):
            x=selected[hz][i] if i<len(selected[hz]) else None
            cells.extend([etf_label(x['ticker'], x['name']) if x else '-',BarValue(x['contrib'],leader_scale,label=bp(x['contrib'])) if x else '-'])
        leader_rows.append(cells)
    t(['1D ETF','Impact','1M ETF','Impact'],leader_rows,[width*.36,width*.14,width*.36,width*.14],padding=2)
    p(f'Common magnitude scale: 0-{leader_scale*10000:.1f} bp. Green adds to return; red detracts. Selection is independent for each horizon.','small')
    p('Historical strategy contribution','h')
    attr=r['attribution']; strategy_rows=comparison_rows(attr,'strategy')
    strategy_scale=max([abs(x[h]) for x in strategy_rows for h in ('1D','1M') if x[h] is not None]+[.000001])
    t(['Strategy','1D','1M'],[[x['name']]+[BarValue(x[h],strategy_scale,label=bp(x[h])+(' *' if x[h+'_coverage']<.999999 else '')) for h in ('1D','1M')] for x in strategy_rows],[width*.6,width*.2,width*.2],padding=3)
    partial = any(x[h+'_coverage']<.999999 for x in strategy_rows for h in ('1D','1M'))
    note = ' *Underlying ETF prices are incomplete for this strategy.' if partial else ''
    p(f'Common scale 0-{strategy_scale*10000:.1f} bp.'+note,'small')
    for hz in ('1D','1M'):
        ap=attr['periods'][hz]
        flag=' <b>Residual requires review.</b>' if ap['status'] != 'unavailable' and ap['etf_residual'] is not None and abs(ap['etf_residual'])>=.0005 else ''
        status = 'Attribution unavailable. ' if ap['status'] == 'unavailable' else ''
        p('<b>Reconciliation '+hz+':</b> '+status+escape(bridge_text(ap))+flag,'small')
    for interval in attr['periods']['1M'].get('joint_intervals', []):
        p(f"Xetra holiday, {', '.join(interval['xetra_closed'])}. Unchanged holdings measured from {interval['start']} to {interval['end']} as one interval.",'small')
    p('Historical model holdings and USD marks. ETF figures are gross. Strategy returns include source costs. All holdings enter the totals. The live book carries the last USD close on local holidays.','small')
    flow.append(PageBreak())
    if r.get('return_context'):
        p('Return context and risk','title')
        p('How large was the move relative to prior risk?','h')
        context=r['return_context']
        t(['Window / measure','Actual','1 s.d.','Move / risk'],[[x['horizon']+' / '+x['label'],
          '-' if x['return'] is None else f'{x["return"]*100:+.2f}'+(' pp' if x['kind']=='active' else '%'),
          '-' if x['one_sd'] is None else f'{x["one_sd"]*100:.2f}'+(' pp' if x['kind']=='active' else '%'),RiskMove(x['units'])] for x in context_rows(context)],
          [width*.31,width*.14,width*.14,width*.41])
        p('Shading marks +/-1 and +/-2; all tracks end at +/-2.5. Full numeric values remain visible beyond the scale. Green/red shows return direction. Active risk is tracking error against the S&P 500 TR proxy.','small')
        for hz,cp in context['periods'].items():
            p(f'{hz}: {cp["start"]} to {cp["end"]}. '+(f'{cp["sessions"]} sessions; {cp["observations"]} prior matched daily returns, {cp["training_start"]} to {cp["training_end"]}; {cp["excluded_gaps"]} gap observations excluded.' if cp['status']=='ok' else cp['reason']),'small')
        p('252 prior matched returns; sample standard deviation scaled by sqrt(actual sessions). Model return uses model volatility; excess uses active-return volatility. No expected return is subtracted: these are not z-scores, probabilities or risk limits. Monthly scaling assumes stable variance and no serial correlation. Source: published model NAV and SPY adjusted-close proxy.','small')
    p('Long-term risk scorecard','h')
    t(['Window','CAGR','Vol.','Sharpe','Sortino','Calmar','Max DD'],[[{'Full published history (includes backtest)':'Full history','Trailing 3 years':'3 years','Trailing 1 year':'1 year'}[x['period']],pct(x['cagr']),pct(x['vol']),number(x['sharpe']),number(x['sortino']),number(x['calmar']),pct(x['max_dd'])] for x in r['risk_rows']],[width*.19]+[width*.135]*6)
    for x in r['risk_rows']: p(f'{escape(x["period"])}: {x["start"]} to {x["end"]}; {x["observations"]} return observations.','small')
    p('Hypothetical model performance. Full history includes backtest; the live extension, where present, is marked to market. Historical statistics are descriptive, not a forecast.','small')
    p('Risk relative to benchmarks - trailing one year','h')
    t(['Benchmark','Beta','Tracking error','Information ratio'],[[SPY_LABEL if x['benchmark']=='S&P 500' else x['benchmark'],number(x['beta']),pct(x['tracking_error']),number(x['information_ratio'])] for x in r['relative_rows']],[width*.40,width*.15,width*.23,width*.22])
    flow.append(PageBreak())
    p('ETF contribution: historical holdings','title')
    p('USD; 1D and trailing 1M. Names include the model label and pricing proxy where different. Avg. wt averages opening NAV weights across matched monthly valuation intervals, including exited positions.','small')
    etfs=sorted(comparison_rows(attr,'etf'),key=lambda x:-abs(x['1M'] if x['1M'] is not None else x['1D'] or 0))
    scale=max([abs(x[h]) for x in etfs for h in ('1D','1M') if x[h] is not None]+[.000001])
    strategy_names={x['code']:x['name'] for ap in attr['periods'].values() for x in ap['strategy']}
    etf_context=r.get('etf_return_context')
    risk_by={h:{x['ticker']:x for x in cp['rows']} for h,cp in etf_context['periods'].items()} if etf_context else {}
    if etf_context:
        # Include a new end-close position even if it earned no historical contribution.
        existing={x['ticker'] for x in etfs}
        for x in etf_context['periods']['1M']['rows']:
            if x['ticker'] not in existing:
                etfs.append({**x,'strategies':[],'avg_weight_1M':0 if attr['periods']['1M']['status']!='unavailable' else None,
                             **{h:risk_by[h][x['ticker']]['contribution'] for h in ('1D','1M')}})
    if etf_context:
        p('Impact is contribution in portfolio bp. ETF is full-window USD price return; SD is its own estimated horizon volatility. Risk tracks end at +/-2.5 with +/-1 and +/-2 ticks. Returns include days not held; income and carry remain in the ratio.','small')
        for h,cp in etf_context['periods'].items():
            p(f'{h}: {cp["start"]} to {cp["end"]}; 252 prior valid USD valuation returns per estimate. Per-ETF estimation dates are available in the dashboard. Missing price/history estimates are unavailable.','small')
    t(['ETF / owning strategy','Avg. wt 1M','1D','1M'],
      [[etf_label(x['ticker'], x['name'])+(' / priced as '+x['price_symbol'] if x['price_symbol']!=x['ticker'] else '')+'\n'+', '.join(strategy_names.get(c,c) for c in x['strategies']),
        '-' if x['avg_weight_1M'] is None else f'{x["avg_weight_1M"]:.1%}']+[ETFMove(x[h],risk_by[h].get(x['ticker'])) if etf_context else BarValue(x[h],scale,label=bp(x[h])) for h in ('1D','1M')] for x in etfs],
      [width*.40,width*.10,width*.25,width*.25] if etf_context else [width*.49,width*.15,width*.18,width*.18],padding=3)
    p(('ETF tracks show own-volatility units; contribution figures remain in bp. ' if etf_context else f'All ETF bars share a 0-{scale*10000:.1f} bp magnitude scale. ')+'A dash means the complete period cannot be verified; known partial marks remain in the reconciliation bridge. Zero means no contribution or no position in that period.','small')
    if etf_context:p('ETF risk: 252 prior valid USD valuation returns, sample SD scaled by sqrt(actual sessions); no reported-window observations. FX uses same-date rates; local closes are asynchronous and carry only over verified exchange holidays. Missing open-session marks are not filled. Income and carry remain; not a z-score. Monthly scaling assumes stable variance and no serial correlation.','small')
    for hz in ('1D','1M'):
        ap=attr['periods'][hz]
        p(f'{hz}: {ap["start"]} to {ap["end"]}. '+bridge_text(ap),'small')

    p('Historical holdings are effective after fill-date close. Contributions link using prior official NAV / period-start NAV. ETF marks are gross; strategy returns include source costs. Residuals remain unexplained.','small')
    p('Price acquisition: '+escape(str(attr.get('prices_acquired_at_utc','unavailable')))+'. Absolute contribution, not attribution of benchmark excess. Model history is hypothetical; actual-account fills are not used.','small')
    p('CAGR uses actual calendar days. Volatility, Sharpe and tracking error use 252 observations per year. The common-date panel can contain multi-session gaps, so annualised risk measures are approximations. Sharpe subtracts the published Treasury-bill proxy. Sortino uses the root mean square of negative excess returns over all observations. Calmar is CAGR divided by absolute maximum drawdown. Information ratio is mean active daily return divided by its standard deviation, annualised.','small')
    p(f'No missing benchmark observations are forward-filled. Fund proxies include their own expenses. Source cost assumption: {r["meta"].get("cost_assumption_bps","unavailable")}bp; actual fills, account costs and capacity are not verified. Engine-labelled out-of-sample start: {r["meta"].get("oos_start","unavailable")}; not independent proof of an untouched holdout.','small')
    if r.get('combined_signals'):
        p('Combined model signals','h')
        for line in r['combined_signals']:
            p(escape(line),'small')
    if appendix:
        historical_table(history['rows'])
    if r.get("backtest_attribution"):
        study=r["backtest_attribution"]
        stats=study["cagr"]
        p("What did the overlays add in the full backtest?", "h")
        p(f"After costs   /   {close_label(study['start'])} to {close_label(study['end'])}   /   {study['count']:,} daily returns in USD", "small")
        p(f"Adding <b>Crowd Sentiment</b> raised CAGR from <b>{stats['core']:.2%}</b> to <b>{stats['sentiment']:.2%}</b> "
          f"({100*(stats['sentiment']-stats['core']):+.2f} pp). Adding US breadth brought CAGR to <b>{stats['combined']:.2%}</b>.")
        labels = [('core','ETF core'),('sentiment','Crowd Sentiment'),('thrust','Mid-term US breadth'),('combined','Combined')]
        breakdown=[]
        for k,name in labels:
            item=study['rows'][k]
            bars=[BarValue(item[key],study['rows']['combined'][key],kind='component',label=format(value,fmt))
                  for key,value,fmt in (('contribution',item['contribution']*100,'+.2f'),
                                        ('beta',item['beta'],'.3f'),('share',item['share'],'.1%'))]
            breakdown.append([name,*bars])
        t(['Strategy','Cumulative return (pp)','Beta contribution','Share of variance'],breakdown,
          [width*x for x in (.30,.27,.21,.22)],padding=3)
        flow.append(Spacer(1,6))
        p(f"Sentiment was active for {study['active']:,} sessions. It contributed "
          f"<b>{study['rows']['sentiment']['contribution']/study['rows']['combined']['contribution']:.1%} of the cumulative gain</b> "
          f"and accounted for <b>{study['rows']['sentiment']['share']:.1%} of variance</b>.")
        p(f"At matched average equity exposure of {study['mean_equity']:.2%}, "
          f"the sentiment strategy with a constant top-up earned {stats['sentiment_matched']:.2%} annualised versus "
          f"{stats['matched']:.2%} with a constant overlay ({100*(stats['sentiment_matched']-stats['matched']):+.2f} pp). "
          "Both controls use the full sample to match exposure.",'small')
        p(f"Source   /   Frozen combined simulation with {study['carried']} carried core marks. Each row measures its contribution within the combined book. "
          "Return contributions use opening NAV. Bars show the fraction of each combined total. Beta uses daily covariance with adjusted SPY divided by SPY variance. "
          "Risk shares use covariance with the combined return divided by combined variance. CAGR differences compare separate model runs.",'small')
    if market_appendix is not None:
        flow.append(PageBreak())
        p('Market developments','title')
        p('US close of '+close_label(r["nav_date"])+' | Private briefing','small')
        flow.append(market_appendix)
    def footer(canvas,doc):
        canvas.setFont('Helvetica',8.5)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(18*mm,17*mm,f'Model source {r["meta"]["source_commit"][:12]} | Built {r["meta"]["built_at_utc"]}')
        canvas.drawString(18*mm,12*mm,f'Personal paper portfolio | USD | NAV {r["nav_date"]}')
        canvas.drawRightString(A4[0]-18*mm,12*mm,str(doc.page + (2 if r.get('risk_update') and doc.page > 2 else 0)))
    SimpleDocTemplate(str(path),pagesize=A4,rightMargin=18*mm,leftMargin=18*mm,topMargin=16*mm,bottomMargin=20*mm).build(flow,onFirstPage=footer,onLaterPages=footer)


def write_bundle(r, directory, preview=False):
    out=Path(directory); out.mkdir(parents=True,exist_ok=True)
    html, text = email_digest(r, preview)
    (out/'report.html').write_text(html,encoding='utf-8')
    (out/'report.txt').write_text(text,encoding='utf-8')
    report_pdf(r,out/'portfolio-review.pdf',preview)
    import fitz
    target=out/'portfolio-review.pdf'
    separate = False
    if r.get('market_context') and not r.get('portfolio_only'):
        # Use the actual page break. Preserve all developments if they displace attribution.
        with fitz.open(target) as pdf:
            separate = 'What drove the return?' not in pdf[1].get_text()
        if separate:
            report_pdf(r,target,preview,separate_market=True)
    if r.get('risk_update'):
        with fitz.open(target) as pdf, fitz.open(out/'combined-risk.pdf') as extra:
            if len(extra)!=2 or not 3 <= len(pdf) <= 6 + int(separate):
                raise ValueError('Unexpected risk insert or base report length')
            pdf.insert_pdf(extra,start_at=2)
            merged=pdf.tobytes(garbage=3,deflate=True)
        target.write_bytes(merged)
    return out
