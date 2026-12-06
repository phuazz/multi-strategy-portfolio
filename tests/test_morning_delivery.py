"""Calendar, freshness and uncertain-delivery guards; no network or email."""
from copy import deepcopy
from datetime import datetime, timezone
import sys
from pathlib import Path
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from deliver_morning import delivery_window, choose_action, freshness, deliver_once
from render_morning import delay_html


def clock(s): return datetime.fromisoformat(s)


@pytest.mark.parametrize('observed,next_close', [('2027-01-29','2027-02-01'),('2026-12-31','2027-01-04')])
def test_signal_lag_uses_exchange_sessions_and_hides_obsolete_targets(observed,next_close):
    from morning_signals import signal_lines
    weights = dict(core=55,sentiment=30,thrust=0)
    release = dict(version=1,as_of=observed,next_close=next_close,target_pct=85,equity_pct=84.8,nav=101,
                   strategies={k:{'target_pct':v} for k,v in weights.items()},signal_dates=dict.fromkeys(weights,observed))
    assert '85.00%' in signal_lines(release,observed)[0]
    assert 'One US session behind' in signal_lines(release,next_close)[0]
    assert '85.00%' not in ' '.join(signal_lines(release,'2027-02-04'))
    with pytest.raises(ValueError,match='aggregate targets'):
        signal_lines(dict(release,target_pct=90),observed)


@pytest.mark.parametrize('time,yes',[
    ('2026-11-04T00:59:00+00:00',False),
    ('2026-11-04T01:00:00+00:00',True),
    ('2026-10-31T01:00:00+00:00',True), # month boundary
    ('2026-11-01T01:00:00+00:00',False),
    ('2026-12-31T16:30:00+00:00',False), # year boundary in Singapore
    ('2027-01-01T01:00:00+00:00',True),
])
def test_singapore_window(time,yes): assert delivery_window(clock(time)) is yes


def test_deadline_and_later_recovery():
    assert choose_action(clock('2026-11-04T01:00:00+00:00'),False,None,None)=='waiting'
    assert choose_action(clock('2026-11-04T03:00:00+00:00'),False,None,None)=='waiting'
    assert choose_action(clock('2026-11-04T05:59:59+00:00'),False,None,None)=='waiting'
    assert choose_action(clock('2026-11-04T06:00:00+00:00'),False,None,None)=='delay'
    assert choose_action(clock('2026-11-04T06:00:00+00:00'),True,None,None)=='report'
    assert choose_action(clock('2026-11-04T07:00:00+00:00'),False,None,{'status':'sent'})=='waiting'
    assert choose_action(clock('2026-11-04T07:00:00+00:00'),True,None,{'status':'sent'})=='report'
    assert choose_action(clock('2026-11-04T08:00:00+00:00'),True,{'status':'sent'},None)=='already-sent'


def test_uncertain_send_blocks_retry():
    with pytest.raises(RuntimeError,match='Uncertain'):
        choose_action(clock('2026-11-04T04:00:00+00:00'),True,{'status':'sending'},None)


def sample():
    return {'meta':{'live_asOf':'2026-11-03','portfolio_anchor':'2026-11-02','strategy_asOf':'2026-11-02'},
            'health':{'level':'ok','consistency_ok':True,'reconcile_ok':True,'benchmark_ok':True},
            'equity':{'dates':['2026-11-02','2026-11-03'],'model':[1,1.01],
                      'benchmarks':{k:{'dates':['2026-11-02','2026-11-03'],'equity':[1,1.01],'asOf':'2026-11-03'} for k in ('SPY','AOR','BIL')}}}


def test_freshness_checks_actual_tail_and_book_not_badge():
    d=sample(); now=clock('2026-11-04T01:00:00+00:00')
    assert freshness(d,now)==[]
    d['equity']['dates'][-1]='2026-11-02'
    assert any('NAV observations' in s for s in freshness(d,now))
    d=sample(); d['meta']['portfolio_anchor']='2026-10-26'
    assert any('Executed book' in s for s in freshness(d,now))
    d=sample(); d['equity']['benchmarks']['AOR']['asOf']='2026-11-02'
    assert any('global 60/40' in s for s in freshness(d,now))


def test_dashboard_exception_preserves_other_delivery_guards():
    d = sample()
    now = clock('2026-11-04T01:00:00+00:00')
    d['health'].update(level='warn', benchmark_ok=False)
    assert freshness(d, now)  # Older or unclassified warning.
    d['health']['dashboard_only_history_warnings'] = ['Benchmark STI (USD) (valuation)']
    assert freshness(d, now) == []
    for key in ('consistency_ok', 'reconcile_ok'):
        d['health'][key] = False
        assert freshness(d, now)
        d['health'][key] = True
    d['health']['level'] = 'stale'
    assert freshness(d, now)
    d['health']['level'] = 'warn'
    d['equity']['benchmarks']['SPY']['asOf'] = '2026-11-02'
    assert freshness(d, now)


class Ledger:
    def __init__(self): self.values={}
    def read(self,key): return deepcopy(self.values.get(key)),None
    def write(self,key,value,sha=None): self.values[key]=deepcopy(value); return 'sha'


def test_claim_written_before_send_and_duplicate_suppressed():
    ledger=Ledger(); calls=[]
    def send(*args):
        assert ledger.values['session-report']['status']=='sending'
        calls.append(args)
    now=clock('2026-11-04T01:00:00+00:00')
    assert deliver_once(ledger,'session-report','s','b','h',None,send,now)
    assert ledger.values['session-report']['status']=='sent'
    assert not deliver_once(ledger,'session-report','s','b','h',None,send,now)
    assert len(calls)==1


def test_smtp_uncertainty_stays_pending():
    ledger=Ledger()
    def broken(*args): raise TimeoutError('uncertain SMTP')
    with pytest.raises(TimeoutError):
        deliver_once(ledger,'s','s','b','h',None,broken,clock('2026-11-04T01:00:00+00:00'))
    assert ledger.values['s']['status']=='sending'
    with pytest.raises(RuntimeError,match='Pending'):
        deliver_once(ledger,'s','s','b','h',None,broken,clock('2026-11-04T01:15:00+00:00'))


def test_delay_notice_escapes_source_content():
    html=delay_html('2026-11-03',['<script>unsafe</script>'])
    assert '<script>' not in html and '&lt;script&gt;' in html
    assert 'viewport' in html


@pytest.mark.parametrize('start,end,caption', [
    ('2027-01-29','2027-02-01','1 Feb 2027 (Mon)'),
    ('2026-12-31','2027-01-04','4 Jan 2027 (Mon)'),
])
def test_combined_returns_match_exact_closes(start,end,caption):
    from morning_signals import combined_performance, close_label
    row = dict(period='1 session',start=start,end=end,model=.01)
    data = dict(version=1,as_of=end,inception=start,nav=101,
                performance=[row,dict(row,period='Since inception')])
    spy = dict(dates=[start,end],equity=[100,102])
    rows = combined_performance(data,end,spy)['rows']
    assert len(rows)==1 and rows[0]['since_inception']
    assert rows[0]['SPY']==pytest.approx(.02) and close_label(end)==caption
    assert combined_performance(data,end,dict(dates=[end],equity=[102]))['rows'][0]['SPY'] is None
    assert not combined_performance(data,'2027-02-02',spy)['rows']
    with pytest.raises(ValueError):
        combined_performance(data,start,spy)
    with pytest.raises(ValueError):
        combined_performance(dict(data,nav=103),end,spy)



def test_subject_identifies_combined_or_core_and_omits_missing_proxy():
    from render_morning import report_subject
    core = {'period':'1 session', 'model':.005, 'SPY':.02}
    combined = dict(core, model=.01)
    report = dict(nav_date='2027-01-04', performance=[core], combined_performance={'rows':[combined]})
    assert report_subject(report) == '[Multi-Strategy Portfolio] Combined +1.00% vs S&P 500 proxy +2.00% | 4 Jan 2027 (Mon)'
    report['combined_performance']['rows'] = []
    assert 'Core +0.50%' in report_subject(report)
    core['SPY'] = None
    assert 'vs S&P' not in report_subject(report)


@pytest.mark.parametrize('shared',[False,True])
def test_both_routes_wait_for_a_complete_combined_release(monkeypatch,tmp_path,shared):
    import json
    from unittest.mock import Mock
    import deliver_morning as delivery
    from nyse_sessions import next_session_close

    now=clock('2026-11-04T06:00:00+00:00')
    class FixedClock(datetime):
        @classmethod
        def now(cls,tz=None): return now.astimezone(tz)
    monkeypatch.setattr(delivery,'datetime',FixedClock)
    d=sample()
    start,end=d['equity']['dates']
    session=dict(period='1 session',start=start,end=end,model=.01)
    older=dict(session,period='1 year',start='2025-11-03')
    report=dict(nav_date=end,performance=[session,older])
    weights={'core':55,'sentiment':30,'thrust':0}
    release=dict(version=1,as_of=end,inception=start,nav=101,equity_pct=85,target_pct=85,
                 next_close=next_session_close(clock(end+'T23:59:59+00:00')).date().isoformat(),
                 strategies={k:{'target_pct':v} for k,v in weights.items()},signal_dates=dict.fromkeys(weights,end),
                 performance=[session,dict(session,period='Since inception')])
    monkeypatch.setattr(sys,'argv',['deliver_morning','--output',str(tmp_path)]+(['--shared'] if shared else []))
    monkeypatch.setattr(delivery,'resolve_snapshot',lambda source:{})
    monkeypatch.setattr(delivery,'changed_files',lambda *args:[])
    monkeypatch.setattr(delivery,'build',lambda *args,**kwargs:deepcopy(report))
    monkeypatch.setattr(delivery,'fetch_context',lambda *args,**kwargs:(None,'no_context'))
    for case,action in [('lag','delay'),('bad signals','delay'),('no daily','delay'),
                        ('missing eligible week','delay'),('fresh','report')]:
        payload=deepcopy(release)
        if case=='lag':
            payload['as_of']=start
            payload['next_close']=end
            payload['signal_dates']=dict.fromkeys(weights,start)
        elif case=='bad signals': payload['target_pct']=90
        elif case=='no daily': payload['performance']=payload['performance'][1:]
        report['performance']=[session,older]
        if case=='missing eligible week': report['performance'].append(dict(session,period='1 week'))
        def get(url,**kwargs):
            return Mock(json=lambda:d if url==delivery.URL else payload)
        monkeypatch.setattr(delivery.requests,'get',get)
        delivery.main()
        check=json.loads((tmp_path/'check.json').read_text())
        assert check['action']==action
        if case=='lag': assert 'Latest combined close 2 Nov 2026 (Mon)' in check['reasons'][0]
