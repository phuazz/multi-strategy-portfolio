"""Freshness-gated GitHub email with a durable, fail-closed delivery ledger.

Python months are 1-indexed; weekday Monday=0. All scheduling uses Asia/Singapore.
The state branch contains delivery metadata and public shadow-trial snapshot references.
No recipient, credential, email body or personal identifier is committed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import smtplib
import ssl
from datetime import datetime, timezone
from morning_mime import compose
from pathlib import Path
from morning_clock import delivery_window, phase

import requests

from config import MORNING_BENCHMARKS, load_registry
from morning_report import URL, PAGE, build, series
from nyse_sessions import last_completed_session
from portfolio_freshness import evaluate_book
from morning_risk_trial import BASE_DATE, INITIAL, git_blob, panel, plan
from render_morning import write_bundle, delay_html, report_subject
from morning_signals import CombinedPending, close_label, fetch_combined
from source_revision import changed_files, resolve_snapshot
from private_market_context import fetch as fetch_context

STATE_BRANCH='morning-mail-state'


def freshness(d, now):
    expected=last_completed_session(now).isoformat()
    reasons=[]
    meta=d.get('meta',{})
    if meta.get('live_asOf') != expected:
        reasons.append(f'Official NAV ends {meta.get("live_asOf","unknown")}; expected {expected}')
    health = d.get('health', {})
    ancillary_only = health.get('level') == 'warn' and bool(health.get('dashboard_only_history_warnings'))
    if health.get('level') != 'ok' and not ancillary_only:
        reasons.append('Dataset health is not OK')
    if health.get('benchmark_ok') is not True and not ancillary_only:
        reasons.append('Dataset check benchmark_ok is not confirmed')
    for field in ('consistency_ok','reconcile_ok'):
        if health.get(field) is not True:
            reasons.append(f'Dataset check {field} is not confirmed')
    book=evaluate_book(meta.get('portfolio_anchor'),meta.get('strategy_asOf'),now)
    if book['level'] != 'ok':
        reasons.append(f'Executed book covers {book["asOf"]}; required {book["expected"]}')
    for key,label in MORNING_BENCHMARKS.items():
        b=d.get('equity',{}).get('benchmarks',{}).get(key,{})
        if not b.get('dates') or b['dates'][-1] != expected or b.get('asOf') != expected:
            reasons.append(f'{label} does not end on the required valuation date')
        else:
            series(b['dates'],b['equity'])
    # Do not trust the badge when the NAV array differs from its metadata.
    eq=d.get('equity',{})
    dates=(eq.get('live') or {}).get('dates') or eq.get('dates',[])
    if not dates or dates[-1] != expected:
        reasons.append('Published NAV observations do not reach the required close')
    return reasons


def choose_action(now, ready, report_record, delay_record):
    if not delivery_window(now): return 'outside-window'
    for record in (report_record,delay_record):
        if record and record.get('status') != 'sent':
            raise RuntimeError('Uncertain prior send: review Gmail and the ledger before retrying')
    if report_record: return 'already-sent'
    if ready: return 'report'
    if phase(now) == 'recovery' and not delay_record: return 'delay'
    return 'waiting'


class GitHubLedger:
    def __init__(self):
        self.repo=os.environ['GITHUB_REPOSITORY']
        self.api=f'https://api.github.com/repos/{self.repo}'
        self.http=requests.Session()
        self.http.headers.update({'Authorization':f'Bearer {os.environ["GITHUB_TOKEN"]}',
                                  'Accept':'application/vnd.github+json'})

    def request(self,method,path,**kwargs):
        r=self.http.request(method,self.api+path,timeout=30,**kwargs)
        return r

    def ensure_branch(self):
        r=self.request('GET',f'/git/ref/heads/{STATE_BRANCH}')
        if r.status_code==404:
            head=self.request('GET','/git/ref/heads/main'); head.raise_for_status()
            r=self.request('POST','/git/refs',json={'ref':f'refs/heads/{STATE_BRANCH}','sha':head.json()['object']['sha']})
        r.raise_for_status()

    def read(self,key):
        r=self.request('GET',f'/contents/mail-ledger/{key}.json',params={'ref':STATE_BRANCH})
        if r.status_code==404: return None,None
        r.raise_for_status(); obj=r.json()
        return json.loads(base64.b64decode(obj['content'])),obj['sha']

    def write(self,key,value,sha=None):
        payload={'message':f'Morning email {key}: {value["status"]}', 'branch':STATE_BRANCH,
                 'content':base64.b64encode(json.dumps(value,indent=2).encode()).decode()}
        if sha: payload['sha']=sha
        r=self.request('PUT',f'/contents/mail-ledger/{key}.json',json=payload)
        r.raise_for_status()
        return r.json()['content']['sha']

    def trial_state(self, expected):
        """Use the most recent accepted trial checkpoint, including across holidays or outages."""
        root = self.request('GET', f'/git/trees/{STATE_BRANCH}')
        root.raise_for_status()
        folder = next((e for e in root.json()['tree'] if e['path'] == 'mail-ledger'), None)
        if not folder:
            return INITIAL
        listing = self.request('GET', '/git/trees/' + folder['sha'])
        listing.raise_for_status()
        tree = listing.json()
        if tree['truncated']:
            raise ValueError('Incomplete delivery ledger listing')
        names = sorted((e['path'] for e in tree['tree'] if e['path'].endswith('-report.json')
                        and e['path'][:10] >= BASE_DATE), reverse=True)
        for name in names:
            record, _ = self.read(name[:-5])
            if record is None:
                raise ValueError('Delivery ledger changed during trial lookup')
            if 'risk_trial' in record:
                if record['status'] != 'sent' or name[:10] >= expected:
                    raise ValueError('Trial checkpoint requires delivery reconciliation')
                return record['risk_trial']
        return INITIAL

    def published_panel(self, sha):
        r = self.request('GET', '/git/blobs/' + sha)
        r.raise_for_status()
        obj = r.json()
        raw = base64.b64decode(obj['content'])
        if obj['sha'] != sha or git_blob(raw) != sha:
            raise ValueError('Archived public dataset hash mismatch')
        return panel(json.loads(raw))


def deliver_once(ledger,key,subject,body,html,pdf,send,now,trial=None):
    record,sha=ledger.read(key)
    if record:
        if record.get('status')=='sent': return False
        raise RuntimeError('Pending send exists; automatic resend is prohibited')
    digest=hashlib.sha256((subject+'\n'+body+'\n'+html).encode()).hexdigest()
    if pdf: digest=hashlib.sha256((digest+hashlib.sha256(Path(pdf).read_bytes()).hexdigest()).encode()).hexdigest()
    message_id=f'<msp-{hashlib.sha256(key.encode()).hexdigest()[:24]}@portfolio-monitor.local>'
    record={'status':'sending','attempted_at_utc':now.isoformat(),'content_sha256':digest,
            'run_id':os.environ.get('GITHUB_RUN_ID','local-validation')}
    if trial is not None:
        record['risk_trial'] = trial
    claim=ledger.write(key,record,sha)
    # A crash after the claim or an uncertain SMTP result fails closed. Operators
    # inspect the deterministic Message-ID in Gmail before repairing the ledger.
    send(subject,body,html,pdf,message_id)
    record.update(status='sent',accepted_at_utc=datetime.now(timezone.utc).isoformat())
    ledger.write(key,record,claim)
    return True


def send_smtp(subject,body,html,pdf,message_id):
    sender=os.environ['GMAIL_USER'].strip()
    recipient=os.environ['MORNING_REPORT_TO'].strip()
    if any(any(c in value for c in ',;\r\n') or value.count('@') != 1 for value in (sender,recipient)):
        raise ValueError('Sender and recipient must each identify one mailbox')
    msg=compose(body,html,Path(pdf).read_bytes() if pdf else None,message_id)
    msg['From']=f'Multi-Strategy Portfolio <{sender}>'
    msg['To']=recipient
    msg['Subject']=subject
    with smtplib.SMTP_SSL('smtp.gmail.com',465,context=ssl.create_default_context(),timeout=45) as smtp:
        smtp.login(sender,os.environ['GMAIL_APP_PASSWORD'])
        rejected=smtp.send_message(msg)
        if rejected: raise RuntimeError('SMTP rejected the recipient')


def verified_bundle(report, out, dataset, now):
    """A context layout failure must not suppress an otherwise valid report."""
    from verify_mail_layout import verify_html, verify_pdf, verify_attribution_content
    def verify(r):
        write_bundle(r,out)
        verify_html(out/'report.html')
        verify_pdf(out/'portfolio-review.pdf')
        verify_attribution_content(r,out/'portfolio-review.pdf',out/'report.html')
    try:verify(report)
    except Exception:
        if not report.get('market_context'):raise
        section = report.get('risk_trial')
        combined_sections = {k:report[k] for k in ('combined_signals','combined_performance','risk_update','beta_image','inception_core','backtest_attribution') if k in report}
        report=build(dataset,now)
        report.update(combined_sections)
        if section:
            report['risk_trial'] = section
        verify(report)
        return report,'omitted_after_render_check'
    return report,None


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--send',action='store_true')
    ap.add_argument('--shared',action='store_true',help='Use the separate shared-copy delivery ledger')
    ap.add_argument('--preview',action='store_true')
    ap.add_argument('--check-context',action='store_true',help='Read-only private transport check; no email')
    ap.add_argument('--output',default='data/morning-email')
    ap.add_argument('--market-context',help='Private local JSON for preview only')
    ap.add_argument('--check-ready',action='store_true',help='Check published inputs without private context, ledger writes or mail')
    ap.add_argument('--check-ledger',action='store_true',help='Skip rendering when both reports are already sent')
    ap.add_argument('--check-render',action='store_true',help='Also render the two risk pages without delivery')
    args=ap.parse_args()
    if args.check_render and not args.check_ready:
        raise ValueError('Render verification requires read-only mode')
    if (args.check_ready or args.check_ledger) and (args.send or args.preview or args.check_context or (args.check_ready and args.check_ledger)):
        raise ValueError('Read-only checks cannot be combined with other modes')
    if args.send and args.preview: raise ValueError('Preview and send are mutually exclusive')
    if args.check_context and (args.send or args.preview):raise ValueError('Context check cannot send or preview')
    if args.market_context and not args.preview: raise ValueError('Local context requires preview mode')
    now=datetime.now(timezone.utc)
    if args.send and not delivery_window(now):
        print('outside-window'); return
    expected=last_completed_session(now).isoformat()
    if args.check_ledger:
        ledger = GitHubLedger()
        done = all((ledger.read(expected+suffix)[0] or {}).get('status') == 'sent'
                   for suffix in ('-report', '-shared-report'))
        print(f'{expected}: both reports already sent={done}')
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as stream:
            print(f'complete={str(done).lower()}', file=stream)
        return
    delivery_key = expected+'-shared' if args.shared else expected
    out=Path(args.output); out.mkdir(parents=True,exist_ok=True)
    if args.check_context:
        _,status=fetch_context(expected,now)
        result={'action':'context-check','expected_session':expected,'market_context_status':status,'checked_at_utc':now.isoformat()}
        (out/'check.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result));return
    ledger=GitHubLedger() if args.send else None
    report_record=delay_record=None
    if ledger:
        ledger.ensure_branch()
        report_record,_=ledger.read(delivery_key+'-report')
        delay_record,_=ledger.read(delivery_key+'-delay')
        if report_record and report_record.get('status')=='sent':
            print('already-sent'); return
    d=None; report=None; context_status='not_attempted'; trial=None
    try:
        response=requests.get(URL,params={'mail_check':now.isoformat()},timeout=45)
        response.raise_for_status(); d=response.json()
        reasons=freshness(d,now)
        source=load_registry('multi-strategy-portfolio')['source']
        snapshot=resolve_snapshot(source)
        if changed_files(d['meta'],snapshot,source):
            reasons.append('The deployed page has not yet consumed the latest engine publication')
            if (args.send or args.check_ready) and os.environ.get('GITHUB_OUTPUT'):
                with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as output:
                    output.write('source_changed=true\n')
        # Normal report generation itself guards malformed levels and live anchors.
        if not reasons or args.preview:
            context,context_status = None,'excluded_from_shared_copy'
            if not args.check_ready and (not args.shared or os.environ.get('SHARE_BRIEFING')=='true'):
                context,context_status=fetch_context(d['meta']['live_asOf'],now,local_path=args.market_context)
            from report_sessions import restore
            d=restore(d)
            report=build(d,now,market_context=context)
            report['portfolio_only'] = args.shared and os.environ.get('SHARE_BRIEFING') != 'true'
            report.update(fetch_combined(report['nav_date'],now,d['equity']['benchmarks'].get('SPY',{}),
                                         required_periods=None if args.preview else report['performance'],
                                         core_blob=git_blob(response.content) if isinstance(getattr(response,"content",None),bytes) else None))
            release = report.pop('_risk_release',None)
            if (args.send or args.check_render) and not reasons:
                from hosted_risk import attach
                attach(report,d,release,ledger or GitHubLedger(),out,dry=args.check_ready)
            if ledger and not reasons and not args.shared:
                state = ledger.trial_state(expected)
                blob = git_blob(response.content)
                section, trial = plan(d, blob, state, ledger.published_panel, now)
                if trial != state and trial['last'] == blob and not ledger.published_panel(blob):
                    raise ValueError('Current risk checkpoint is unavailable in the public archive')
                report['risk_trial'] = section
    except CombinedPending as exc:
        reasons.append(str(exc))
    except Exception as exc:
        if args.check_ready and os.environ.get('VERIFY_ONLY') == 'true':
            raise
        reasons=[f'Data verification failed ({type(exc).__name__})']
        if args.preview: raise
    action=choose_action(now,not reasons,report_record,delay_record)
    if args.check_ready:
        action='pending' if reasons else 'ready'
        context_status='not_attempted'
        if not reasons and args.check_render:
            verified_bundle(report,out,d,now)
            print('Risk pages and email verified without delivery')
        elif reasons and os.environ.get('VERIFY_ONLY') == 'true':
            raise ValueError('Hosted report pending: '+str(reasons))
    if args.preview:
        write_bundle(report,out,preview=True)
        (out/'delay.html').write_text(delay_html(expected,reasons or ['Illustrative delayed-data notice']),encoding='utf-8')
        (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print('Preview only; no email sent'); return
    result={'action':action,'expected_session':expected,'reasons':reasons,'checked_at_utc':now.isoformat(),'market_context_status':context_status}
    (out/'check.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))
    if not args.send or action not in ('report','delay'): return
    if action=='report':
        report,omitted=verified_bundle(report,out,d,now)
        if omitted:
            result['market_context_status']=omitted
            (out/'check.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
            print(json.dumps(result))
        html=(out/'report.html').read_text(encoding='utf-8')
        from pypdf import PdfReader
        pdf=out/'portfolio-review.pdf'
        reader=PdfReader(pdf)
        extra = int(bool(report.get('market_context')) and 'Market developments' in reader.pages[-1].extract_text())
        if not 5 <= len(reader.pages) <= 8 + extra or not all(page.extract_text().strip() for page in reader.pages):
            raise ValueError('Unexpected page count or empty page in attribution dossier')
        subject=report_subject(report)
        body=(out/'report.txt').read_text(encoding='utf-8')
        deliver_once(ledger,delivery_key+'-report',subject,body,html,pdf,send_smtp,now,trial=trial)
    else:
        subject=f'[Multi-Strategy Portfolio] Data delayed | {close_label(expected)}'
        body=f'The morning report is waiting for verified data for the US close {expected}.\n'+'\n'.join(reasons)+f'\nThe full report and PDF will follow when the checks pass.\n{PAGE}'
        html=delay_html(expected,reasons)
        (out/'delay.html').write_text(html,encoding='utf-8')
        from verify_mail_layout import verify_html
        verify_html(out/'delay.html')
        deliver_once(ledger,delivery_key+'-delay',subject,body,html,None,send_smtp,now)


if __name__=='__main__':
    try:main()
    except Exception:
        # Renderers can include document text in exceptions. Public CI must not.
        if os.environ.get('GITHUB_ACTIONS')=='true':
            raise SystemExit('Private report operation failed; inspect delivery status before retrying') from None
        raise
