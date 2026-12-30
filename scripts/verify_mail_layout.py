"""Real browser viewport and PDF bounds guards before any email is sent."""
from __future__ import annotations
import functools
import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import threading


def verify_html(path):
    from playwright.sync_api import sync_playwright
    path=Path(path).resolve()
    subprocess.run([sys.executable,str(Path(__file__).with_name('check_mail_page.py')),str(path)],check=True)
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self,*args): pass
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Quiet,directory=str(path.parent)))
    thread=threading.Thread(target=server.serve_forever,daemon=True); thread.start()
    measurements=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('MORNING_CHROME_PATH') or None)
            for width,height in [(390,844),(844,390),(768,1024),(1280,900)]:
                context=browser.new_context(viewport={'width':width,'height':height},is_mobile=True,device_scale_factor=1)
                page=context.new_page()
                page.goto(f'http://127.0.0.1:{server.server_port}/{path.name}',wait_until='networkidle')
                returns=page.locator('.perf tbody tr')
                if returns.count():
                    heights=returns.evaluate_all('rows=>rows.map(r=>r.getBoundingClientRect().height)')
                    assert max(heights)<=32, 'Performance rows must stay on one line'
                    assert page.locator('.perf .start').first.is_visible()==(width>620)
                    if page.locator('#combined-risk').count():
                        assert page.locator('#combined-risk').bounding_box()['y'] < 600, 'Risk panel pushed down'
                charts=page.locator('.risk-plot')
                if charts.count():
                    assert charts.count()==2
                    a,b=[chart.bounding_box() for chart in charts.all()]
                    if width<=740:
                        assert b['y']>=a['y']+a['height'], 'Phone charts must stack'
                    else:
                        assert a['y']==b['y'] and b['x']>=a['x']+a['width'], 'Charts overlap or wrap'
                    assert page.locator('.risk-grid tr').count()==5
                for image in page.locator('img').all():
                    assert image.evaluate("""el => el.complete && el.naturalWidth >= 1000 &&
                        el.getBoundingClientRect().width >= 340 &&
                        Math.abs(el.clientHeight/el.clientWidth-el.naturalHeight/el.naturalWidth)<0.01"""), 'Inline chart missing or distorted'
                gauges=page.evaluate('''()=>[...document.querySelectorAll('[data-risk-gauge]')].map(e=>({units:Number(e.dataset.units),width:e.getBoundingClientRect().width,fill:[...e.querySelectorAll('[data-risk-segment]')].reduce((a,b)=>a+b.getBoundingClientRect().width,0)}))''')
                for gauge in gauges:
                    assert abs(gauge['fill']/gauge['width']-min(2.5,abs(gauge['units']))/5)<.015,gauge
                m=page.evaluate('''() => {
                    const width=document.documentElement.clientWidth;
                    const visible=[...document.querySelectorAll('body *')].filter(e=>e.checkVisibility());
                    const text=visible.filter(e=>[...e.childNodes].some(n=>n.nodeType===3&&n.textContent.trim()));
                    const smallest=Math.min(...text.map(e=>parseFloat(getComputedStyle(e).fontSize)));
                    const overflow=visible.filter(e=>e.getBoundingClientRect().right>width+1 || e.getBoundingClientRect().left < -1).length;
                    const prose=[...document.querySelectorAll('p')].filter(e=>e.textContent.length>100);
                    const chars=prose.map(e=>{const c=document.createElement('canvas').getContext('2d');c.font=getComputedStyle(e).font;return e.clientWidth/(c.measureText('abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789').width/62)});
                    return {width,scrollWidth:document.documentElement.scrollWidth,smallestFont:smallest,overflowCount:overflow,charsPerLine:chars.length?Math.max(...chars):null};
                }''')
                assert m['width']==width,m
                assert m['scrollWidth'] <= width+1 and m['overflowCount']==0,m
                assert m['smallestFont'] >= 11,m
                # Line measure is checked on body prose; tables have their own cell widths.
                if m['charsPerLine'] is not None:
                    assert m['charsPerLine'] <= (55 if width==390 else 80),m
                page.screenshot(path=str(path.with_name(f'{path.stem}-{width}.png')),full_page=True)
                measurements.append(m)
                context.close()
            browser.close()
    finally:
        server.shutdown(); server.server_close()
    path.with_suffix('.layout.json').write_text(json.dumps(measurements,indent=2),encoding='utf-8')
    return measurements


def verify_pdf(path):
    import fitz
    doc=fitz.open(path)
    extra = int("Market developments" in doc[-1].get_text() and "Portfolio manager commentary" in doc[-1].get_text())
    assert 3 <= len(doc) <= 8 + extra, f'Unexpected dossier length of {len(doc)} pages'
    for page in doc:
        assert abs(page.rect.width-595.276)<1 and abs(page.rect.height-841.89)<1,'PDF is not A4'
        assert page.get_text().strip(),'Empty PDF page'
        for block in page.get_text('dict')['blocks']:
            for line in block.get('lines',[]):
                for span in line['spans']:
                    x0,y0,x1,y1=span['bbox']
                    assert x0>=20 and x1<=page.rect.width-20 and y0>=20 and y1<=page.rect.height-15,span
                    assert span['size']>=8.25,span
        page.get_pixmap(matrix=fitz.Matrix(1.3,1.3)).save(str(Path(path).with_name(f'pdf-page-{page.number+1}.png')))
    assert sum(len(list(p.links())) for p in doc)>=2,'PDF source links missing'
    return {'pages':len(doc),'format':'A4','bounds':'pass','links':'pass'}


def verify_attribution_content(report, pdf_path, html_path):
    """Check the rendered PDF contains every historical holding and both horizons."""
    import fitz
    import re
    from attribution_presentation import comparison_rows, bp, leaders
    with fitz.open(pdf_path) as doc:
        text=' '.join(' '.join(p.get_text() for p in doc).split())
        page_one=' '.join(doc[0].get_text().split())
        page_two=' '.join(doc[1].get_text().split())
        last_page=' '.join(doc[-1].get_text().split())
        separate = 'See the final page for all developments and sources.' in page_one
        if separate:
            assert report.get('market_context') and 'Market developments' in last_page
            assert 'Portfolio manager commentary' in last_page
        links=[link.get('uri') for page in doc for link in page.get_links()]
    assert 'What drove the return?' in page_two and 'Reconciliation 1D:' in page_two and 'Reconciliation 1M:' in page_two,'Attribution summary must fit page 2'
    for horizon in ('1D','1M'):
        for side in ('positive','negative'):
            for row in leaders(report['attribution'],horizon)[side][:5]:
                assert '('+row['ticker']+')' in page_two and bp(row['contrib']) in page_two,'Page 2 ETF leader missing'
    for interval in report['attribution']['periods']['1M'].get('joint_intervals', []):
        assert interval['start']+' to '+interval['end'] in page_two, 'Missing holiday valuation interval'
    for row in comparison_rows(report['attribution'],'strategy'):
        assert row['name'] in page_two,'Page 2 strategy missing'
    html=Path(html_path).read_text(encoding='utf-8')
    from html import unescape, escape
    email=' '.join(unescape(re.sub('<[^>]+>', ' ', html.split('</head>',1)[1])).split())
    plain=Path(html_path).with_suffix('.txt').read_text(encoding='utf-8')
    for line in report.get('combined_signals', []):
        assert line in email and line in plain and line in text, 'Combined signal line missing in rendered report'
    from morning_mime import inline_parts, verify_message
    wire,image = inline_parts(html,'check@portfolio.invalid')
    if report.get('risk_update'):
        panel=report['risk_panel']
        verify_message(plain,html,Path(pdf_path).read_bytes())
        assert len(image)==len(panel['charts'])==2
        for chart in panel['charts']:
            assert chart['src'] in html and chart['alt'] in plain and escape(chart['alt'],quote=True) in html
        for key in ('window','caption'):
            assert panel[key] in email and panel[key] in plain
        assert len(panel['metrics'])==len(panel['rows'])==4
        for row in panel['metrics']+panel['rows']:
            assert ' '.join(row) in email and ' '.join(row) in ' '.join(plain.replace('|',' ').split()), 'Incomplete combined risk panel'
        estimate=panel['metrics'][0][1]
        print('Verified inline beta and exposure charts and single PDF attachment')
        with fitz.open(pdf_path) as pdf:
            assert 5 <= len(pdf) <= 8 + int(separate)
            assert 'Combined portfolio risk' in pdf[2].get_text()
            assert 'Ex-ante beta at close' in pdf[2].get_text()
            assert 'Estimated beta '+estimate in pdf[2].get_text()
            risk_page=' '.join(pdf[2].get_text().split())
            for row in panel['rows']:
                assert ' '.join(row) in risk_page, 'Strategy figures differ between email and PDF'
            for _,value,comparison in panel['metrics']:
                assert value in risk_page and comparison.split()[-1] in risk_page, 'Risk figure missing in PDF'
            assert 'How sentiment changed portfolio risk' in pdf[3].get_text()
            assert 'Ex-ante vs realised beta' in pdf[2].get_text() and 'Closing equity exposure' in pdf[2].get_text()
            assert f"{panel['count']} returns" in pdf[2].get_text()
            from risk_page import verify_beta_paths
            verify_beta_paths(pdf[2],panel['count'],with_equity=True)
            assert 'Ex-ante '+estimate in pdf[2].get_text(), 'Ex-ante series endpoint mismatch'
            for page in (pdf[2],pdf[3]):
                from morning_signals import close_label
                assert close_label(report['nav_date']) in page.get_text()
            assert len([p for p in pdf[3].get_drawings() if len(p['items'])>=700]) == 5
            for line in report['risk_update']:
                assert line in email and line in plain, 'Missing combined risk summary'
    trial = report.get('risk_trial')
    if trial:
        for line in (trial['heading'], *trial['lines']):
            assert ' '.join(line.split()) in email and line in plain, 'Shadow risk section incomplete'
    market_words = 0
    if report.get('portfolio_only'):
        assert not report.get('market_context'), 'Private input present in shared portfolio copy'
        for term in ('Portfolio manager commentary','X briefing','Market watch','Portfolio read-through'):
            assert all(term.lower() not in part.lower() for part in (text,email,plain)), 'Private section in portfolio-only copy'
    else:
        from portfolio_commentary import build as build_commentary, digest_view
        commentary=build_commentary(report)
        assert 'Portfolio manager commentary' in page_one
        for label,paragraph in commentary['paragraphs']:
            expected=' '.join((label+'. '+paragraph).split())
            assert expected in (last_page if separate else page_one),'Incomplete commentary on designated page'
        for source in commentary['sources']:
            assert source['url'] in links,'PDF market source link missing'
        spotlight=commentary.get('spotlight')
        if spotlight:
            block = re.search(r'<section id="market-watch">(.*?)</section>',html,re.S)
            assert block, 'Missing market watch'
            market = ' '.join(unescape(re.sub('<[^>]+>', ' ', block[1])).split())
            market_words = len(market.split())
            assert market_words <= 64, 'Market watch exceeds its digest budget'
            relevance = digest_view(spotlight)
            for value in (spotlight['title'], relevance, spotlight['confidence'], ', '.join(spotlight['held'])):
                assert value in market, 'Market watch incomplete'
                assert value in email and value in plain,'Email market insight missing'
            for source in spotlight['sources']:
                assert escape(source['url'],quote=True) in html and source['url'] in plain
    combined_words = 0
    section = report.get('combined_performance')
    if section:
        from morning_signals import close_label
        from render_morning import excess, pct, period_label
        block = re.search(r'<section id="combined-performance">(.*?)</section>',html,re.S)
        assert block, 'Missing combined performance section'
        summary = ' '.join(unescape(re.sub('<[^>]+>', ' ', block[1])).split())
        combined_words = len(summary.split())
        assert len(section['rows']) <= 7 and combined_words <= 35+12*len(section['rows']), 'Combined section exceeds its table budget'
        if section['note']:
            assert section['note'] in summary and section['note'] in plain and section['note'] in page_one
        history = section.get('history')
        if history:
            from render_morning import historical_line
            assert historical_line(history) in email and historical_line(history) in plain
            assert 'Combined backtest' in page_one
            assert 'Combined backtest · annualised USD returns after costs' in text
            for row in history['rows']:
                for value in (close_label(row['start']), pct(row['model']), pct(row['core']), pct(row['SPY']), excess(row).text):
                    assert value in text, 'Historical PDF row missing'
            full = history['rows'][-1]
            for value in (close_label(full['start']), close_label(full['end']), pct(full['model']), pct(full['SPY'])):
                assert value in page_one, 'Backtest comparison missing from PDF'
        peers={row['period']:row for row in report['performance']}
        if report.get('inception_core'):
            peers['Since inception']=report['inception_core']
        if section['rows']:
            assert 'Period Start Combined Core SPY Combined excess Core excess' in summary
            assert 'Excess in pp.' in summary and 'Excess in pp.' in plain
            assert block[1].count('<tbody>')==1 and block[1].count('scope="row"')==len(section['rows'])
        for row in section['rows']:
            start=close_label(row['start'])
            peer=peers.get(row['period'])
            if report.get('backtest_attribution'):
                assert peer and (peer['start'],peer['end'])==(row['start'],row['end'])
            proxy=pct(row['SPY']) if row['SPY'] is not None else '-'
            values=(period_label(row),start,pct(row['model']),pct(peer['model']) if peer else '-',
                    proxy,excess(row).text.removesuffix('pp'),excess(peer or {}).text.removesuffix('pp'))
            assert ' '.join(values) in summary and ' | '.join(values) in plain, 'Email matched return row mismatch'
            for value in (start,pct(row['model']),proxy,excess(row).text,values[3],excess(peer or {}).text):
                assert value in page_one, 'Combined PDF comparison missing'
    trial_words = sum(len(line.split()) for line in [trial['heading'], *trial['lines']]) if trial else 0
    assert trial_words <= 185, 'Shadow risk section exceeds its digest budget'
    risk_words=0
    if report.get('risk_update'):
        block=re.search(r'<section id="combined-risk">(.*?)</section>',html,re.S)
        assert block, 'Missing risk section'
        risk_words=len(unescape(re.sub('<[^>]+>', ' ', block[1])).split())
        assert sum(len(line.split()) for line in report['risk_update'])<=46, 'Excessive risk commentary'
        assert risk_words<=145, 'Risk panel exceeds its table and notes budget'
    assert len(email.split()) - trial_words - combined_words - risk_words - market_words <= 300 and len(wire.encode('utf-8')) < 25_000,'Morning email exceeds digest budget'
    from render_morning import excess, pct
    from morning_signals import close_label
    for value in (close_label(report['nav_date']), 'Attached PDF'):
        assert value in email and value in plain,'Email session readout missing'
    if not (section or {}).get('rows'):
        for key,label in [('1 session','1D'), ('1 week','1W'), ('YTD','YTD')]:
            row=next((row for row in report['performance'] if row['period']==key), {})
            values=(label, pct(row['model']) if 'model' in row else '–',
                    pct(row['SPY']) if row.get('SPY') is not None else '–', excess(row).text)
            assert ' '.join(values) in email and ' · '.join(values) in plain,'Email performance row mismatch'
    from render_morning import period_label
    combined_by_period={row["period"]:row for key in ("rows","pdf_rows")
                        for row in (section or {}).get(key,[])}
    if report.get("backtest_attribution"):
        from render_morning import impact, basis_note
        if section['has_simulation']:
            assert all(basis_note(section) in body for body in (email,plain,page_one)), 'Simulation label missing'
        for row in combined_by_period.values():
            start=close_label(row['start'])
            cells=(pct(row['model']), impact(row['sentiment']), impact(row['thrust']))
            assert ' '.join(cells) in page_one, 'Combined or overlay return missing'
            assert period_label(row)+' '+start in page_one, 'Missing dated performance row'
            assert excess(row).text in page_one, 'Combined excess missing'
            assert bool(row.get("linked")) == (row["start"] < section["opening"]), 'Wrong record type'
        assert 'What did the overlays add in the full backtest?' in text
        for item in report['backtest_attribution']['rows'].values():
            values=f"{item['contribution']*100:+.2f} {item['beta']:.3f} {item['share']:.1%}"
            assert values in text, 'Historical contribution or risk statistic missing'
    for row in report['performance'] + (section or {}).get('pdf_rows', []):
        if row['period'] in ('3 months', 'QTD'):
            assert period_label(combined_by_period.get(row['period'], row))+' '+close_label(row['start']) in page_one, 'Quarter date missing'
            for key in ('model', 'SPY', 'AOR'):
                if row.get(key) is not None:
                    assert pct(row[key]) in page_one, 'Quarter return missing'
            if row.get('SPY') is not None:
                assert excess(row).text in page_one, 'Quarter excess missing'
    attribution=report['attribution']
    etfs=comparison_rows(attribution,'etf')
    for row in etfs:
        assert '('+row['ticker']+')' in text, f'PDF holding missing: {row["ticker"]}'
        for horizon in ('1D','1M'):
            assert bp(row[horizon]) in text, f'PDF contribution missing: {row["ticker"]} {horizon}'
    for row in comparison_rows(attribution,'strategy'):
        assert row['name'] in text, f'Strategy missing: {row["name"]}'
    for horizon in ('1D','1M'):
        assert horizon in text
    from attribution_presentation import daily_drivers, etf_label
    one=next(row for row in report['performance'] if row['period']=='1 session')
    drivers,bridge=daily_drivers(attribution,report.get('etf_return_context'),one)
    if bridge:
        for label,key in [('Shown','shown'),('other priced','other'),('unassigned','unassigned'),('model excess','total')]:
            assert label+' '+bp(bridge[key]) in email and label+' '+bp(bridge[key]) in plain
    for row in drivers:
        values=(etf_label(row['ticker'], row['name']), pct(row['usd_return']) if row['usd_return'] is not None else '–',
                f'{row["avg_weight"]:.2%}', bp(row['contrib'])) + ((bp(row['active']),) if bridge else ())
        assert ' '.join(values) in email and ' · '.join(values) in plain, 'Email driver row mismatch'
    if report.get('return_context'):
        from return_context import rows
        from return_context_visuals import RiskMove
        assert 'Return context and risk' in text
        for row in rows(report['return_context']):
            assert RiskMove(row['units']).text in text,'Risk-unit label missing'
    if report.get('etf_return_context'):
        from return_context_visuals import RiskMove
        context=report['etf_return_context']
        for hz,p in context['periods'].items():
            for row in p['rows']:
                assert '('+row['ticker']+')' in text,'ETF risk row absent from PDF'
                label=RiskMove(row['units']).text if row['units'] is not None else 'Risk units unavailable'
                assert label in text,'ETF risk-unit label absent from PDF'
    return {'etf_rows':len(etfs),'horizons':['1D','1M'],'rendered_content':'pass'}


if __name__=='__main__':
    target=Path(sys.argv[1])
    print(json.dumps(verify_pdf(target) if target.suffix=='.pdf' else verify_html(target),indent=2))
