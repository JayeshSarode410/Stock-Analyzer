"""Central configuration. Values come from environment variables (or ai-engine/.env)."""
from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _load_dotenv() -> None:
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


class Settings:
    # Service
    INTERNAL_API_KEY = os.environ.get("INTERNAL_API_KEY", "dev-internal-key-change-me")
    PORT = int(os.environ.get("AI_ENGINE_PORT", "8010"))
    # production: refuse weak keys and hide the API documentation page
    PRODUCTION = os.environ.get("APP_ENV", "development").lower() == "production"

    # Persistence
    MONGODB_URI = os.environ.get("MONGODB_URI", "mongodb://127.0.0.1:27017")
    MONGODB_DB = os.environ.get("MONGODB_DB", "equity_intelligence")
    ATLAS_VECTOR_INDEX = os.environ.get("ATLAS_VECTOR_INDEX", "")  # set to use $vectorSearch on Atlas

    # Jobs: Celery is used when REDIS_URL is set and reachable; otherwise an in-process pool.
    REDIS_URL = os.environ.get("REDIS_URL", "")
    JOB_WORKERS = int(os.environ.get("JOB_WORKERS", "3"))

    # Data freshness
    CACHE_TTL_HOURS = _f("CACHE_TTL_HOURS", 12)
    # Top-5 picker at scale: stage 1 screens every ticker on fundamentals only (one Screener request each, cached
    # SCREEN_CACHE_HOURS), stage 2 runs the full analysis on the best DEEP_MULTIPLIER x shortlist-size candidates.
    SCREEN_CACHE_HOURS = _f("SCREEN_CACHE_HOURS", 24)
    RANK_MAX_TICKERS = int(os.environ.get("RANK_MAX_TICKERS", "1000"))
    RANK_WORKERS = int(os.environ.get("RANK_WORKERS", "6"))
    DEEP_MULTIPLIER = _f("DEEP_MULTIPLIER", 3)
    # large universes also send at least DEEP_FRACTION of the screened list (up to DEEP_MAX) to the full analysis,
    # so a stock that only looks average on statements alone still gets a fair full look
    DEEP_FRACTION = _f("DEEP_FRACTION", 0.08)
    DEEP_MAX = int(os.environ.get("DEEP_MAX", "60"))
    # quarterly earnings-call commentary + management "said vs did" check
    COMMENTARY_QUARTERS = int(os.environ.get("COMMENTARY_QUARTERS", "6"))
    COMMENTARY_IN_RANKING = os.environ.get("COMMENTARY_IN_RANKING", "1") not in ("0", "false", "False")
    SCRAPE_MIN_INTERVAL_SEC = _f("SCRAPE_MIN_INTERVAL_SEC", 1.5)  # polite per-host delay

    # SEC asks automated clients to identify themselves. Set your own app name + contact.
    SEC_USER_AGENT = os.environ.get("SEC_USER_AGENT", "StockAnalyzer personal-research-app")

    # Valuation defaults (overridable per analysis via assumption sets)
    RF_INDIA = _f("RISK_FREE_INDIA", 0.066)       # 10y G-sec
    RF_US = _f("RISK_FREE_US", 0.043)             # 10y UST (refreshed from FRED when reachable)
    ERP_MATURE = _f("ERP_MATURE", 0.0433)         # mature-market implied ERP
    CRP_INDIA = _f("CRP_INDIA", 0.0222)           # India country risk premium
    LONG_RUN_GROWTH_INDIA = _f("LONG_RUN_GROWTH_INDIA", 0.10)  # nominal GDP-ish
    LONG_RUN_GROWTH_US = _f("LONG_RUN_GROWTH_US", 0.045)
    TERMINAL_GROWTH_INDIA = _f("TERMINAL_GROWTH_INDIA", 0.055)
    TERMINAL_GROWTH_US = _f("TERMINAL_GROWTH_US", 0.03)

    # LLM (Claude). Leave ANTHROPIC_API_KEY unset to run fully deterministic.
    LLM_ENABLED = os.environ.get("LLM_ENABLED", "auto")  # auto | on | off
    LLM_MODEL = os.environ.get("LLM_MODEL", "claude-opus-5-5")
    LLM_EFFORT = os.environ.get("LLM_EFFORT", "medium")
    # Which AI powers the assistant, narratives and research chat: "ollama" (local, free), "anthropic" (Claude API,
    # needs ANTHROPIC_API_KEY + credit) or "auto" (Claude if a key is set, otherwise Ollama).
    AI_PROVIDER = os.environ.get("AI_PROVIDER", "auto").lower()
    OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
    OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "")  # empty = best installed model (tool-capable first)
    # Free key from ollama.com/settings/keys: lets Ask AI search the web and read pages (queries go to ollama.com)
    OLLAMA_API_KEY = os.environ.get("OLLAMA_API_KEY", "").strip()
    OLLAMA_NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX", "8192"))
    # Reasoning ("thinking") for models that support it, e.g. qwen3: on = better answers, off = faster.
    OLLAMA_THINK = os.environ.get("OLLAMA_THINK", "off").lower() in ("on", "1", "true", "yes")
    # Think only for the final answer after tool lookups (better reasoning over data, fast tool selection)
    OLLAMA_THINK_ON_ANSWER = os.environ.get("OLLAMA_THINK_ON_ANSWER", "on").lower() in ("on", "1", "true", "yes")
    # "Ask Claude" site assistant
    CHAT_MODEL = os.environ.get("CHAT_MODEL", LLM_MODEL)
    CHAT_EFFORT = os.environ.get("CHAT_EFFORT", "medium")
    CHAT_WEB_SEARCH = os.environ.get("CHAT_WEB_SEARCH", "on").lower() not in ("off", "0", "false", "no")

    # Embeddings: "hashing" (built-in, offline) or a sentence-transformers model id e.g. BAAI/bge-m3
    EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "hashing")

    # Uploads
    UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", DATA_DIR / "uploads"))
    MAX_UPLOAD_MB = _f("MAX_UPLOAD_MB", 25)

    MODEL_VERSION = "ei-1.0.0"


settings = Settings()
if settings.PRODUCTION and (len(settings.INTERNAL_API_KEY) < 32 or "change" in settings.INTERNAL_API_KEY.lower()):
    raise RuntimeError('INTERNAL_API_KEY is a default value or too short. Run "npm run secrets" in backend-node.')
settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
