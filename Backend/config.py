"""Application configuration."""
import os
from dotenv import load_dotenv

load_dotenv()


def _positive_int_env(name: str, default: int) -> int:
    """Read a positive integer; fall back to the default if unset or invalid."""
    raw = os.environ.get(name, '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:
        print(f"[CONFIG] {name} must be a positive integer - using {default}")
        return default
    return value


class Config:
    """Base configuration."""

    # API Keys
    TWITTER_BEARER_TOKEN = os.environ.get('TWITTER_BEARER_TOKEN', '')
    BIRDEYE_API_KEY = os.environ.get('BIRDEYE_API_KEY', '').strip()
    SOLANATRACKER_API_KEY = os.environ.get('SOLANATRACKER_API_KEY', '')
    HELIUS_API_KEY = os.environ.get("HELIUS_API_KEY", "")
    HELIUS_WEBHOOK_SECRET = os.environ.get("HELIUS_WEBHOOK_SECRET", "")

    # Telegram
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    # Secret token echoed back by Telegram in the X-Telegram-Bot-Api-Secret-Token
    # header — the webhook handler fails closed if this is unset.
    TELEGRAM_SECRET_TOKEN = os.environ.get("TELEGRAM_SECRET_TOKEN", "")
    # Public URL Telegram posts updates to. Used by scripts/setup_telegram_webhook.py
    # to register the webhook (setWebhook). Falls back to the known prod endpoint.
    TELEGRAM_WEBHOOK_URL = os.environ.get(
        "TELEGRAM_WEBHOOK_URL",
        "https://sifter-kys.duckdns.org/api/telegram/webhook",
    )
    TELEGRAM_OPERATOR_CHAT_IDS = [
        int(x.strip())
        for x in os.environ.get("TELEGRAM_OPERATOR_CHAT_IDS", "").split(",")
        if x.strip().isdigit()
    ]
    TELEGRAM_OPERATOR_USER_IDS = [
        int(x.strip())
        for x in os.environ.get("TELEGRAM_OPERATOR_USER_IDS", "").split(",")
        if x.strip().isdigit()
    ]
    WALLET_ENCRYPTION_SECRET = os.environ.get("WALLET_ENCRYPTION_SECRET", "")
    # Bot username (no @ prefix) for deep links, e.g. SifterTradingBot
    BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", os.environ.get("BOT_USERNAME", ""))
    MAGIC_LINK_BASE_URL = os.environ.get("MAGIC_LINK_BASE_URL", "")
    # Web dashboard URL for bot Welcome/Login/Register buttons (empty = hidden)
    DASHBOARD_URL = os.environ.get("DASHBOARD_URL", os.environ.get("FRONTEND_URL", ""))

    # Bot trade execution mode: safe_noop | paper | devnet | live
    # Defaults to safe_noop so the full UI/flows can be exercised with zero funds.
    # Real Jupiter execution + platform fees are only reachable in devnet/live.
    BOT_EXECUTION_MODE = os.environ.get("BOT_EXECUTION_MODE", "safe_noop")

    # Platform trading fee — wired but NOT applied until execution mode is devnet/live
    # AND fee_config.enabled is true. 100 bps = 1%.
    PLATFORM_FEE_BPS = int(os.environ.get("PLATFORM_FEE_BPS", "100"))
    TREASURY_WALLET_ADDRESS = os.environ.get("TREASURY_WALLET_ADDRESS", "")
    TREASURY_TOKEN_ACCOUNT = os.environ.get("TREASURY_TOKEN_ACCOUNT", "")

    # Solana on-chain execution endpoints.
    # Jupiter aggregator API (mainnet-only routing; devnet has near-zero liquidity).
    JUPITER_BASE_URL = os.environ.get("JUPITER_BASE_URL", "https://quote-api.jup.ag")
    # RPC endpoint: devnet for testing, mainnet-beta for production.
    SOLANA_RPC_URL = os.environ.get("SOLANA_RPC_URL", "https://api.devnet.solana.com")
    # Network label used by the execution router to pick devnet vs live behavior.
    SOLANA_NETWORK = os.environ.get("SOLANA_NETWORK", "devnet")  # devnet | mainnet-beta

    @classmethod
    def is_live_execution_ready(cls) -> bool:
        """True only when every prerequisite for real on-chain swaps is set."""
        return bool(
            cls.SOLANA_RPC_URL
            and cls.JUPITER_BASE_URL
            and cls.WALLET_ENCRYPTION_SECRET
            and cls.BOT_EXECUTION_MODE in ("devnet", "live")
        )

    # Rate limiting
    RATELIMIT_STORAGE_URI = os.environ.get("REDIS_URL", "redis://localhost:6379")
    RATELIMIT_STRATEGY = "fixed-window"
    RATELIMIT_DEFAULT = ["10000 per day", "1000 per hour"]  # ✅ Much higher

    # Analysis rate limits
    ANALYZE_RATE_LIMIT_HOUR = "5 per hour"
    ANALYZE_RATE_LIMIT_DAY = "20 per day"

    # Cost caps for one POST /api/analyze request. A full request at the
    # defaults is 3 tokens x (2 pumps x 5 searches + 1 user lookup) = 33
    # TwitterAPI.io calls, leaving 7 for retries under the ceiling.
    ANALYZE_MAX_TOKENS = _positive_int_env('ANALYZE_MAX_TOKENS', 3)
    ANALYZE_MAX_RALLIES_PER_TOKEN = _positive_int_env('ANALYZE_MAX_RALLIES_PER_TOKEN', 2)
    ANALYZE_MAX_TWITTER_CALLS = _positive_int_env('ANALYZE_MAX_TWITTER_CALLS', 40)
    # After this long no new token or Twitter call is started
    ANALYZE_TIME_BUDGET_SECONDS = _positive_int_env('ANALYZE_TIME_BUDGET_SECONDS', 45)

    # Watchlist rate limits
    WATCHLIST_WRITE_LIMIT = "1000 per hour"
    WATCHLIST_READ_LIMIT = "60 per hour"

    # Supabase Configuration
    SUPABASE_URL = os.environ.get('SUPABASE_URL', '')
    SUPABASE_SERVICE_KEY = os.environ.get('SUPABASE_SERVICE_KEY', '')

    # ClickHouse Analytics
    CLICKHOUSE_HOST = os.environ.get('CLICKHOUSE_HOST', 'localhost')
    CLICKHOUSE_PORT = int(os.environ.get('CLICKHOUSE_PORT', 8443))
    CLICKHOUSE_USER = os.environ.get('CLICKHOUSE_USER', 'default')
    CLICKHOUSE_PASSWORD = os.environ.get('CLICKHOUSE_PASSWORD', '')
    CLICKHOUSE_DATABASE = os.environ.get('CLICKHOUSE_DATABASE', 'sifter-kys')

    # Email (Resend)
    RESEND_API_KEY = os.environ.get('RESEND_API_KEY', '')
    FROM_EMAIL = os.environ.get('FROM_EMAIL', 'alerts@sifter.app')
    ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', '')

    # SMTP fallback
    SMTP_HOST = os.environ.get("SMTP_HOST", "")
    SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
    SMTP_USERNAME = os.environ.get("SMTP_USERNAME", "")
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM_EMAIL = os.environ.get("SMTP_FROM_EMAIL", "")
    PAPER_TRADER_EMAIL_TO = os.environ.get("PAPER_TRADER_EMAIL_TO", "")

    # Worker mode flag — set to true on Celery worker processes
    WORKER_MODE = os.environ.get('WORKER_MODE', 'false').lower() == 'true'

    @classmethod
    def is_clickhouse_configured(cls) -> bool:
        """Check if ClickHouse is properly configured."""
        return bool(cls.CLICKHOUSE_HOST and cls.CLICKHOUSE_PASSWORD)

    @classmethod
    def is_live_execution_enabled(cls) -> bool:
        """True only when the bot is configured to submit real on-chain swaps."""
        return cls.BOT_EXECUTION_MODE == "live"

    @classmethod
    def is_supabase_configured(cls) -> bool:
        """Check if Supabase is properly configured."""
        return bool(cls.SUPABASE_URL and cls.SUPABASE_SERVICE_KEY)

    @classmethod
    def is_twitter_configured(cls) -> bool:
        """Check if Twitter API is properly configured."""
        return bool(cls.TWITTER_BEARER_TOKEN) and cls.TWITTER_BEARER_TOKEN != 'your_twitter_token_here'

    @classmethod
    def is_birdeye_configured(cls) -> bool:
        """Check if Birdeye API is properly configured."""
        return bool(cls.BIRDEYE_API_KEY)

    @classmethod
    def is_solanatracker_configured(cls) -> bool:
        """Check if SolanaTracker API is properly configured."""
        return bool(cls.SOLANATRACKER_API_KEY)
