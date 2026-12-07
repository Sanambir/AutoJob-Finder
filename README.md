# WorkfinderX

WorkfinderX finds jobs, scores each one against your resume with Google Gemini, and emails you a summary of the good matches. When you find a job you want, it writes a tailored cover letter, resume suggestions and interview prep on request.

Live at https://workfinderx.sanambir.com

## How it works

1. Upload your resume (PDF, DOCX or TXT) and run a search with keywords and a location. If you save a target job title in your profile, you can leave the keywords empty and it searches for that title.
2. WorkfinderX pulls jobs from LinkedIn and from Adzuna, which aggregates Indeed, Glassdoor, ZipRecruiter and other boards.
3. Gemini scores every job from 0 to 100 against your resume and lists the skills you're missing.
4. When scoring finishes you get one email listing every job at or above your match threshold. Turn this off with the "Email summary" switch.
5. Open any job to generate a cover letter (with resume suggestions) or interview prep. These are only made when you ask, so searches stay fast and cheap.

Searches can also run on a daily schedule.

## Features

- Job search across LinkedIn (via jobspy) and Adzuna, with duplicate removal
- AI match scores with reasoning and missing skills
- One summary email per search
- Cover letters, resume suggestions and interview prep on demand, with PDF download for cover letters
- Several resumes per account: one active resume for scoring, and any of them can be picked for a cover letter
- Feed with filters and bulk actions, saved jobs, and a drag-and-drop board (Discovered, Applied, Interview, Offer, Rejected)
- Application deadlines with email reminders
- Daily scheduled searches
- Analytics and an activity log
- Free and premium tiers (3 and 10 searches a day)
- Admin panel for users, jobs, system health, analytics and a site-wide banner
- Patch notes page at `/changelog`, with a one-time "What's new" bar in the app for big releases

## Security

- Sessions are JWTs in httpOnly cookies. Changing or resetting a password signs out every other session.
- Email verification is required before searching, scheduling or generating documents.
- Logins lock after repeated failures, and password reset codes stop working after 5 wrong attempts.
- Rate limits apply per visitor, using Cloudflare's `CF-Connecting-IP` header when present.
- Emails only go to the account's own address, and everything that came from users, job boards or the AI is escaped.
- Job boards only ever receive your keywords or saved job title as the search query, never text from your resume.
- The backend refuses to start without a random `SECRET_KEY` of at least 32 characters.

## Tech stack

| Layer | Technology |
|---|---|
| Backend | Python 3.11, FastAPI, SQLAlchemy, SQLite, APScheduler |
| Frontend | React 18, TypeScript, Vite, Tailwind CSS, TanStack Query, Zustand |
| AI | Google Gemini (Flash Lite models for scoring, Flash models for writing) |
| Jobs | jobspy (LinkedIn), Adzuna API |
| Email | Any SMTP provider (port 465 SSL or 587 STARTTLS) |
| Serving | nginx in the frontend container, Docker Compose |

## Gemini models and free-tier limits

Free-tier Gemini quotas are counted per model, so WorkfinderX gives each kind of work an ordered list of models. If a model hits its limit, the app moves to the next one in the list. A model that runs out for the day is skipped until the daily reset (midnight Pacific time). Requests are also paced so no model goes over its per-minute limit.

| Work | Default models | Free-tier limit per model |
|---|---|---|
| Scoring (one request per job) | `gemini-3.5-flash-lite`, then `gemini-3.1-flash-lite` | 15 per minute, 500 per day |
| Cover letters, suggestions, interview prep | `gemini-3-flash-preview`, then `gemini-3.8-flash`, then `gemini-3.6-flash` | 5 per minute, 20 per day |

Change the lists with `SCORING_MODELS` and `TAILOR_MODELS`. If you enable billing on your Gemini project, raise the per-minute budgets with `GEMINI_RPM`, for example `GEMINI_RPM=*=1000`.

## Run it locally

You need Python 3.11 and Node 20.

Backend:

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # then fill in your keys
uvicorn main:app --reload --port 8000
```

Frontend, in a second terminal:

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

Vite forwards `/api` to the backend on port 8000. New accounts need a verified email before they can search; without SMTP configured, set `is_verified = 1` for your user in the SQLite database.

To see the interactive API docs while developing, set `ENABLE_API_DOCS=true` and open http://localhost:8000/docs. They are off by default.

## Tests

```bash
cd backend
pip install pytest
python -m pytest
```

The tests use a temporary database and never contact Gemini, SMTP or the job boards.

## Self-hosting with Docker Compose

1. Copy `backend/.env.example` to `backend/.env` and fill it in. For a public site set `COOKIE_SECURE=true` and `FRONTEND_URL` to your HTTPS address.
2. Run `docker compose up -d --build`.
3. The app answers on port 8080 (change it with `PORT` in your shell or a root `.env` file). Put a reverse proxy with HTTPS in front of it.
4. Register, verify your email, and restart the backend once. The verified account whose email matches `ADMIN_EMAIL` becomes an admin on startup.

The SQLite database lives in the `db_data` Docker volume and survives rebuilds. Never run `docker compose down -v`, because `-v` deletes that volume.

### Deploying updates

`scripts/deploy.sh` runs on the server. It expects the compose file and `.env` one directory above the repo checkout (`<stack>/docker-compose.yml`, `<stack>/.env`, `<stack>/src/`):

```bash
ssh your-server /path/to/stack/src/scripts/deploy.sh            # deploy origin/main
ssh your-server /path/to/stack/src/scripts/deploy.sh <commit>   # deploy or roll back to a commit
```

It backs up the database, checks out the code, builds the images, runs the backend tests inside the new image, restarts the containers, waits for the health check and prunes old images. If the build or the tests fail, the running version is left alone. At the end it prints the command to roll back.

## Configuration

All settings are environment variables, read by the backend.

| Variable | Required | Default | What it does |
|---|---|---|---|
| `GOOGLE_API_KEY` | yes | | Gemini API key from Google AI Studio |
| `SECRET_KEY` | yes | | JWT signing key, random, at least 32 characters |
| `SCORING_MODELS` | | `gemini-3.5-flash-lite,gemini-3.1-flash-lite` | Models for scoring, tried in order |
| `TAILOR_MODELS` | | `gemini-3-flash-preview,gemini-3.8-flash,gemini-3.6-flash` | Models for cover letters, suggestions and interview prep |
| `GEMINI_RPM` | | Flash Lite 15, others 5 | Per-minute budgets, e.g. `gemini-3-flash-preview=10,*=5` |
| `SMTP_HOST` | for email | `smtp.gmail.com` | SMTP server |
| `SMTP_PORT` | | `587` | 465 uses SSL, anything else uses STARTTLS |
| `SMTP_EMAIL` | for email | | SMTP username |
| `SMTP_PASSWORD` | for email | | SMTP password or API key |
| `SMTP_FROM_EMAIL` | | `SMTP_EMAIL` | From address |
| `ADZUNA_APP_ID`, `ADZUNA_APP_KEY` | for Adzuna | | Free keys from developer.adzuna.com |
| `MATCH_THRESHOLD` | | `75` | Default score needed to appear in the summary email |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | | `10080` | Session length (7 days) |
| `COOKIE_SECURE` | | `false` | Set `true` behind HTTPS |
| `FRONTEND_URL` | | `http://localhost:5173` | Public address, used in email links |
| `ADMIN_EMAIL` | | | Verified account to make admin on startup |
| `DB_PATH` | | `./workfinderx.db` | SQLite file location (`/app/data/workfinderx.db` in Docker) |
| `ENABLE_API_DOCS` | | `false` | Serve Swagger at `/docs` and the OpenAPI schema |
| `DEFAULT_LOCATION` | | `Remote` | Default search location |
| `DEFAULT_RESULTS_EACH` | | `10` | Default results per platform |

## Project structure

```
backend/
  main.py                  FastAPI app, startup, admin bootstrap
  config.py                Settings from environment variables
  models.py, database.py   SQLAlchemy models, engine, lightweight migrations
  limiter.py               Per-visitor rate limiting
  routers/                 auth, jobs, search, saved_jobs, schedule, user_router,
                           activity, analytics, admin, config_router
  services/
    pipeline_service.py    Search: scrape, dedupe, score, summary email
    gemini_client.py       Model fallback, quota holds and pacing
    scorer.py              Match scoring prompt
    tailor_service.py      Cover letter, suggestions, interview prep
    job_scraper.py         LinkedIn via jobspy, plus Adzuna
    adzuna_scraper.py      Adzuna API client with caching and a daily cap
    email_service.py       All outgoing email
    scheduler.py           Daily searches, deadline reminders, expiry checks
  tests/                   pytest suite
frontend/
  src/pages/               Feed, Search, Saved, Board, Analytics, Settings, Profile,
                           Docs, Support, Privacy, Changelog, admin/
  src/components/          Layout, Sidebar, JobCard, JobDrawer, Toast
  src/releases.ts          Patch notes data
  nginx.conf               Serves the app and proxies /api to the backend
scripts/deploy.sh          Server deploy script
docker-compose.yml         Self-hosting stack
```
