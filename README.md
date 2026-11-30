# Polymarket Arbitrage Scanner (PolyArb Research v0.2)

**A read-only YES/NO order-book scanner with depth-aware pricing, strict validation, an offline synthetic demo, snapshot replay, a hypothetical paper ledger, and a self-contained HTML dashboard.**

This project does **not** place orders, log in, connect wallets, sign transactions, authenticate to a trading account, withdraw funds, or route around region restrictions. It has no live-trading capability. The only live API calls are **GET `/markets`** and **POST `/books`**, where POST is an officially documented **read-only batch order-book query**, NOT an order submission. Public international-market data does not imply that trading on that venue is permitted in your country. Use only data services and products available to you under applicable terms.

## Project status

Early-stage independent research software for learning about binary-market pricing, liquidity and reproducible analysis. The original test suite contains 45 automated tests. Sample outputs use fictional market data; no external adoption or realized returns are claimed.

## 1. Install (Mac / Windows / Linux, Python 3.10+)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Windows PowerShell: activate with `.venv\Scripts\Activate.ps1` instead of `source ...`.

## 2. Test on fictional markets first (no internet)

```bash
python -m unittest discover -s tests -v
python scanner.py --mode demo --paper --save-snapshot
```

Open **`results/dashboard.html`** in any browser. The offline demo intentionally contains a profitable theoretical edge, a nonprofitable book, an insufficient-liquidity book and a closed market. The candidate, profit and paper portfolio in this mode are entirely **fictional**.

## 3. Scan current public market data (read-only, requires internet)

```bash
python scanner.py --mode live --markets 100 --shares 10 --save-snapshot
```

The live command only scans; it does not create fictional paper positions unless `--paper` is included. Example including virtual capital limits:

```bash
python scanner.py --mode live --markets 100 --shares 10 --paper \
    --paper-cash 500 --max-market-fraction 0.10 --fee-rate 0.07 --buffer 0.01
```

**Do not interpret any theoretical opportunity as guaranteed executable profit.**

## 4. Replay an earlier captured batch

```bash
python scanner.py --mode replay --input results/snapshot.json --out-dir replay_results
```

The capture includes its original timestamp, so old books aren't mistakenly characterized as current. A replay is not a full historical backtest; it is a deterministic re-analysis of one saved snapshot.

## 5. Continuous research (stops after explicit number of cycles)

```bash
python scanner.py --mode live --markets 100 --cycles 5 --interval 60 --paper
```

The command scans five times and then exits. The `paper_portfolio.json` in the output directory persists across runs, and the same market cannot generate duplicate virtual positions. Each cycle updates the latest dashboard and CSV. For archival full historical time series, add an append-only collector in a future iteration; this version only preserves the *latest* snapshot if `--save-snapshot`.

## What appears in `results/`

- **`dashboard.html`** — opens without a web server; candidate table, diagnostics, optional paper ledger.
- **`opportunities.csv`** — filtered positive theoretical complement opportunities.
- **`report.json`** — machine-readable latest scan, skipped-market reasons and API failures.
- **`paper_portfolio.json`** — only with `--paper`; *hypothetical* full-pair assumptions, no fill verification.
- **`snapshot.json`** — only with `--save-snapshot`; captured public market objects and order books for exact replay.

## Methodology

A conventional binary market resolves such that one YES share plus one NO share pay a combined **$1** (subject to settlement mechanics and extraordinary event-specific contingencies). This model sums available ask liquidity across depth levels, separately for both sides, and uses exact-decimal arithmetic rather than floats for pricing:

```
Premium = sum(yes_fill_price * yes_fill_qty) + sum(no_fill_price * no_fill_qty)
Fee estimate = sum_over_both_legs(qty_at_level * fee_rate * price * (1-price))
Execution buffer = Premium * buffer_rate
Theoretical settlement edge = shares_bought_on_each_side - Premium - Fee_estimate - Execution_buffer
```

The **default 0.07 coefficient** is a configurable conservative estimate for typical categories according to the documentation checked October 19, 2026; it is **not** a verified quote of the specific market's actual fee rate. Distinct markets and regions can differ. No reward, funding expense, gas cost, spread-change penalty, cancellation impact, or netting effects are incorporated except through the configurable buffer. Verify venue-specific rates before considering any actual trading.

Snapshots require both tokens to match Gamma market IDs and condition IDs (if provided). Both book timestamps must be present; books older than 60 seconds, farther than 10 seconds apart, or suspiciously in the future are rejected by default. The batch endpoint returns both books in one HTTP request, but **is not an atomic quote or executable fill**.

Risk protections:
- Read-only allowlisted API endpoints; no key, wallet or trading code.
- Retry with backoff on transient API failures; delay before each request.
- Validate binary token mapping, book ownership, active/orderable market flags, minimum order sizes, price/size integrity, timestamp freshness and maximum skew.
- Skip insufficient depth, missing books, and stale books; never invent execution fills from missing data.
- Paper portfolio disallows duplicate hypothetical market positions, enforces starting virtual cash and a configurable per-market allocation limit.
- The paper ledger reports **realized P&L = $0** because nothing actually trades or settles. Its theoretical edge **is not investment return**.

### Important limitations

1. **No live end-to-end API connectivity test was possible in the ChatGPT execution environment** if that environment cannot resolve external sites. Unit/integration tests use controlled fixtures, not authenticated exchange connections.
2. **No true simulated fills**: paper entries assume both legs could fill at the displayed quantities; in reality they could disappear, move, race the order book, or partially execute. Therefore paper performance is optimistic and not an actual historical strategy backtest.
3. **Not an execution-ready trading bot**: no keys, order placement, order confirmation, settlement, wallets, compliance verification, or kill switches are implemented because no real-money execution is supported.
4. A one-snapshot positive edge does not imply a durable trading advantage. Test over time, quantify how often spreads persist and obtain venue permissions before considering live funds.
5. Synthetic examples are illustrative and are *not* evidence that current profitable opportunities exist.
6. This is general software research, not legal, financial, or investment advice.

## Original public API references

- Gamma markets: https://docs.polymarket.com/api-reference/markets/list-markets
- Read-only batch order books: https://docs.polymarket.com/api-reference/market-data/get-order-books-request-body
- Trading fee formula: https://docs.polymarket.com/trading/fees
- Geographic restrictions: https://docs.polymarket.com/api-reference/geoblock

## Contributing

Bug reports, documentation improvements and test fixtures are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

MIT. See [LICENSE](LICENSE). Not affiliated with Polymarket.
