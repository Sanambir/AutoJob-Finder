import os
import json
from dotenv import load_dotenv

load_dotenv()

# AI Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL   = os.getenv("GEMINI_MODEL", "gemini-3-flash-preview")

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
