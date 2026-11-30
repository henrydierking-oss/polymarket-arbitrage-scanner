"""Pure, offline-testable complement pricing engine. No networking or orders."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

D = Decimal
ZERO = D('0')
ONE = D('1')


def dec(value: Any) -> Decimal | None:
    """Reject non-finite inputs and booleans instead of silently rounding them."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        value = D(str(value))
        return value if value.is_finite() else None
    except (ValueError, InvalidOperation, TypeError):
        return None


def decode_array(value: Any) -> list:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return []
    return value if isinstance(value, list) else []


def get_pair(market: dict) -> tuple[str, str] | None:
    outcomes = [str(x).lower().strip() for x in decode_array(market.get('outcomes'))]
    token_ids = decode_array(market.get('clobTokenIds'))
    if len(outcomes) != 2 or set(outcomes) != {'yes', 'no'} or len(token_ids) != 2:
        return None
    if any(not isinstance(x, str) or not x.strip() for x in token_ids):
        return None
    yes, no = str(token_ids[outcomes.index('yes')]), str(token_ids[outcomes.index('no')])
    return (yes, no) if yes != no else None


def valid_market(m: dict) -> bool:
    if not isinstance(m, dict):
        return False
    if m.get('active') is not True or m.get('closed') is True:
        return False
    if m.get('enableOrderBook') is not True or m.get('restricted') is True or m.get('archived') is True:
        return False
    if m.get('acceptingOrders') is False:
        return False
    return get_pair(m) is not None


def parse_levels(book: dict, side: str = 'asks') -> list[tuple[Decimal, Decimal]]:
    """Aggregate repeated price levels and sort asks cheapest first, bids highest first."""
    by_price: dict[Decimal, Decimal] = {}
    if not isinstance(book, dict) or not isinstance(book.get(side), list):
        return []
    for item in book[side]:
        if not isinstance(item, dict):
            continue
        p, q = dec(item.get('price')), dec(item.get('size'))
        if p is None or q is None or not (ZERO < p < ONE and q > ZERO):
            continue
        by_price[p] = by_price.get(p, ZERO) + q
    return sorted(by_price.items(), reverse=(side == 'bids'))


def timestamp_secs(value: Any) -> Decimal | None:
    d = dec(value)
    if d is None or d <= ZERO:
        return None
    if d > D('1000000000000000'):
        d /= D('1000000')  # microseconds
    elif d > D('100000000000'):
        d /= D('1000')  # milliseconds
    return d


def freshness(yes_book: dict, no_book: dict, *, captured_at: Decimal,
              max_age_secs: Decimal, max_skew_secs: Decimal) -> str:
    stamps = [timestamp_secs(x.get('timestamp')) for x in (yes_book, no_book)]
    # A missing timestamp cannot be safely characterized as a fresh snapshot.
    if any(v is None for v in stamps):
        return 'missing_timestamp'
    a, b = stamps
    if abs(a - b) > max_skew_secs:
        return 'book_timestamp_skew'
    if any(captured_at - stamp > max_age_secs for stamp in (a, b)):
        return 'stale_book'
    if any(stamp - captured_at > D('10') for stamp in (a, b)):
        return 'future_timestamp'
    return 'ok'


def levels_cost(levels: list[tuple[Decimal, Decimal]], qty: Decimal,
                fee_rate: Decimal) -> tuple[Decimal, Decimal, Decimal] | None:
    """Cost and taker fees for EXACT qty on this side, at every ask depth level."""
    if qty <= ZERO:
        return None
    left, cost, fees = qty, ZERO, ZERO
    for price, size in levels:
        if not (ZERO < price < ONE and size > ZERO):
            continue
        n = min(size, left)
        cost += price * n
        fees += n * fee_rate * price * (ONE - price)
        left -= n
        if left == ZERO:
            return cost, fees, cost / qty
    return None


@dataclass(frozen=True)
class Quote:
    market_id: str
    question: str
    url: str
    shares: Decimal
    yes_best_ask: Decimal
    no_best_ask: Decimal
    yes_avg_ask: Decimal
    no_avg_ask: Decimal
    premium_cost: Decimal
    assumed_fees: Decimal
    execution_buffer: Decimal
    assumed_total_cost: Decimal
    settlement_payout: Decimal
    theoretical_edge: Decimal
    roi_pct: Decimal
    fee_rate: Decimal
    condition_id: str

    def as_dict(self) -> dict[str, str]:
        output = {}
        for k, v in vars(self).items():
            output[k] = str(v) if isinstance(v, Decimal) else v
        return output


def price_pair(market: dict, y_book: dict, n_book: dict, *, shares: Decimal,
               fee_rate: Decimal, buffer_rate: Decimal) -> tuple[Quote | None, str]:
    if not valid_market(market):
        return None, 'ineligible_market'
    tokens = get_pair(market)
    if y_book.get('asset_id') != tokens[0] or n_book.get('asset_id') != tokens[1]:
        return None, 'token_mismatch'
    # If supplied, the book's market condition must match Gamma's condition.
    condition = str(market.get('conditionId') or '')
    if condition and any(b.get('market') and b['market'] != condition for b in (y_book, n_book)):
        return None, 'condition_mismatch'
    minimums = [dec(market.get('orderMinSize')) if market.get('orderMinSize') is not None else None]
    minimums += [dec(b.get('min_order_size')) if b.get('min_order_size') is not None else None for b in (y_book, n_book)]
    if any(x is not None and x > shares for x in minimums):
        return None, 'below_min_order_size'
    yl, nl = parse_levels(y_book), parse_levels(n_book)
    if not yl or not nl:
        return None, 'empty_asks'
    ycost = levels_cost(yl, shares, fee_rate)
    ncost = levels_cost(nl, shares, fee_rate)
    if ycost is None or ncost is None:
        return None, 'insufficient_depth'
    premium = ycost[0] + ncost[0]
    fee = ycost[1] + ncost[1]
    buffer = premium * buffer_rate
    total = premium + fee + buffer
    if total <= ZERO:
        return None, 'invalid_total'
    edge = shares - total
    event_slug = ''
    events = market.get('events') or []
    if isinstance(events, list) and events and isinstance(events[0], dict):
        event_slug = str(events[0].get('slug') or '')
    slug = event_slug or str(market.get('slug') or '')
    url = 'https://polymarket.com/event/' + slug if slug else ''
    quote = Quote(
        market_id=str(market.get('id') or condition or tokens[0]),
        question=str(market.get('question') or ''), url=url, shares=shares,
        yes_best_ask=yl[0][0], no_best_ask=nl[0][0],
        yes_avg_ask=ycost[2], no_avg_ask=ncost[2],
        premium_cost=premium, assumed_fees=fee, execution_buffer=buffer,
        assumed_total_cost=total, settlement_payout=shares, theoretical_edge=edge,
        roi_pct=(edge / total) * D('100'), fee_rate=fee_rate,
        condition_id=condition,
    )
    return quote, 'ok'


def utc_now_secs() -> Decimal:
    return D(str(datetime.now(timezone.utc).timestamp()))
