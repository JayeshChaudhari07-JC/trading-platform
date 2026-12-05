# JAYU Terminal — frontend

Static, no-build frontend for the existing FastAPI backend. ES modules + hand-written CSS;
no npm, no bundler, no CDN dependency. Served by `frontend/dev_server.py` during development.

```bash
python frontend/dev_server.py --port 3000
# open http://localhost:3000
```

`dev_server.py` is a development-only static server: it has no authentication and returns
`503` for `/api/*` so the UI falls back to its labelled demo fixtures instead of pretending
an API exists.

## Structure

```
frontend/
├── index.html            app shell (single HTML entry point)
├── styles/
│   ├── tokens.css        colour, type, spacing, radius tokens
│   ├── base.css          reset, typography, utilities
│   ├── components.css    buttons, cards, tables, forms, states
│   └── pages.css         public site, auth, workspace and dashboard layouts
└── js/
    ├── main.js           boot: shell selection + router start
    ├── routes.js         route table (public, auth, workspace, admin)
    ├── shell.js          public header/footer, app sidebar, drawer, topbar
    ├── ui.js             shared presentational components
    ├── lib/
    │   ├── router.js     history-API router with params and SPA fallback
    │   ├── api.js        API client + list of endpoints that do NOT exist
    │   ├── data.js       live-or-demo loader; labels every data source
    │   ├── charts.js     SVG line/area/bar/donut/candle/level charts
    │   ├── format.js     INR, percentage, IST date/time, risk-reward
    │   ├── dom.js        element/icon helpers
    │   └── demo.js       illustrative fixtures (never shown unlabelled)
    └── pages/
        ├── public/       home, features, indicators, signals, strategies,
        │                 scanner, pricing, brokers, about, contact, faq,
        │                 legal, auth
        └── app/          overview, signals, trading, research, modules
```

## Backend contract actually used

Only endpoints that exist in `app/api/*.py` are called.

| Method | Path | Used by |
|---|---|---|
| POST | `/api/auth/login` | login form (password only) |
| POST | `/api/auth/logout` | sign-out |
| GET | `/api/signals/` | overview, live signals, signal detail |
| GET | `/api/signals/history?limit=` | signal detail history |
| GET | `/api/signals/market-status` | overview market status |
| GET | `/api/signals/diagnostics` | diagnostics, scanner, signal detail |
| GET | `/api/prices/` | watchlist, universe snapshot |
| GET | `/api/portfolio/` | overview, positions, portfolio |
| GET | `/api/portfolio/history?limit=` | history, analytics, portfolio |
| GET | `/api/shadow-ledger/?limit=` | available, not surfaced in a dedicated page yet |
| GET | `/api/backtest/runs?limit=` | backtesting list |
| GET | `/api/backtest/runs/{id}` | backtesting detail |

Write endpoints (`POST /api/signals/scan-now`, `POST /api/portfolio/positions/*`) are
deliberately **not** wired in this stage: the close endpoint currently accepts a
client-supplied `exit_price`, which must be fixed server-side first.

## Endpoints that do not exist (documented, not faked)

| Proposed | Why it is needed |
|---|---|
| `GET /api/auth/me` | Session identity instead of probing a protected endpoint. |
| `POST /api/auth/register` | No user table, no per-user portfolio. |
| `POST /api/auth/forgot-password` | No email delivery or token store. |
| `GET /api/market/candles/{symbol}` | Candles live only in the price cache; no chart API. |
| `GET /api/indicators/{symbol}` | Indicators are computed inside the scan, not exposed. |
| `GET /api/watchlist` | The universe is static server config (`app/config.py`). |
| `GET /api/strategies` | Strategies are code (six rules), not a catalogue. |
| `GET /api/analytics/performance` | No daily equity series is stored. |
| `GET /api/notifications` | Notification module not implemented. |

The same list is exported as `UNAVAILABLE_ENDPOINTS` in `js/lib/api.js`.

## Data-source labelling

Every value-bearing surface renders one of:

- `LIVE API` — returned by the backend in this session.
- `DEMO DATA` — illustrative fixture (visible amber tag plus a page-level banner).
- `Not connected` — the request failed and no fixture is being shown.

No demo value is ever labelled as live, and no missing endpoint is simulated.
