"""Central settings for the single-service deployment."""
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalize_database_url(v: str) -> str:
    """Normalize a database URL for SQLAlchemy's asyncpg driver.

    - ``postgres://`` / ``postgresql://`` -> ``postgresql+asyncpg://``
    - asyncpg-incompatible query params (``sslmode``, ``channel_binding``)
      are stripped; ``sslmode`` is translated via ``_database_connect_args``.
    - SQLite and already-asyncpg URLs are returned unchanged (apart from
      param stripping for asyncpg URLs).
    """
    if v.startswith("postgres://"):
        v = v.replace("postgres://", "postgresql+asyncpg://", 1)
    elif v.startswith("postgresql://") and "+asyncpg" not in v:
        v = v.replace("postgresql://", "postgresql+asyncpg://", 1)

    if "+asyncpg" in v:
        parsed = urlparse(v)
        params = [
            (k, val)
            for k, val in parse_qsl(parsed.query)
            if k.lower() not in ("sslmode", "channel_binding")
        ]
        v = urlunparse(
            (parsed.scheme, parsed.netloc, parsed.path, parsed.params, urlencode(params), parsed.fragment)
        )
    return v


def _database_connect_args(v: str) -> dict:
    """Derive asyncpg connect_args from a (possibly raw) database URL."""
    if "+asyncpg" not in v and not v.startswith(("postgres://", "postgresql://")):
        return {}
    parsed = urlparse(v)
    query = dict(parse_qsl(parsed.query))
    sslmode = query.get("sslmode")
    if sslmode is None:
        return {}
    mode = sslmode.lower()
    if mode == "disable":
        return {"ssl": False}
    if mode in ("require", "verify-ca", "verify-full"):
        return {"ssl": mode}
    return {"ssl": True}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    DATABASE_URL: str
    # asyncpg connection arguments derived from DATABASE_URL (e.g. ssl settings
    # translated from a managed provider's sslmode query parameter). Empty for
    # SQLite and standard PostgreSQL URLs that need no extra arguments.
    DATABASE_CONNECT_ARGS: dict = {}
    ENVIRONMENT: str = "production"
    # Legacy single-user verifier. Retained so an existing deployment's env
    # keeps loading; it is no longer used for sign-in once accounts exist.
    AUTH_PASSWORD_HASH: str | None = None
    AUTH_SESSION_SECRET: str | None = None

    # Public origin used to build password-reset links.
    APP_BASE_URL: str | None = None

    # Optional SMTP delivery for password resets. With no SMTP_HOST the token
    # is created but never emailed; operators can issue a link locally.
    SMTP_HOST: str | None = None
    SMTP_PORT: int = 587
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: str | None = None
    SMTP_USE_TLS: bool = True
    MAIL_FROM: str = "no-reply@jayu.local"

    # Broker integration clients. Absent values keep broker linking BLOCKED:
    # a catalogue entry is never treated as a connection.
    BROKER_OAUTH_CLIENT_ID: str | None = None
    BROKER_OAUTH_CLIENT_SECRET: str | None = None
    BROKER_OAUTH_REDIRECT_URI: str | None = None

    # Payout provider. Without it, approved withdrawals stop at 'approved';
    # no code path records a real payout.
    PAYOUT_PROVIDER: str | None = None
    PAYOUT_API_KEY: str | None = None

    # Push provider (interface only; in-app notifications never need it).
    PUSH_PROVIDER: str | None = None
    PUSH_API_KEY: str | None = None
    PUSH_ENDPOINT: str | None = None

    # Broker trade webhooks. Signatures older than this are rejected.
    BROKER_WEBHOOK_MAX_SKEW_SECONDS: int = 300

    # Payout provider adapter (generic HTTP). Both must be set for settlement.
    PAYOUT_API_URL: str | None = None
    PAYOUT_MAX_RETRIES: int = 3
    PAYOUT_RETRY_BACKOFF_SECONDS: int = 300

    # Notification delivery attempts before a channel is marked failed.
    NOTIFICATION_DISPATCH_MAX_ATTEMPTS: int = 3

    # Audit archives are written here (gitignored). Never served statically.
    AUDIT_ARCHIVE_DIR: str = "backups/audit-archives"

    @model_validator(mode="before")
    @classmethod
    def _prepare_database(cls, data):
        """Normalize DATABASE_URL for asyncpg and split out connection args.

        Managed providers such as Neon hand out URLs containing query params
        that asyncpg does not understand (``sslmode``, ``channel_binding``).
        We strip those from the URL and translate ``sslmode=require`` into
        ``connect_args={"ssl": "require"}`` so the existing SQLAlchemy async
        engine keeps working unchanged. SQLite and ordinary PostgreSQL URLs
        are left untouched.
        """
        if isinstance(data, dict):
            raw = data.get("DATABASE_URL")
            if isinstance(raw, str):
                data["DATABASE_URL"] = _normalize_database_url(raw)
                data["DATABASE_CONNECT_ARGS"] = _database_connect_args(raw)
        return data

    SCAN_INTERVAL_MINUTES: int = 5
    DEFAULT_VIRTUAL_CAPITAL: float = 500_000.0

    # Shared secret for the external cron scanner trigger
    # (POST /api/cron/scan, header X-Cron-Secret). When unset, the endpoint
    # returns 404 and the in-process scheduler is the only trigger.
    SCAN_CRON_SECRET: str | None = None

    @model_validator(mode="after")
    def _validate_scan_interval(self):
        # CronTrigger's minute field only accepts 1..59 for */N steps.
        # Clamp out-of-range values to the default instead of crashing at
        # startup; the scheduler also guards against this.
        if not isinstance(self.SCAN_INTERVAL_MINUTES, int) or not (1 <= self.SCAN_INTERVAL_MINUTES <= 59):
            self.SCAN_INTERVAL_MINUTES = 5
        return self

    # Stage B paper-position entry controls (configurable defaults).
    RISK_PER_TRADE_PCT: float = 0.01
    MAX_POSITION_PCT_OF_CAPITAL: float = 0.25
    MIN_RISK_REWARD: float = 1.0
    MAX_QUOTE_AGE_SECONDS: int = 300
    MAX_ENTRY_PRICE_DEVIATION_PCT: float = 0.02

    # Paper-trading market-close controls. Slippage is applied only when
    # EXIT_SLIPPAGE_BPS is greater than zero; a zero value means the fetched
    # market price is used unchanged. MAX_MARKET_PRICE_AGE_SECONDS rejects
    # stale prices so a close cannot be recorded against an old quote.
    EXIT_SLIPPAGE_BPS: float = 0.0
    MAX_MARKET_PRICE_AGE_SECONDS: int = 1800

    # Curated liquid NSE F&O universe (~115 symbols), organized by sector.
    #
    # HONESTY NOTE: NSE reviews F&O eligibility quarterly (stocks are added
    # and removed based on volume/market-cap criteria), and this list was
    # curated from public F&O reference sources as of August 2026 — it is
    # NOT a live pull from NSE's official circular. A wrong or delisted
    # ticker here fails *silently* (that symbol's fetch just errors out and
    # gets skipped — nothing breaks, you just quietly get fewer symbols
    # scanned than you think). Two things mitigate this:
    #   1. `scripts/validate_watchlist.py` — run it locally against a real
    #      network connection to check every symbol actually resolves on
    #      Yahoo Finance before you deploy, and to catch NSE's next quarterly
    #      review before it silently shrinks your scan coverage.
    #   2. The app logs a startup warning (see main.py) listing any symbol
    #      that failed to fetch on the first scan after deploy.
    # For the authoritative, always-current list, NSE publishes it directly:
    # https://www.nseindia.com/products-services/equity-derivatives-list-underlyings
    STOCK_WATCHLIST: list[str] = [
        # Banking & Financials
        "HDFCBANK.NS", "ICICIBANK.NS", "SBIN.NS", "AXISBANK.NS", "KOTAKBANK.NS",
        "INDUSINDBK.NS", "BANKBARODA.NS", "PNB.NS", "FEDERALBNK.NS", "IDFCFIRSTB.NS",
        "AUBANK.NS", "BANDHANBNK.NS", "BAJFINANCE.NS", "BAJAJFINSV.NS", "SHRIRAMFIN.NS",
        "CHOLAFIN.NS", "MUTHOOTFIN.NS", "LICHSGFIN.NS", "PFC.NS", "RECLTD.NS",
        "SBILIFE.NS", "HDFCLIFE.NS", "ICICIGI.NS", "ICICIPRULI.NS", "SBICARD.NS",
        "HDFCAMC.NS", "ANGELONE.NS", "CDSL.NS", "BSE.NS", "PAYTM.NS",

        # IT & Technology
        "TCS.NS", "INFY.NS", "HCLTECH.NS", "WIPRO.NS", "TECHM.NS",
        "LTTS.NS", "PERSISTENT.NS", "COFORGE.NS", "MPHASIS.NS", "OFSS.NS",

        # Energy, Oil & Gas, Power
        "RELIANCE.NS", "ONGC.NS", "IOC.NS", "BPCL.NS", "GAIL.NS",
        "NTPC.NS", "POWERGRID.NS", "TATAPOWER.NS", "ADANIPOWER.NS", "ADANIENSOL.NS",
        "JSWENERGY.NS", "COALINDIA.NS", "PETRONET.NS",

        # Metals & Mining
        "TATASTEEL.NS", "JSWSTEEL.NS", "HINDALCO.NS", "VEDL.NS", "HINDZINC.NS",
        "SAIL.NS", "NMDC.NS", "NATIONALUM.NS", "JINDALSTEL.NS",

        # Autos & Auto Ancillaries
        "MARUTI.NS", "TMCV.NS", "M&M.NS", "BAJAJ-AUTO.NS", "EICHERMOT.NS",
        "TVSMOTOR.NS", "HEROMOTOCO.NS", "ASHOKLEY.NS", "BOSCHLTD.NS", "MOTHERSON.NS",
        "BALKRISIND.NS", "APOLLOTYRE.NS", "EXIDEIND.NS",

        # FMCG & Consumer
        "HINDUNILVR.NS", "ITC.NS", "NESTLEIND.NS", "BRITANNIA.NS", "DABUR.NS",
        "MARICO.NS", "TATACONSUM.NS", "GODREJCP.NS", "VBL.NS", "UNITDSPR.NS",
        "COLPAL.NS", "PGHH.NS",

        # Pharma & Healthcare
        "SUNPHARMA.NS", "DIVISLAB.NS", "CIPLA.NS", "DRREDDY.NS", "TORNTPHARM.NS",
        "ZYDUSLIFE.NS", "AUROPHARMA.NS", "LUPIN.NS", "ALKEM.NS", "BIOCON.NS",
        "APOLLOHOSP.NS", "MAXHEALTH.NS", "LAURUSLABS.NS", "IPCALAB.NS",

        # Cement, Building Materials & Industrials
        "ULTRACEMCO.NS", "GRASIM.NS", "SHREECEM.NS", "AMBUJACEM.NS", "ACC.NS",
        "LT.NS", "SIEMENS.NS", "ABB.NS", "CUMMINSIND.NS", "HAVELLS.NS",
        "VOLTAS.NS", "POLYCAB.NS", "BEL.NS", "HAL.NS", "BHARATFORG.NS",

        # Telecom, Retail & Consumer Internet
        "BHARTIARTL.NS", "ADANIENT.NS", "ADANIPORTS.NS", "DMART.NS", "TITAN.NS",
        "TRENT.NS", "ASIANPAINT.NS", "PIDILITIND.NS", "NAUKRI.NS", "ETERNAL.NS",
        "DLF.NS", "INDIGO.NS", "IRCTC.NS",

        # Chemicals & Agri
        "UPL.NS", "SRF.NS", "PIIND.NS", "DEEPAKNTR.NS", "AARTIIND.NS",
        "TATACHEM.NS",
    ]

    # Liquid intraday-tradeable NSE ETFs, scanned alongside stocks
    ETF_WATCHLIST: list[str] = [
        "NIFTYBEES.NS", "BANKBEES.NS", "GOLDBEES.NS", "JUNIORBEES.NS", "ITBEES.NS",
    ]

    NIFTY_INDEX_SYMBOL: str = "^NSEI"

    @property
    def full_watchlist(self) -> list[str]:
        return self.STOCK_WATCHLIST + self.ETF_WATCHLIST


settings = Settings()
