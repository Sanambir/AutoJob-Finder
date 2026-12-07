import os
import json
from dotenv import load_dotenv

load_dotenv()

# AI Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")


def _model_list(name: str, default: list) -> list:
    models = [m.strip() for m in os.getenv(name, "").split(",") if m.strip()]
    return models or default


# Ordered fallback lists; each model has its own free-tier quota (see
# services/gemini_client.py). Scoring is the high-volume path, so it uses the
# Flash Lite models (15 req/min, 500 req/day each on the free tier).
# Cover letters and interview prep only run on demand, so they use the
# stronger Flash models (5 req/min, 20 req/day each).
SCORING_MODELS = _model_list("SCORING_MODELS", ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"])
TAILOR_MODELS  = _model_list("TAILOR_MODELS", ["gemini-3-flash-preview", "gemini-3.8-flash", "gemini-3.6-flash"])


def _rpm_table(raw: str) -> dict:
    table = {"gemini-3.5-flash-lite": 15, "gemini-3.1-flash-lite": 15, "*": 5}
    for item in raw.split(","):
        if "=" in item:
            model, _, value = item.partition("=")
            try:
                table[model.strip()] = int(value)
            except ValueError:
                pass
    return table


# Requests-per-minute budget per model ("*" = any other model). Override with
# e.g. GEMINI_RPM="gemini-3-flash-preview=1000,*=1000" after enabling billing.
GEMINI_RPM = _rpm_table(os.getenv("GEMINI_RPM", ""))

# Auth
# The JWT signing key must be set explicitly. Falling back to a known string
# would let anyone forge session tokens, so refuse to start instead.
_PLACEHOLDER_SECRETS = {
    "change-me-in-production-please",
    "change_this_to_a_long_random_string_at_least_32_characters",
    "a_long_random_secret_string_at_least_32_chars",
}
SECRET_KEY = os.getenv("SECRET_KEY", "")
if len(SECRET_KEY) < 32 or SECRET_KEY in _PLACEHOLDER_SECRETS:
    raise RuntimeError(
        "SECRET_KEY must be set to a random string of at least 32 characters. "
        "Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
    )
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10080"))  # 7 days

# Default match threshold for new users
MATCH_THRESHOLD = int(os.getenv("MATCH_THRESHOLD", "75"))

# SMTP Configuration
SMTP_HOST       = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT       = int(os.getenv("SMTP_PORT", "587"))
SMTP_EMAIL      = os.getenv("SMTP_EMAIL", "")
SMTP_PASSWORD   = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM_EMAIL = os.getenv("SMTP_FROM_EMAIL", SMTP_EMAIL)

# Job Search Defaults
DEFAULT_LOCATION     = os.getenv("DEFAULT_LOCATION", "Remote")
DEFAULT_RESULTS_EACH = int(os.getenv("DEFAULT_RESULTS_EACH", "10"))  # per platform

# App settings
FRONTEND_URL  = os.getenv("FRONTEND_URL", "http://localhost:5173")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"  # set True behind HTTPS
ADMIN_EMAIL   = os.getenv("ADMIN_EMAIL", "")   # promoted to admin on startup once verified

# ── Persistent config (survives restarts) ─────────────────────────────────────
# Stored next to the SQLite file so it lands on the same Docker volume
# (/app/data in production) instead of the container's ephemeral filesystem.
_DATA_DIR    = os.path.dirname(os.path.abspath(os.getenv("DB_PATH", "./workfinderx.db")))
_CONFIG_FILE = os.path.join(_DATA_DIR, ".config_state.json")


def _load_persisted_config() -> dict:
    """Load config from the JSON state file if it exists."""
    try:
        with open(_CONFIG_FILE, "r") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_config() -> None:
    """Persist the current app_config to disk."""
    try:
        with open(_CONFIG_FILE, "w") as f:
            json.dump(app_config, f)
    except Exception:
        pass  # Never crash the app over a config save failure


# In-memory config store — initialised from disk, then env default
_persisted = _load_persisted_config()
app_config = {
    "match_threshold": _persisted.get("match_threshold", MATCH_THRESHOLD),
    # Site-wide banner: {"message": "...", "color": "info|warning|success|error"} or None
    "banner": _persisted.get("banner", None),
}
