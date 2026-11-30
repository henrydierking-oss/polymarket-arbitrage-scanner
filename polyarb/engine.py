"""Scan/replay orchestrator: strict market, depth, timestamp and fee checks."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .core import Quote, D, freshness, get_pair, price_pair, utc_now_secs, valid_market
from .api import DataAPIError


@dataclass
class ScanResult:
    quotes: list[Quote] = field(default_factory=list)
    evaluated: int = 0
    discovered: int = 0
    reasons: Counter = field(default_factory=Counter)
    books_fetched: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def opportunities(self) -> list[Quote]:
        return [q for q in self.quotes if q.theoretical_edge > D('0')]


def analyze(markets: list[dict], books_by_id: dict[str, dict], *,
            shares: Decimal, fee_rate: Decimal, buffer_rate: Decimal,
            max_age: Decimal, max_skew: Decimal,
            captured_at: Decimal | None = None) -> ScanResult:
    if captured_at is None:
        captured_at = utc_now_secs()
    res = ScanResult(discovered=len(markets), books_fetched=len(books_by_id))
    seen: set[tuple[str, str]] = set()
    for m in markets:
        if not valid_market(m):
            res.reasons['ineligible_market'] += 1
            continue
        toks = get_pair(m)
        if toks in seen:
            res.reasons['duplicate_pair'] += 1
            continue
        seen.add(toks)
        y, n = books_by_id.get(toks[0]), books_by_id.get(toks[1])
        if y is None or n is None:
            res.reasons['missing_book'] += 1
            continue
        # Freshness and book-pair timestamp skew guard against stale false edges.
        age_reason = freshness(y, n, captured_at=captured_at, max_age_secs=max_age,
                               max_skew_secs=max_skew)
        if age_reason != 'ok':
            res.reasons[age_reason] += 1
            continue
        res.evaluated += 1
        quote, reason = price_pair(m, y, n, shares=shares, fee_rate=fee_rate,
                                   buffer_rate=buffer_rate)
        if quote is None:
            res.reasons[reason] += 1
            continue
        res.quotes.append(quote)
        if quote.theoretical_edge <= D('0'):
            res.reasons['nonpositive_edge'] += 1
    res.quotes.sort(key=lambda q: q.theoretical_edge, reverse=True)
    return res


def scan_live(client, *, count: int, shares: Decimal, fee_rate: Decimal,
              buffer_rate: Decimal, max_age: Decimal, max_skew: Decimal,
              on_chunk=None) -> tuple[ScanResult, dict]:
    markets = client.markets(count)
    candidates = []
    seen = set()
    for m in markets:
        if valid_market(m):
            tok = get_pair(m)
            if tok not in seen:
                candidates.append(m)
                seen.add(tok)
    result_books: dict[str, dict] = {}
    errors = []
    # Single HTTP call for both legs. Batches at most 50 pairs = 100 tokens.
    for i in range(0, len(candidates), 50):
        group = candidates[i:i+50]
        ids = [token for m in group for token in get_pair(m)]
        try:
            result_books.update(client.books(ids))
        except DataAPIError as err:
            errors.append(str(err))
        if on_chunk:
            on_chunk(min(i+50, len(candidates)), len(candidates))
    result = analyze(markets, result_books, shares=shares, fee_rate=fee_rate,
                     buffer_rate=buffer_rate, max_age=max_age, max_skew=max_skew)
    result.errors = errors
    capture = {'captured_at': str(utc_now_secs()), 'markets': markets,
               'books': list(result_books.values()), 'partial_errors': errors,
               'source': 'live_public_api'}
    return result, capture


def analyze_capture(capture: dict, *, shares: Decimal, fee_rate: Decimal,
                    buffer_rate: Decimal, max_age: Decimal,
                    max_skew: Decimal) -> ScanResult:
    markets = capture.get('markets')
    books = capture.get('books')
    if not isinstance(markets, list) or not isinstance(books, list):
        raise ValueError('Replay needs markets[] and books[]')
    bookmap = {b.get('asset_id'): b for b in books if isinstance(b, dict)
               and isinstance(b.get('asset_id'), str)}
    at = D(str(capture.get('captured_at', utc_now_secs())))
    return analyze(markets, bookmap, shares=shares, fee_rate=fee_rate,
                   buffer_rate=buffer_rate, max_age=max_age,
                   max_skew=max_skew, captured_at=at)
