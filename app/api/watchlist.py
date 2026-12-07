"""Per-account watchlists.

The pre-multi-user deployment had one global watchlist with a unique symbol.
Rows created then have ``user_id IS NULL`` and are preserved as unassigned
legacy data; they are never returned here. Two accounts may now watch the same
symbol.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import get_current_user
from app.core.auth import AuthUser
from app.db.session import get_db
from app.models.watchlist import WatchlistItem
from app.schemas.watchlist import WatchlistItemOut, WatchlistAddRequest, WatchlistReorderRequest, SymbolSearchResult
from app.services.market_data import get_quote

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


def _provider_error(symbol: str, error: str | None) -> str:
    """Short, actionable message instead of the raw provider exception.

    Yahoo's client errors embed the full request URL and a multi-line trace;
    none of that belongs in a form validation message.
    """
    text = (error or "").lower()
    if "404" in text or "not found" in text:
        return (
            f"Could not resolve '{symbol}'. Use the Yahoo/NSE ticker with its "
            "exchange suffix, for example RELIANCE.NS."
        )
    if "429" in text or "too many requests" in text:
        return "The quote provider is rate-limiting requests right now. Try again in a minute."
    return f"Could not fetch a quote for '{symbol}'. Try again shortly."


async def _resolve_symbol(symbol: str) -> tuple[str | None, str | None]:
    """Resolve a user-entered ticker to a provider symbol.

    Bare Indian tickers (``RELIANCE``) are not valid Yahoo Finance symbols;
    the provider answers 404. Retry once with the NSE ``.NS`` suffix so the
    common case works without forcing users to know the provider's format.
    """
    q = await get_quote(symbol)
    if q.last_price is not None:
        return symbol, None
    if "." not in symbol and not symbol.startswith("^"):
        candidate = f"{symbol}.NS"
        q = await get_quote(candidate)
        if q.last_price is not None:
            return candidate, None
        return None, _provider_error(candidate, q.error)
    return None, _provider_error(symbol, q.error)


@router.get("/", response_model=list[WatchlistItemOut])
async def list_watchlist(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    result = await db.execute(
        select(WatchlistItem)
        .where(WatchlistItem.user_id == user.id)
        .order_by(WatchlistItem.sort_order, WatchlistItem.id)
    )
    return result.scalars().all()


@router.post("/", response_model=WatchlistItemOut)
async def add_to_watchlist(
    payload: WatchlistAddRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    symbol = payload.symbol.strip().upper()
    if not symbol:
        raise HTTPException(400, "Symbol required")
    # validate symbol via provider, accepting bare NSE tickers
    symbol, error = await _resolve_symbol(symbol)
    if error:
        raise HTTPException(400, error)
    existing = await db.execute(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(409, "Symbol already in watchlist")
    # next sort order
    max_order = await db.execute(
        select(WatchlistItem.sort_order)
        .where(WatchlistItem.user_id == user.id)
        .order_by(WatchlistItem.sort_order.desc())
        .limit(1)
    )
    mo = max_order.scalar() or 0
    item = WatchlistItem(user_id=user.id, symbol=symbol, notes=payload.notes, sort_order=mo + 1)
    db.add(item)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Symbol already in watchlist") from None
    await db.refresh(item)
    return item


@router.delete("/{symbol}")
async def remove_from_watchlist(
    symbol: str,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    symbol = symbol.strip().upper()
    result = await db.execute(
        select(WatchlistItem).where(
            WatchlistItem.user_id == user.id, WatchlistItem.symbol == symbol
        )
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(404, "Not in watchlist")
    await db.delete(item)
    await db.commit()
    return {"removed": symbol}


@router.post("/reorder")
async def reorder_watchlist(
    payload: WatchlistReorderRequest,
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    for idx, sym in enumerate(payload.ordered_symbols):
        result = await db.execute(
            select(WatchlistItem).where(
                WatchlistItem.user_id == user.id,
                WatchlistItem.symbol == sym.strip().upper(),
            )
        )
        item = result.scalar_one_or_none()
        if item is not None:
            item.sort_order = idx
    await db.commit()
    return {"reordered": len(payload.ordered_symbols)}


@router.get("/search", response_model=SymbolSearchResult)
async def search_symbol(symbol: str, _user: AuthUser = Depends(get_current_user)):
    requested = symbol.strip().upper()
    resolved, error = await _resolve_symbol(requested)
    if error:
        return SymbolSearchResult(symbol=requested, valid=False, message=error)
    return SymbolSearchResult(symbol=resolved, valid=True, message="OK")


@router.get("/quotes")
async def watchlist_quotes(
    db: AsyncSession = Depends(get_db),
    user: AuthUser = Depends(get_current_user),
):
    result = await db.execute(
        select(WatchlistItem)
        .where(WatchlistItem.user_id == user.id)
        .order_by(WatchlistItem.sort_order, WatchlistItem.id)
    )
    items = result.scalars().all()
    out = []
    for it in items:
        q = await get_quote(it.symbol)
        out.append({
            "symbol": it.symbol,
            "sort_order": it.sort_order,
            "notes": it.notes,
            "quote": {
                "last_price": q.last_price,
                "change_pct": q.change_pct,
                "volume": q.volume,
                "timestamp": q.timestamp,
                "source": q.source,
                "is_stale": q.is_stale,
                "error": q.error,
            },
        })
    return {"items": out}
