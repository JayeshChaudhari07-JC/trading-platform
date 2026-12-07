from fastapi import APIRouter
from app.api import auth, signals, prices, portfolio, backtest, shadow_ledger, analytics, market, indicators, watchlist, strategies, alerts, admin

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(signals.router)
api_router.include_router(prices.router)
api_router.include_router(portfolio.router)
api_router.include_router(shadow_ledger.router)
api_router.include_router(backtest.router)
api_router.include_router(analytics.router)
api_router.include_router(market.router)
api_router.include_router(indicators.router)
api_router.include_router(watchlist.router)
api_router.include_router(strategies.router)
api_router.include_router(alerts.router)
