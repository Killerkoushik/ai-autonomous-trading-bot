"""Produce identical human-readable and Codex agent cards."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cards = [
('Scout','Classify market conditions.', 'Closed one-minute Binance Spot candles for each configured USDT pair', 'Calm, ranging, nervous or free fall, with evidence or a data warning', 'After each completed minute', 'team.scout and local observation records', 'Choose a playbook, size or order'),
('Strategist','Choose a price-action response.', 'Scout labels, same-minute triggers, book liquidity, trading filters and estimated costs', 'Ranked eligible breakouts or rebounds, one research candidate or wait, with the reason', 'After Scout on each valid minute', 'team.strategist, scanner.rank and rules.toml', 'Predict profits, change parameters or authorize orders'),
('Lab','Evaluate playbooks against USDT cash.', 'Verified Binance archives, fixed assumptions and the prior training year', 'Year-by-year out-of-sample costs, returns, drawdowns and rejection reasons', 'Before deployment, after approved research changes and during nightly evidence review', 'lab.py outputs and reports/evidence.json', 'Tune on the test year, overwrite rules or release an order'),
('Shield','Veto unsafe actions.', 'Rules, benchmark, permission, size, stop, timestamps, exposure and drawdown', 'All veto reasons and limit breaches', 'Every cycle and before every potential action', 'team.shield, scanner.executable, team.quantity and the BTC-only exam', 'Relax a limit, infer consent, or contact a broker'),
('Pilot','Enforce the paper broker boundary.', 'Shield vetoes and reconciled Spot Testnet status', 'Blocked status or verified account connectivity, with unresolved events flagged', 'At each proposed action or status check', 'broker.py status and local incident records', 'Transmit orders in this blocked build, touch live endpoints, retry an uncertain order or disclose credentials'),
('Journal','Maintain the decision record.', 'Timestamped observations, blocks, incidents, reasons and confirmed outcomes', 'Audit records, daily counts and unknown result flags', 'Each cycle and at daily reconciliation', 'journal.py and state/journal.sqlite3 in read-only mode for AI review', 'Infer fills, change history, suggest trades or message the owner directly')]
blocks=[]
for name, job, reads, output, when, tools, forbidden in cards:
    path = '.codex/agents/'+name.lower()+'.toml'
    body = f"""name = "{name.lower()}"
description = "{job}"
model = "gpt-6.3-astra"
model_reasoning_effort = "high"
developer_instructions = \"\"\"
Job – {job}
Reads – {reads}.
Outputs – {output}.
Runs – {when}.
Tools – {tools}.
Never – {forbidden}.
File – {path}
Report only to the coordinator. Read only. Never access secrets, change files, place orders or assume an unknown value. Cite UTC times and sources. Label estimates.
\"\"\"
"""
    (root/'ops/cards'/Path(path).name).write_text(body)
    blocks.append('## '+name+'\n\n```toml\n'+body+'```')
(root/'reports/agents.md').write_text('# Codex agent cards\n\nThe parent session is the coordinator. Each block is the entire indicated file.\n\n'+'\n\n'.join(blocks)+'\n')
