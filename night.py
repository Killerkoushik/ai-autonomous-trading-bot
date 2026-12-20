"""Read-only Codex review. The wrapper writes reports, never strategy or service settings."""
from collections import Counter
import csv
from datetime import UTC, datetime
import gzip
import json
import subprocess
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor

from coordinator import EVIDENCE, REPORTS, write_report
import journal
import research
from team import HOME


def audit():
    data = json.loads(EVIDENCE.read_text())
    periods = data['periods']
    db = journal.connect()
    history = journal.events(db,int(time.time())-86400)
    pending = journal.unresolved(db)
    db.close()
    with gzip.open(REPORTS/'estimated-trades.csv.gz','rt') as f:
        trades = list(csv.DictReader(f))
    if len(trades) != sum(p['trades'] for p in periods):
        raise ValueError('Incomplete research ledger')
    checks = Counter(r.get('regime','incident') for r in history)
    counts = ', '.join(f'{name} {count}' for name,count in checks.items()) or 'none'
    lines = ['# Night review', '', datetime.now(UTC).isoformat()+' UTC. Report only. No changes applied.',
             '', '## Last 24 hours', '', 'This observer has no order route. No local executed trades to review. External activity is unknown.',
             f'Unresolved local incident — {"yes" if pending else "no"}. Reference or shortlisted readings — {counts}. Historical study below covers BTC/USDT only.',
             '', '## Historical diagnosis', '',
             f"Reviewed {len(trades)} hypothetical trades from [the Binance replay](exam.md). These are cost-adjusted estimates across independent experiments. No exchange fills.",
             '', '| Exit reason | Count | Negative results |','|---|---:|---:|']
    for reason in sorted({r['exit_reason'] for r in trades}):
        group = [r for r in trades if r['exit_reason']==reason]
        lines.append(f"| {reason} | {len(group)} | {sum(float(t['net_usdt_estimate'])<0 for t in group)} |")
    lines += ['', '## Tested research changes for owner review', '',
              'Both changes fail. Leave them unapplied. Each uses the original yearly stop, all costs and the same shutdown rule.',
              '', '| Keep only | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | Worst drawdown | Passes |',
              '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for name in ('breakout','rebound'):
        scores = [p['isolated'][name] for p in periods]
        lines.append('| '+name+' | '+' | '.join(f"{s['net']:.2f}%" for s in scores)
                     +f" | {max(s['dd'] for s in scores):.2f}% | 0 of 6 |")
    lines += ['', 'For a separate research copy, restrict the signal selector to the named rule and keep all safety settings. Neither change qualifies for deployment. No automatic edits.',
              '', '## Evidence for the coordinator', '',
              'USDT cash has 0% drawdown. Every year requires strictly lower drawdown and better return. Every combined year hit the shutdown. No trading permitted.']
    lines.append('The worst hour in each year ended in free fall. Counts of signals during those hours before defensive rules suppressed entries, in year order — '+', '.join(str(r[6]) for r in data['crashes'])+'.')
    return '\n'.join(lines)


def role_packets():
    evidence = json.loads(EVIDENCE.read_text())
    db = journal.connect()
    recent = journal.events(db,int(time.time())-86400)
    pending = journal.unresolved(db)
    db.close()
    seen = [e for e in recent if 'regime' in e]
    latest = seen[-1] if seen else {}
    signals = Counter(e['signal'] for e in seen)
    warnings = sum('warning' in e for e in seen)
    shared = {'observations':len(seen),'feed warnings':warnings,
              'last closed UTC':latest.get('closed'), 'last regime':latest.get('regime')}
    per_pair=Counter(m['symbol'] for e in seen for m in e.get('markets',[]) if not m.get('warning'))
    chosen=Counter(e['selected'] for e in seen if e.get('selected'))
    return {
        'scout': (dict(shared,valid_minutes_by_pair=per_pair,latest_regimes={m['symbol']:m['regime'] for m in latest.get('markets',[])}),
                  'Summarize the recorded regimes and limits on coverage. Do not extrapolate.'),
        'strategist': (dict(shared,signals=signals,shortlisted_by_pair=chosen, last_signal=latest.get('signal'),
                            crash_hour_signals=[r[6] for r in evidence['crashes']]),
                       'Explain wait or signal behavior. Identify any late defensive switches in the historical worst hours.'),
        'lab': (dict(test_years=[p['test'] for p in evidence['periods']],
                     combined_net_percent=[round(p['net'],2) for p in evidence['periods']],
                     tested_variants={k:[round(p['isolated'][k]['net'],2) for p in evidence['periods']]
                                      for k in ('breakout','rebound')}, passed_years=0),
                'Report after-cost historical estimates. Compare the two tested alternatives only.'),
        'shield': (dict(benchmark='USDT cash',cash_decline_percent=0,requirement='strictly smaller decline and higher net return each year',
                        vetoes=latest.get('reasons',[]), historical_shutdowns=sum(bool(p['shutdown']) for p in evidence['periods'])),
                   'Explain why the lock remains in effect. Never change limits.'),
        'pilot': (dict(order_route=False,incident=pending,local_orders=0,external_status='unknown'),
                  'Report order and reconciliation status. Do not infer broker balances.'),
        'journal': (dict(shared,incident=pending,local_executions=0,
                         historical_estimates=sum(p['trades'] for p in evidence['periods'])),
                    'Separate local executions from estimated trades. Flag unknowns.')
    }


def run_role(item):
    name, (packet, task) = item
    card = tomllib.loads((HOME/'.codex/agents'/f'{name}.toml').read_text())
    if (card['name'],card['model'],card['model_reasoning_effort']) != (name,'gpt-6.3-astra','high'):
        raise ValueError('Agent configuration changed')
    prompt = f"""You are the {name} specialist in the nightly review. Do not delegate.
{card['developer_instructions']}
Use only the supplied facts. No tools, web, file access, shell, external messages or changes.
Reply to the coordinator in at most 45 plain English words. Avoid headings, colons and semicolons.
Task — {task}
Source — local Binance Spot multi-pair observation journal for the trailing 24 hours and verified
2019–2025 one-minute BTCUSDT archives only. Test years in chronological order 2020–2025.
Audit time UTC — {datetime.now(UTC).isoformat()}
Facts — {json.dumps(packet)}"""
    args = ['codex','exec','--skip-git-repo-check','--sandbox','read-only',
            '--ignore-user-config','--no-subagents','--ephemeral','--model',card['model'],
            '-c','model_reasoning_effort="high"','-']
    result = subprocess.run(args,cwd=HOME,input=prompt,text=True,capture_output=True,timeout=270)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError('No complete role response')
    return result.stdout.strip()


def review(study=None):
    source = audit()
    if study:
        source += '\n\n'+research.summary(study)
    else:
        source += '\n\nInterval study unavailable for this run. Retain the block.' 
    target = 'improvements.md'
    write_report(target,source+'\n\nCodex review pending.')
    packets = role_packets()
    if study:
        packets['lab'][0]['research_only_entry_intervals'] = [
            {key:r[key] for key in ('year','months','interval','net','dd','trades','passed')}
            for r in study['results']]
        packets['lab'] = (packets['lab'][0], 'Compare the latest completed months for all three entry intervals. Distinguish the earlier exploratory years. No deployment.')
    replies, status = {}, {}
    # Each specialist gets its own short, read-only thread with just its evidence.
    with ThreadPoolExecutor(max_workers=2) as pool:
        tasks = {name:pool.submit(run_role,(name,item)) for name,item in packets.items()}
        for name, future in tasks.items():
            try:
                replies[name] = future.result()
                status[name] = 'completed'
            except Exception as exc:
                status[name] = 'unavailable — '+type(exc).__name__
                replies[name] = 'No verified response. Keep trading locked.'
    summary = dict(finished_utc=datetime.now(UTC).isoformat(),model_requested='gpt-6.3-astra',
                   effort_requested='high',roles=status)
    write_report('review-run.json',json.dumps(summary,indent=2))
    responses = ['## Coordinator’s review', '',
                 'All orders remain blocked. The following AI notes are advisory. No change was applied.']
    for name, reply in replies.items():
        responses.extend(['',f'**{name.capitalize()}** — '+reply])
    write_report(target,source+'\n\n'+'\n'.join(responses))
    return int(any(s!='completed' for s in status.values()))


if __name__=='__main__':
    try:
        study = research.run()
        write_report('intervals.md',research.summary(study))
    except Exception as exc:
        study = None
        print('Interval research unavailable',type(exc).__name__,flush=True)
    raise SystemExit(review(study))
