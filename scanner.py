#!/usr/bin/env python3
"""Read-only Polymarket complement research; see README before use.

Only outgoing network calls: GET Gamma /markets, POST CLOB /books (read-only query).
There are NO order placement, wallet, private key, signing, or login capabilities.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
from pathlib import Path
import sys
import time

from polyarb.api import PublicClient, DataAPIError
from polyarb.core import D, dec, utc_now_secs
from polyarb.engine import analyze_capture, scan_live
from polyarb.paper import PaperPortfolio
from polyarb.report import write_reports

BASE = Path(__file__).resolve().parent


def decimal_arg(value: str) -> Decimal:
    v = dec(value)
    if v is None:
        raise argparse.ArgumentTypeError('must be a finite number')
    return v


def parse_args(args=None):
    p = argparse.ArgumentParser(description='Polymarket complementary YES/NO read-only scanner and paper ledger')
    p.add_argument('--mode', choices=['demo','live','replay'], default='demo',
                   help='demo = offline synthetic; live = public data; replay = JSON snapshot')
    p.add_argument('--input', type=Path, help='required JSON capture for replay mode')
    p.add_argument('--markets', type=int, default=100, help='maximum live markets to discover (1-500)')
    p.add_argument('--shares', type=decimal_arg, default=D('10'), help='YES and NO shares in each hypothetical pair')
    p.add_argument('--fee-rate', type=decimal_arg, default=D('0.07'),
                   help='per-leg conservative taker fee coefficient, not a verified per-market quote')
    p.add_argument('--buffer', type=decimal_arg, default=D('0.01'),
                   help='extra fraction of premiums to allow for execution costs (default: 1%%)')
    p.add_argument('--min-profit', type=decimal_arg, default=D('0.02'),
                   help='minimum theoretical dollars per pair to report / paper enter')
    p.add_argument('--max-age', type=decimal_arg, default=D('60'),
                   help='maximum book timestamp age in seconds')
    p.add_argument('--max-skew', type=decimal_arg, default=D('10'),
                   help='maximum YES/NO book timestamp skew in seconds')
    p.add_argument('--timeout', type=int, default=12, help='per-request timeout (seconds)')
    p.add_argument('--request-delay', type=float, default=0.25,
                   help='sleep before ALL network requests')
    p.add_argument('--cycles', type=int, default=1,
                   help='live scans to perform in this process, max 100')
    p.add_argument('--interval', type=int, default=30,
                   help='seconds between live scan cycles')
    p.add_argument('--out-dir', type=Path, default=Path('results'))
    p.add_argument('--paper', action='store_true', help='track fictional fully hedged fills in paper_portfolio.json')
    p.add_argument('--paper-cash', type=decimal_arg, default=D('500'), help='starting imaginary bankroll')
    p.add_argument('--max-market-fraction', type=decimal_arg, default=D('0.10'),
                   help='fraction of initial paper cash deployable in a single market')
    p.add_argument('--save-snapshot', action='store_true',
                   help='save full market and book JSON for reproducible replay')
    ns = p.parse_args(args)
    if ns.mode == 'replay' and not ns.input:
        p.error('--input is required with --mode replay')
    if not (1 <= ns.markets <= 500 and D('0') < ns.shares <= D('100000') and
            D('0') <= ns.fee_rate <= D('0.20') and D('0') <= ns.buffer <= D('0.2') and
            D('-100000') <= ns.min_profit <= D('100000') and
            D('1') <= ns.max_age <= D('3600') and D('0') <= ns.max_skew <= D('3600') and
            1 <= ns.timeout <= 60 and 0 <= ns.request_delay <= 30 and
            1 <= ns.cycles <= 100 and 1 <= ns.interval <= 3600 and
            ns.paper_cash > 0 and D('0') < ns.max_market_fraction <= D('1')):
        p.error('invalid numeric input; consult --help')
    if ns.mode != 'live' and ns.cycles != 1:
        p.error('--cycles > 1 is supported only in --mode live')
    return ns


def demo_capture():
    fixture = json.loads((BASE / 'examples' / 'demo_capture.json').read_text(encoding='utf-8'))
    stamp = str(utc_now_secs())
    fixture['captured_at'] = stamp
    for b in fixture['books']:
        if b.get('timestamp') == 'AUTO':
            b['timestamp'] = stamp
    return fixture


def run_once(ns, *, client=None):
    if ns.mode == 'demo':
        capture = demo_capture()
        result = analyze_capture(capture, shares=ns.shares, fee_rate=ns.fee_rate,
                                 buffer_rate=ns.buffer, max_age=ns.max_age, max_skew=ns.max_skew)
        print('DEMO MODE: all market/book data are fictional; results are not live.')
    elif ns.mode == 'replay':
        capture = json.loads(ns.input.read_text(encoding='utf-8'))
        result = analyze_capture(capture, shares=ns.shares, fee_rate=ns.fee_rate,
                                 buffer_rate=ns.buffer, max_age=ns.max_age, max_skew=ns.max_skew)
        print('REPLAY MODE: historic snapshot data; not current live prices.')
    else:
        client = client or PublicClient(timeout=ns.timeout, delay=ns.request_delay)
        result, capture = scan_live(client, count=ns.markets, shares=ns.shares,
                                    fee_rate=ns.fee_rate, buffer_rate=ns.buffer,
                                    max_age=ns.max_age, max_skew=ns.max_skew)
        print('LIVE READ-ONLY MODE: public price data only; no trading. ')
    ns.out_dir.mkdir(parents=True, exist_ok=True)
    if ns.save_snapshot:
        path = ns.out_dir / 'snapshot.json'
        path.write_text(json.dumps(capture, indent=2), encoding='utf-8')
        print('Saved reusable capture to', path)
    portfolio = None
    paper_reasons = Counter()
    if ns.paper:
        path = ns.out_dir / 'paper_portfolio.json'
        portfolio = PaperPortfolio.load(path, initial_cash=ns.paper_cash)
        for quote in result.quotes:
            paper_reasons[portfolio.consider(quote, min_profit=max(D('0.000001'), ns.min_profit),
                                             fraction_per_market=ns.max_market_fraction)] += 1
        portfolio.save(path)
    dashboard = write_reports(result, ns.out_dir, paper=portfolio,
                              min_profit=max(D('0.0000001'), ns.min_profit))
    print(f'Markets discovered: {result.discovered} | full-depth paired books evaluated: {result.evaluated}')
    print('Rejection diagnostics:', json.dumps(dict(result.reasons), sort_keys=True))
    for q in result.quotes:
        if q.theoretical_edge >= max(D('0.0000001'), ns.min_profit):
            print(f'  THEORETICAL +${q.theoretical_edge:.4f} ({q.roi_pct:.2f}%) '
                  f'for {q.shares} complete pairs | {q.question[:65]}')
    if ns.paper:
        print(f'Paper ledger: {len(portfolio.positions)} virtual pairs, '
              f'${portfolio.free_cash:.2f} uncommitted, '
              f'${portfolio.theoretical_locked_edge:.4f} theoretical settlement edge (NOT realized)')
        print('Paper decisions:', dict(paper_reasons))
    if result.errors:
        print('WARNINGS: CLOB batch errors:', *result.errors, sep='\n  ', file=sys.stderr)
    print('Dashboard:', dashboard)
    print('No orders placed. All candidates and paper fills are hypothetical.')
    return result


def main(argv=None):
    ns = parse_args(argv)
    try:
        for cycle in range(ns.cycles):
            if ns.cycles > 1:
                print(f'\nScan cycle {cycle+1}/{ns.cycles}')
            run_once(ns)
            if cycle != ns.cycles - 1:
                time.sleep(ns.interval)
        return 0
    except (DataAPIError, OSError, ValueError, json.JSONDecodeError) as err:
        print(f'ERROR: {err}', file=sys.stderr)
        if ns.mode == 'live':
            print('Live data access was unsuccessful. Try offline --mode demo to verify installation.', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Interrupted safely. No orders placed.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())
