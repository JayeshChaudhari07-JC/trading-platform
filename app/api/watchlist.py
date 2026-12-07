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
    # validate symbol via provider
    q = await get_quote(symbol)
    if q.error and q.last_price is None:
        raise HTTPException(400, f"Symbol not resolvable: {q.error}")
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
    q = await get_quote(symbol.strip().upper())
    if q.last_price is None and q.error:
        return SymbolSearchResult(symbol=symbol.strip().upper(), valid=False, message=q.error)
    return SymbolSearchResult(symbol=symbol.strip().upper(), valid=True, message="OK")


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
