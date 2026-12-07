"""
Adzuna job search API client with in-memory caching and daily call tracking.

Why Adzuna instead of scraping Indeed/Glassdoor/ZipRecruiter directly?
  Those sites block datacenter/cloud IPs. Adzuna has official data partnerships
  with major job boards (including Indeed Publisher API access) and exposes that
  data via a clean REST API that works from any IP.

Caching strategy:
  - Results cached for 6 hours by (keywords, location, country) key.
  - Always fetches 50 results (API max) regardless of results_wanted so the
    cache serves multiple users with similar queries from one API call.
  - Tracking links are resolved to real posting URLs only for the jobs a
    search returns, in parallel (see _with_real_urls).
  - Daily call counter hard-caps at 240/day (leaves 10 buffer on the 250 free
    tier). Once the cap is hit the scraper returns [] gracefully.
"""
import logging
import os
import time
import datetime
from concurrent.futures import ThreadPoolExecutor, wait
from typing import Dict, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

# ── Adzuna country codes ──────────────────────────────────────────────────────
_COUNTRY_CODE = {
    "usa":         "us",
    "us":          "us",
    "uk":          "gb",
    "gb":          "gb",
    "canada":      "ca",
    "ca":          "ca",
    "australia":   "au",
    "au":          "au",
    "india":       "in",
    "in":          "in",
    "germany":     "de",
    "de":          "de",
    "france":      "fr",
    "fr":          "fr",
    "netherlands": "nl",
    "nl":          "nl",
    "singapore":   "sg",
    "sg":          "sg",
    "new zealand": "nz",
    "nz":          "nz",
    "brazil":      "br",
    "br":          "br",
    "austria":     "at",
    "at":          "at",
    "belgium":     "be",
    "be":          "be",
    "switzerland": "ch",
    "ch":          "ch",
    "south africa":"za",
    "za":          "za",
    "poland":      "pl",
    "pl":          "pl",
    "italy":       "it",
    "it":          "it",
    "spain":       "es",
    "es":          "es",
}

_BASE_URL = "https://api.adzuna.com/v1/api/jobs"
_CACHE_TTL = 6 * 3600          # 6 hours
_MAX_DAILY_CALLS = 240          # hard cap (free tier = 250)
_RESULTS_PER_CALL = 50          # always fetch max so cache serves more users

# ── In-memory cache ───────────────────────────────────────────────────────────
# (keywords, location, country_code) → (results, fetched_at_epoch)
_cache: Dict[Tuple[str, str, str], Tuple[List[dict], float]] = {}

# ── Daily call counter ────────────────────────────────────────────────────────
_daily: Dict[str, int] = {}     # {"2026-04-24": 12}


def _today() -> str:
    return datetime.date.today().isoformat()


def _calls_today() -> int:
    return _daily.get(_today(), 0)


def _increment_calls():
    today = _today()
    _daily[today] = _daily.get(today, 0) + 1
    # Drop old dates so the dict doesn't grow forever
    for d in list(_daily):
        if d != today:
            del _daily[d]


def _cache_key(keywords: str, location: str, country_code: str) -> Tuple[str, str, str]:
    return (keywords.lower().strip(), location.lower().strip(), country_code)


def _get_cached(key: Tuple) -> Optional[List[dict]]:
    entry = _cache.get(key)
    if entry:
        results, ts = entry
        if time.time() - ts < _CACHE_TTL:
            logger.info("[adzuna] Cache hit for %s", key)
            return results
        del _cache[key]
    return None


def _set_cache(key: Tuple, results: List[dict]):
    _cache[key] = (results, time.time())


def _detect_platform(url: str) -> str:
    """Infer the real job board from the resolved URL."""
    u = url.lower()
    if "indeed.com"       in u: return "indeed"
    if "linkedin.com"     in u: return "linkedin"
    if "glassdoor.com"    in u: return "glassdoor"
    if "ziprecruiter.com" in u: return "ziprecruiter"
    if "monster.com"      in u: return "monster"
    if "reed.co.uk"       in u: return "reed"
    if "totaljobs.com"    in u: return "totaljobs"
    if "jobsite.co.uk"    in u: return "jobsite"
    if "seek.com.au"      in u: return "seek"
    if "seek.co.nz"       in u: return "seek"
    if "careerone.com.au" in u: return "careerone"
    if "naukri.com"       in u: return "naukri"
    if "shine.com"        in u: return "shine"
    if "stepstone.de"     in u: return "stepstone"
    if "xing.com"         in u: return "xing"
    return "job board"


_RESOLVE_WORKERS = 10           # parallel HEAD requests
_RESOLVE_TIMEOUT = 5            # seconds per link
_RESOLVE_BUDGET = 20            # seconds for the whole batch
_MAX_RESOLVED = 5000

# Adzuna redirect URL -> (real posting URL, platform). Survives cache refreshes,
# so a job seen in an earlier search is never resolved twice.
_resolved: Dict[str, Tuple[str, str]] = {}


def _resolve_url(client: httpx.Client, redirect_url: str) -> Tuple[str, str]:
    """
    Follow Adzuna's tracking redirect to get the real job posting URL.
    Returns (resolved_url, platform_name), or the redirect itself on failure.
    """
    try:
        resp = client.head(redirect_url)
        final_url = str(resp.url)
        return final_url, _detect_platform(final_url)
    except Exception:
        return redirect_url, "job board"


def _with_real_urls(jobs: List[dict]) -> List[dict]:
    """
    Return copies of `jobs` with Adzuna redirect URLs replaced by the real
    posting URL. Only the jobs actually returned are resolved, in parallel and
    within _RESOLVE_BUDGET seconds; anything slower keeps the redirect URL,
    which still works when clicked.
    """
    out = [dict(j) for j in jobs]
    pending = [j for j in out if j["url"] and j["url"] not in _resolved]

    if pending:
        if len(_resolved) > _MAX_RESOLVED:
            _resolved.clear()
        client = httpx.Client(follow_redirects=True, timeout=_RESOLVE_TIMEOUT)
        pool = ThreadPoolExecutor(max_workers=_RESOLVE_WORKERS)
        try:
            futures = {pool.submit(_resolve_url, client, j["url"]): j["url"] for j in pending}
            done, not_done = wait(futures, timeout=_RESOLVE_BUDGET)
            for fut in done:
                redirect = futures[fut]
                real_url, platform = fut.result()
                if real_url != redirect:   # remember successes only; retry failures next time
                    _resolved[redirect] = (real_url, platform)
            if not_done:
                logger.info("[adzuna] %d links not resolved in time, keeping redirects", len(not_done))
        finally:
            # Don't wait for stragglers; closing the client makes them fail fast
            # (handled in _resolve_url) and their results are ignored.
            pool.shutdown(wait=False, cancel_futures=True)
            client.close()

    for job in out:
        hit = _resolved.get(job["url"])
        if hit:
            job["url"], job["platform"] = hit
    return out


def _fetch_from_api(
    keywords: str,
    location: str,
    country_code: str,
    hours_old: int,
) -> List[dict]:
    """Make one API call to Adzuna. Caller is responsible for cache + counter."""
    app_id  = os.environ.get("ADZUNA_APP_ID", "")
    app_key = os.environ.get("ADZUNA_APP_KEY", "")
    if not app_id or not app_key:
        logger.error("[adzuna] ADZUNA_APP_ID / ADZUNA_APP_KEY not set in environment")
        return []

    max_days = max(1, min(hours_old // 24, 30))
    is_remote = location.strip().lower() in ("remote", "")

    params: dict = {
        "app_id":           app_id,
        "app_key":          app_key,
        "results_per_page": _RESULTS_PER_CALL,
        "what":             keywords,
        "sort_by":          "date",
        "max_days_old":     max_days,
        "content-type":     "application/json",
    }
    if is_remote:
        # Adzuna has no remote filter, and "where" is a place name: where=remote
        # matches nothing. Require the word "remote" in the posting instead.
        params["what_or"] = "remote"
    elif location.strip():
        params["where"] = location.strip()

    url = f"{_BASE_URL}/{country_code}/search/1"

    try:
        _increment_calls()
        logger.info(
            "[adzuna] API call #%d today → %s (%s, %s)",
            _calls_today(), url, keywords, location,
        )
        resp = httpx.get(url, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()
    except httpx.HTTPStatusError as exc:
        logger.warning("[adzuna] HTTP error: %s", exc)
        return []
    except Exception as exc:
        logger.warning("[adzuna] Request failed: %s", exc)
        return []

    jobs: List[dict] = []
    for item in data.get("results", []):
        company    = item.get("company", {})
        loc        = item.get("location", {})
        salary_min = item.get("salary_min") or ""
        salary_max = item.get("salary_max") or ""
        redirect   = item.get("redirect_url") or ""

        jobs.append({
            "title":       (item.get("title") or "").strip(),
            "company":     (company.get("display_name") or "").strip() if isinstance(company, dict) else "",
            "location":    (loc.get("display_name") or location).strip() if isinstance(loc, dict) else location,
            "url":         redirect,   # resolved later, only for jobs we return
            "description": (item.get("description") or "No description available").strip(),
            "platform":    "job board",
            "date_posted": item.get("created", ""),
            "salary_min":  str(salary_min) if salary_min else "",
            "salary_max":  str(salary_max) if salary_max else "",
            "job_type":    item.get("contract_time") or item.get("contract_type") or "",
        })

    logger.info("[adzuna] Got %d jobs from API", len(jobs))
    return jobs


def scrape_adzuna(
    keywords: str,
    location: str = "remote",
    results_wanted: int = 10,
    hours_old: int = 72,
    country: str = "usa",
) -> List[dict]:
    """
    Search Adzuna with caching and daily call cap.
    Returns up to results_wanted jobs (sliced from a cached 50-result batch).
    """
    country_code = _COUNTRY_CODE.get(country.lower().strip(), "us")
    key = _cache_key(keywords, location, country_code)

    # 1. Try cache first
    cached = _get_cached(key)
    if cached is not None:
        return _with_real_urls(cached[:results_wanted])

    # 2. Check daily cap before making an API call
    if _calls_today() >= _MAX_DAILY_CALLS:
        logger.warning(
            "[adzuna] Daily cap reached (%d/%d) — skipping API call",
            _calls_today(), _MAX_DAILY_CALLS,
        )
        return []

    # 3. Fetch from API, cache full 50-result batch
    results = _fetch_from_api(keywords, location, country_code, hours_old)
    if results:
        _set_cache(key, results)

    if _calls_today() >= 200:
        logger.warning("[adzuna] Approaching daily limit: %d/250 calls used", _calls_today())

    return _with_real_urls(results[:results_wanted])
