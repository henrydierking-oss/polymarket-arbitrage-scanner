"""Machine-readable report and dependency-free local HTML dashboard."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from html import escape
from pathlib import Path
import csv
import json

from .engine import ScanResult

QUOTE_COLUMNS = ['market_id','question','shares','yes_best_ask','no_best_ask',
                 'yes_avg_ask','no_avg_ask','premium_cost','assumed_fees',
                 'execution_buffer','assumed_total_cost','settlement_payout',
                 'theoretical_edge','roi_pct','fee_rate','condition_id','url']


def safe_csv_cell(value):
    """Prevent spreadsheet formula execution if a market question starts with = + - or @."""
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def write_reports(result: ScanResult, output: Path, *, paper=None, min_profit=Decimal('0')):
    output.mkdir(parents=True, exist_ok=True)
    filtered = [q for q in result.quotes if q.theoretical_edge >= min_profit]
    with (output / 'opportunities.csv').open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=QUOTE_COLUMNS)
        writer.writeheader()
        writer.writerows([{k: safe_csv_cell(q.as_dict()[k]) for k in QUOTE_COLUMNS} for q in filtered])
    payload = {
        'generated_at_utc': datetime.now(timezone.utc).isoformat(),
        'discovered_markets': result.discovered, 'evaluated_books': result.evaluated,
        'books_received': result.books_fetched, 'theoretical_candidates': len(filtered),
        'reason_counts': dict(result.reasons), 'errors': result.errors,
        'opportunities': [q.as_dict() for q in filtered],
        'disclaimer': 'Theoretical locked-in complement value IF both legs fill; NOT executable or realized profit.',
    }
    (output / 'report.json').write_text(json.dumps(payload, indent=2), encoding='utf-8')
    (output / 'dashboard.html').write_text(render_html(payload, paper.as_dict() if paper else None), encoding='utf-8')
    return output / 'dashboard.html'


def render_html(payload: dict, paper: dict | None) -> str:
    esc = lambda s: escape(str(s), quote=True)
    candidates = payload.get('opportunities', [])
    rows = []
    for item in candidates:
        val = Decimal(item['theoretical_edge'])
        pct = Decimal(item['roi_pct'])
        name = esc(item.get('question', ''))
        url = item.get('url', '')
        title = f'<a href="{esc(url)}" rel="noopener noreferrer" target="_blank">{name}</a>' if url.startswith('https://polymarket.com/event/') else name
        rows.append(f'<tr><td>{title}</td><td>{esc(item["shares"])}</td>'
                    f'<td>${Decimal(item["premium_cost"]):.4f}</td>'
                    f'<td>${Decimal(item["assumed_fees"]):.4f}</td>'
                    f'<td><b>${val:.4f}</b></td><td>{pct:.2f}%</td></tr>')
    paper_line = ''
    if paper:
        paper_line = (f'<section class="paper"><h2>Paper-only portfolio</h2>'
                      f'<div class="tiles"><div><small>Starting cash</small><strong>${Decimal(paper["initial_cash"]):.2f}</strong></div>'
                      f'<div><small>Uncommitted cash</small><strong>${Decimal(paper["free_cash"]):.2f}</strong></div>'
                      f'<div><small>Hypothetical pairs held</small><strong>{len(paper["positions"])}</strong></div>'
                      f'<div><small>Theoretical settlement edge (not realized)</small>'
                      f'<strong>${Decimal(paper["theoretical_locked_edge"]):.4f}</strong></div></div></section>')
    reason_rows = ''.join(f'<li><span>{esc(k.replace("_", " "))}</span> <strong>{v}</strong></li>'
                          for k,v in sorted(payload.get('reason_counts', {}).items()))
    errors = payload.get('errors', [])
    error_message = ('<p class="warning">Some API batches failed: ' + esc('; '.join(errors)[:400]) + '</p>') if errors else ''
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PolyArb Research | Read-only Dashboard</title><style>
:root {{color-scheme:dark; font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
*{{box-sizing:border-box}}body{{margin:0;background:#0a101c;color:#ecf0f7}}main{{max-width:1100px;margin:0 auto;padding:36px 24px}}
header{{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}}
h1{{font-size:30px;letter-spacing:-.8px;margin:12px 0}}h2{{font-size:17px;margin:0 0 20px}}p,small{{color:#94a3b8}}.tag{{background:#1d3340;color:#7ee8c8;padding:7px 12px;border-radius:20px;font-size:12px;font-weight:700}}
.tiles{{display:grid;grid-template-columns:repeat(auto-fit,minmax(185px,1fr));gap:12px;margin:18px 0 28px}}
.tiles>div{{background:#121f33;padding:20px;border:1px solid #273852;border-radius:14px}}small{{display:block;font-size:12px;margin-bottom:12px}}strong{{display:block;font-size:27px;font-variant-numeric:tabular-nums}}
.panel,.paper{{background:#121a29;border:1px solid #29374b;border-radius:14px;padding:20px;margin:20px 0;overflow:auto}}
table{{border-collapse:collapse;width:100%;font-size:13px;white-space:nowrap}}th,td{{text-align:left;padding:15px 12px;border-bottom:1px solid #26354a}}td:first-child{{white-space:normal;min-width:250px;max-width:400px}}th{{color:#99aabd;font-size:11px;text-transform:uppercase;letter-spacing:.09em}}td b{{color:#7de8c3}}a{{color:#c8defb;text-decoration:none}}a:hover{{text-decoration:underline}}
.summary{{display:flex;gap:20px;flex-wrap:wrap}}.summary li{{display:flex;gap:28px;justify-content:space-between;max-width:380px;padding:8px 0;border-bottom:1px solid #26354a;font-size:13px}}ul{{padding:0;list-style:none;flex:1}}.summary strong{{font-size:14px}}.warning{{background:#44281b;border-radius:8px;padding:12px;color:#ffd5b5}}footer{{padding:16px 0 40px;line-height:1.6}}
</style></head><body><main>
<header><div><span class="tag">RESEARCH ONLY • NO ORDERS</span><h1>Polymarket Arbitrage Scanner</h1><p>Snapshot-based theoretical complements, not tradable guarantees</p></div><span style="color:#94a3b8;font-size:12px">{esc(payload.get('generated_at_utc', ''))}</span></header>
<div class="tiles"><div><small>Markets discovered</small><strong>{int(payload.get('discovered_markets',0))}</strong></div>
<div><small>Paired books evaluated</small><strong>{int(payload.get('evaluated_books',0))}</strong></div>
<div><small>Positive theoretical candidates</small><strong>{len(candidates)}</strong></div></div>
{paper_line}{error_message}
<section class="panel"><h2>Potential complement spreads</h2>
<table><thead><tr><th>Market</th><th>Shares</th><th>Premium</th><th>Assumed fees</th><th>Theoretical edge</th><th>ROI</th></tr></thead>
<tbody>{''.join(rows) if rows else '<tr><td colspan="6">No candidates passed the filters in this snapshot.</td></tr>'}</tbody></table></section>
<section class="panel"><h2>Diagnostics</h2><div class="summary"><p>Each market needs current, matching YES and NO books with enough ask depth. Rejections below explain discarded markets.</p><ul>{reason_rows or '<li>No rejections</li>'}</ul></div></section>
<footer><p><b>Important:</b> Paired buys are not atomic. Snapshot data, fee assumptions, settlement exceptions, georestrictions, and disappearing liquidity can invalidate any apparent edge. Virtual entries assume perfect hedge fills; no actual trades or realized profits are generated.</p></footer>
</main></body></html>'''
