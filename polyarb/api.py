"""Public data API client. Only market discovery and read-only order-book queries.

Note: POST /books is a read-only batch QUERY, not an order-placement endpoint.
"""
from __future__ import annotations

import time
from typing import Any

import requests

GAMMA_URL = 'https://gamma-api.polymarket.com/markets'
BOOKS_URL = 'https://clob.polymarket.com/books'
RETRYABLE = {429, 500, 502, 503, 504}


class DataAPIError(RuntimeError):
    pass


class PublicClient:
    def __init__(self, *, timeout=12, delay=0.25, retries=2, session=None, sleeper=None):
        self.session = session or requests.Session()
        self.session.headers.update({'User-Agent': 'PolyArbPaperResearch/0.2 (no trading)'})
        self.timeout = timeout
        self.delay = delay
        self.retries = retries
        self.sleeper = sleeper or time.sleep

    def _request(self, method: str, url: str, **kwargs) -> Any:
        if (method, url) not in {('GET', GAMMA_URL), ('POST', BOOKS_URL)}:
            raise DataAPIError('only public market discovery and read-only batch books endpoints are allowed')
        for attempt in range(self.retries + 1):
            try:
                # Deliberate rate-limiting on EVERY request, including failures.
                self.sleeper(self.delay)
                if method == 'GET':
                    resp = self.session.get(url, timeout=self.timeout, **kwargs)
                elif method == 'POST' and url == BOOKS_URL:
                    # One narrowly allowlisted read-only batch endpoint.
                    resp = self.session.post(url, timeout=self.timeout, **kwargs)
                else:
                    raise ValueError('unsupported request')
                if resp.status_code in RETRYABLE and attempt < self.retries:
                    ra = resp.headers.get('Retry-After', '')
                    try:
                        wait = max(0.1, min(15.0, float(ra)))
                    except ValueError:
                        wait = 0.7 * (2 ** attempt)
                    self.sleeper(wait)
                    continue
                resp.raise_for_status()
                return resp.json()
            except (requests.RequestException, ValueError) as err:
                if attempt == self.retries:
                    raise DataAPIError(f'{method} {url}: {type(err).__name__}: {err}') from err
                self.sleeper(0.7 * (2 ** attempt))
        raise DataAPIError(f'{method} {url}: exhausted retries')

    def markets(self, limit: int) -> list[dict]:
        out = []
        for offset in range(0, limit, 100):
            page = self._request('GET', GAMMA_URL, params={
                'limit': min(100, limit - offset), 'offset': offset,
                'active': 'true', 'closed': 'false',
                'order': 'volumeNum', 'ascending': 'false',
            })
            if not isinstance(page, list):
                raise DataAPIError('Gamma returned non-list markets')
            out.extend(x for x in page if isinstance(x, dict))
            if len(page) < min(100, limit - offset):
                break
        return out

    def books(self, token_ids: list[str]) -> dict[str, dict]:
        if not token_ids or len(token_ids) > 100:
            raise ValueError('request between 1 and 100 tokens')
        payload = [{'token_id': tid} for tid in token_ids]
        data = self._request('POST', BOOKS_URL, json=payload)
        if not isinstance(data, list):
            raise DataAPIError('CLOB returned non-list books')
        result: dict[str, dict] = {}
        for book in data:
            if isinstance(book, dict):
                aid = book.get('asset_id')
                if isinstance(aid, str) and aid in token_ids:
                    # Reject ambiguous duplicate book responses.
                    if aid in result:
                        raise DataAPIError('duplicate token in CLOB book response')
                    result[aid] = book
        return result
