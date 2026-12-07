"""
Gemini calls with per-model pacing and fallback.

Free-tier quotas are per model (requests per minute and per day), so each kind
of work gets an ordered list of models (config.SCORING_MODELS and
config.TAILOR_MODELS). For each call:

  1. Use the first model in the list that isn't on hold and has room in its
     per-minute budget. A burst of scoring therefore spreads across models
     instead of tripping one model's limit.
  2. On 429 the model is put on hold: until the next daily reset (midnight
     Pacific) if the daily quota is used up, otherwise for the retry delay
     Google suggests. The call moves straight on to the next model.
  3. On 503 (overloaded) the same model is retried once after a short pause,
     then the next model is tried.
  4. If every model is on hold, wait when the wait is short (the per-minute
     limit); otherwise raise GeminiQuotaExceeded with a readable message.

State is shared across threads: scheduled searches run their own event loop
in a scheduler thread, alongside uvicorn's.
"""
import asyncio
import datetime
import functools
import logging
import re
import threading
import time
from collections import deque
from typing import Deque, Dict, List, Optional

from config import GEMINI_RPM

logger = logging.getLogger(__name__)

_WINDOW = 60.0           # seconds, for per-minute budgets
_MAX_WAIT = 90.0         # longest we'll sleep waiting for a model to free up
_MINUTE_HOLD = 30.0      # hold after a per-minute 429 when Google gives no delay
_OVERLOAD_PAUSE = 3.0    # pause before retrying a 503 on the same model
_MAX_TOTAL = 240.0       # give up on one call after this long

_lock = threading.Lock()
_recent: Dict[str, Deque[float]] = {}      # model -> start times within _WINDOW
_hold_until: Dict[str, float] = {}         # model -> monotonic time it may be used again


class GeminiQuotaExceeded(RuntimeError):
    """Every model in the list is out of quota for now."""


def _rpm(model: str) -> int:
    return GEMINI_RPM.get(model, GEMINI_RPM.get("*", 5))


def _seconds_until_daily_reset() -> float:
    """Gemini daily quotas reset at midnight Pacific time."""
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo("America/Los_Angeles"))
        tomorrow = (now + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
        return (tomorrow - now).total_seconds()
    except Exception:
        return 3600.0


def _is_daily_quota(msg: str) -> bool:
    return "PerDay" in msg or "per day" in msg.lower()


def _suggested_delay(msg: str) -> Optional[float]:
    m = re.search(r"retry in ([\d.]+)\s*s", msg, re.IGNORECASE) or re.search(r"retryDelay['\"]?:\s*['\"]?([\d.]+)s", msg)
    return float(m.group(1)) if m else None


def _status(exc: Exception) -> Optional[int]:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    msg = str(exc)
    for c in (429, 503):
        if str(c) in msg:
            return c
    return None


def _reserve(models: List[str]) -> tuple[Optional[str], float]:
    """Claim a request slot on the first usable model.

    Returns (model, 0) on success, or (None, seconds until something frees up).
    """
    now = time.monotonic()
    soonest = float("inf")
    with _lock:
        for model in models:
            held = _hold_until.get(model, 0.0) - now
            if held > 0:
                soonest = min(soonest, held)
                continue
            window = _recent.setdefault(model, deque())
            while window and now - window[0] >= _WINDOW:
                window.popleft()
            if len(window) < _rpm(model):
                window.append(now)
                return model, 0.0
            soonest = min(soonest, _WINDOW - (now - window[0]))
    return None, soonest


def _hold(model: str, seconds: float) -> None:
    with _lock:
        _hold_until[model] = max(_hold_until.get(model, 0.0), time.monotonic() + seconds)


async def generate(client, models: List[str], **kwargs):
    """Run client.models.generate_content(model=..., **kwargs) with fallback.

    `client` is a google.genai Client; kwargs (contents, config) are passed
    through. Returns the SDK response.
    """
    if not models:
        raise ValueError("No Gemini models configured")

    loop = asyncio.get_running_loop()
    tried_overloaded: set = set()
    last_error: Optional[Exception] = None
    deadline = time.monotonic() + _MAX_TOTAL

    while True:
        if time.monotonic() > deadline:
            if last_error:
                raise last_error
            raise GeminiQuotaExceeded("AI service is busy. Please try again later.")
        model, wait = _reserve(models)
        if model is None:
            if wait > _MAX_WAIT or time.monotonic() + wait > deadline:
                raise GeminiQuotaExceeded(
                    "AI usage limit reached for now. Please try again later."
                ) from last_error
            logger.info("[gemini] all models busy, waiting %.1fs", wait)
            await asyncio.sleep(max(wait, 0.5))
            continue

        try:
            fn = functools.partial(client.models.generate_content, model=model, **kwargs)
            return await loop.run_in_executor(None, fn)
        except Exception as exc:
            status = _status(exc)
            msg = str(exc)
            last_error = exc
            if status == 429:
                if _is_daily_quota(msg):
                    hold = _seconds_until_daily_reset()
                    logger.warning("[gemini] %s daily quota used up, holding %.0f min", model, hold / 60)
                else:
                    hold = _suggested_delay(msg) or _MINUTE_HOLD
                    logger.warning("[gemini] %s per-minute limit hit, holding %.0fs", model, hold)
                _hold(model, hold)
                continue
            if status == 503:
                if model in tried_overloaded:
                    _hold(model, _MINUTE_HOLD)
                    logger.warning("[gemini] %s still overloaded, moving on", model)
                else:
                    tried_overloaded.add(model)
                    logger.warning("[gemini] %s overloaded, retrying in %.0fs", model, _OVERLOAD_PAUSE)
                    await asyncio.sleep(_OVERLOAD_PAUSE)
                continue
            raise


def status() -> List[dict]:
    """Snapshot for the admin page: which models are on hold and recent use."""
    now = time.monotonic()
    with _lock:
        names = sorted(set(_recent) | set(_hold_until))
        return [
            {
                "model": m,
                "requests_last_minute": sum(1 for t in _recent.get(m, ()) if now - t < _WINDOW),
                "rpm_limit": _rpm(m),
                "on_hold_seconds": max(0, int(_hold_until.get(m, 0.0) - now)),
            }
            for m in names
        ]


def _reset_for_tests() -> None:
    with _lock:
        _recent.clear()
        _hold_until.clear()
