"""Capital-constrained paper ledger. Virtual fills are NEVER actual market trades."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from datetime import datetime, timezone
import json

from .core import Quote, D


class PaperPortfolio:
    def __init__(self, initial_cash: Decimal, positions=None, *, created_utc=None):
        if initial_cash <= 0:
            raise ValueError('initial cash must be positive')
        self.initial_cash = initial_cash
        self.positions = list(positions or [])
        self.created_utc = created_utc or datetime.now(timezone.utc).isoformat()

    @property
    def committed(self) -> Decimal:
        return sum((D(p['hypothetical_cost']) for p in self.positions), D('0'))

    @property
    def free_cash(self) -> Decimal:
        return self.initial_cash - self.committed

    @property
    def theoretical_locked_edge(self) -> Decimal:
        return sum((D(p['theoretical_edge']) for p in self.positions), D('0'))

    def consider(self, quote: Quote, *, min_profit: Decimal,
                 fraction_per_market: Decimal) -> str:
        if quote.theoretical_edge < min_profit:
            return 'below_min_profit'
        if any(p['market_id'] == quote.market_id for p in self.positions):
            return 'already_simulated'
        if quote.assumed_total_cost > self.initial_cash * fraction_per_market:
            return 'market_budget_limit'
        if quote.assumed_total_cost > self.free_cash:
            return 'insufficient_paper_cash'
        self.positions.append({
            'timestamp_utc': datetime.now(timezone.utc).isoformat(),
            'market_id': quote.market_id, 'question': quote.question,
            'shares_each_side': str(quote.shares),
            'hypothetical_cost': str(quote.assumed_total_cost),
            'hypothetical_redemption': str(quote.settlement_payout),
            'theoretical_edge': str(quote.theoretical_edge),
            'disclaimer': 'Assumes both legs fill exactly at the sampled order book; NOT realized P&L.'
        })
        return 'paper_entry_added'

    def as_dict(self):
        return {
            'schema_version': 1, 'created_utc': self.created_utc,
            'initial_cash': str(self.initial_cash),
            'free_cash': str(self.free_cash), 'committed': str(self.committed),
            'theoretical_locked_edge': str(self.theoretical_locked_edge),
            'realized_pnl': '0',  # no settlement model; never pretend edge is realized
            'positions': self.positions,
            'paper_only': True,
        }

    @classmethod
    def load(cls, path: Path, *, initial_cash: Decimal):
        if not path.exists():
            return cls(initial_cash)
        data = json.loads(path.read_text(encoding='utf-8'))
        if data.get('schema_version') != 1 or data.get('paper_only') is not True:
            raise ValueError('unrecognized paper ledger file')
        portfolio = cls(D(data['initial_cash']), data.get('positions'),
                        created_utc=data.get('created_utc'))
        if initial_cash != portfolio.initial_cash:
            raise ValueError('Paper ledger already exists with a different starting balance. '
                             'Use a different output directory to start another simulation.')
        if portfolio.free_cash < 0:
            raise ValueError('paper ledger overspent')
        return portfolio

    def save(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.as_dict(), indent=2), encoding='utf-8')
        temp.replace(path)
