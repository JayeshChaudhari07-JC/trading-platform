"""
Async market data via direct Yahoo Finance chart-query parsing — same
approach for stocks, ETFs, and the Nifty index. Fully concurrent across
the whole watchlist using a single shared httpx.AsyncClient.

NOTE: unofficial endpoint. Fine for paper trading; swap for a licensed
broker API (Kite Connect / Upstox / Fyers) before any real-money features.
"""
import asyncio
import time
from typing import Any

import httpx

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NSESignalPlatform/1.0)"}

# Retry policy for transient provider failures (429 / 5xx / network).
_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECONDS = 0.5
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}


async def _fetch_one(client: httpx.AsyncClient, symbol: str, interval: str, rng: str) -> dict[str, Any]:
    last_error: str | None = None
    for attempt in range(_MAX_ATTEMPTS):
        try:
            resp = await client.get(
                YAHOO_CHART_URL.format(symbol=symbol),
                params={"interval": interval, "range": rng},
                headers=HEADERS,
                timeout=10.0,
            )
            if resp.status_code in _RETRYABLE_STATUS:
                last_error = f"HTTP {resp.status_code}"
                # Respect Retry-After when present, otherwise exponential backoff.
                retry_after = resp.headers.get("Retry-After")
                try:
                    delay = float(retry_after) if retry_after is not None else _BACKOFF_BASE_SECONDS * (2 ** attempt)
                except ValueError:
                    delay = _BACKOFF_BASE_SECONDS * (2 ** attempt)
                delay = min(delay, 5.0)
                await asyncio.sleep(delay)
                continue
            resp.raise_for_status()
            result = resp.json()["chart"]["result"][0]
            return {"symbol": symbol, "raw": result, "error": None}
        except httpx.HTTPStatusError as exc:
            last_error = str(exc)
            status = exc.response.status_code if exc.response is not None else 0
            if status in _RETRYABLE_STATUS and attempt < _MAX_ATTEMPTS - 1:
                await asyncio.sleep(_BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            break
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            last_error = str(exc)
            if attempt < _MAX_ATTEMPTS - 1:
                await asyncio.sleep(_BACKOFF_BASE_SECONDS * (2 ** attempt))
                continue
            break
        except Exception as exc:  # noqa: BLE001
            return {"symbol": symbol, "raw": None, "error": str(exc)}
    return {"symbol": symbol, "raw": None, "error": last_error or "provider request failed"}


async def fetch_all(symbols: list[str], interval: str = "15m", rng: str = "5d") -> list[dict]:
    async with httpx.AsyncClient() as client:
        tasks = [_fetch_one(client, sym, interval, rng) for sym in symbols]
        return await asyncio.gather(*tasks)


async def fetch_index(symbol: str, interval: str = "15m", rng: str = "5d") -> dict:
    async with httpx.AsyncClient() as client:
        return await _fetch_one(client, symbol, interval, rng)


async def fetch_full_scan_data(symbols: list[str], nifty_symbol: str) -> dict:
    """One concurrent batch: Nifty index + all symbols' 15m candles.
    (v3 engine is 15m-only — no 1h fetch here anymore; that was dead weight
    the earlier MTF-trend rule needed but the current rule set doesn't.)
    """
    async with httpx.AsyncClient() as client:
        nifty_task = _fetch_one(client, nifty_symbol, "15m", "5d")
        s15_tasks = [_fetch_one(client, s, "15m", "5d") for s in symbols]
        results = await asyncio.gather(nifty_task, *s15_tasks)

    nifty_raw = results[0]
    s15_results = results[1:]

    return {
        "nifty": nifty_raw,
        "15m": {r["symbol"]: r for r in s15_results},
    }


async def fetch_5m_batch(symbols: list[str]) -> dict[str, dict]:
    """
    Phase 3: targeted 5-minute fetch for MTF confirmation. Deliberately
    NOT part of fetch_full_scan_data — scanner.py only calls this for the
    small subset of symbols that already pass 4+ of the 6 core 15m rules,
    not the full watchlist, to avoid roughly doubling request volume every
    scan for a diagnostic-only feature. rng="1d" since 5m data is high-
    resolution and recent-session context is all this needs.
    """
    if not symbols:
        return {}
    async with httpx.AsyncClient() as client:
        tasks = [_fetch_one(client, s, "5m", "1d") for s in symbols]
        return {r["symbol"]: r for r in await asyncio.gather(*tasks)}
