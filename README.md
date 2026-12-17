---
title: NSE News Automation
emoji: 📈
colorFrom: blue
colorTo: green
sdk: docker
app_port: 7860
pinned: false
---

# NSE News Automation — v2 Production Upgrade Guide
# NSE News Automation — v2 Production Upgrade Guide

## What's New in v2

| Upgrade | Feature |
|---------|---------|
| 1 | **Duplicate Prevention** — 5-layer detection (URL hash, content hash, title hash, slug, PHP news table) |
| 2 | **Retry Engine** — Exponential backoff, per-stage retry counters, error classification |
| 3 | **Realtime Dashboard** — Live worker state, pipeline steps, 8-second auto-refresh |
| 4 | **PDF Management** — Search, filter, paginate, delete, retry per-PDF |
| 5 | **AI Key Management** — Update Grok API key from dashboard, test key live |
| 6 | **Content Management** — Edit article status, view full body, delete articles |
| 7 | **Admin Login** — JWT-based session auth using your existing `users` table |
| 8 | **Dynamic Scheduler** — All timing controls from dashboard, no server restart needed |
| 9 | **Professional UI** — Dark industrial design, monospace data, amber accents |
| 10 | **Start/Stop/Pause** — Full worker lifecycle control from dashboard |
| 11 | **Error Handling** — Centralized retry tracking, error classification, permanent vs transient |
| 12 | **DB Improvements** — 5 new tables, optimized indexes, all additive |
| 13 | **Realtime Logs** — Level/stage filters, last 1h/6h/24h/72h views |
| 14 | **Monitoring** — KPI cards, charts, scheduler status, retry queue stats |

---

## Upgrade Path (Existing Installation)

### Step 1 — Run the migration SQL

```bash
# Option A: via Python runner
cd /var/www/nse-news-automation/backend
source ../venv/bin/activate
python run.py --migrate

# Option B: directly via MySQL
mysql -u finance -p llqzqipe_finance < deployment/scripts/upgrade_migration.sql
```

The migration is **fully additive** — it only adds columns and tables, never drops anything.

### Step 2 — Install new Python dependency

```bash
source /var/www/nse-news-automation/venv/bin/activate
pip install bcrypt==4.1.3
```

### Step 3 — Copy new files

Replace the following files/directories with the v2 versions:

```
backend/app/
backend/run.py
backend/requirements.txt
frontend/
deployment/
```

**Do NOT replace** `.env` — your existing credentials stay as-is.

### Step 4 — Restart

```bash
supervisorctl restart nse-automation
```

### Step 5 — Open Dashboard

Navigate to `http://your-server-ip/` and login with your existing admin or editor account credentials.

---

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────┐
│                         Ubuntu VPS                              │
│                                                                 │
│  ┌──────────┐    ┌───────────────────────────────────────────┐ │
│  │  Nginx   │───▶│  FastAPI (port 8000)                      │ │
│  └──────────┘    │  ├── GET /          → Dashboard HTML      │ │
│                  │  ├── GET /static/*  → CSS / JS            │ │
│                  │  └── /api/v1/*      → REST API            │ │
│                  └──────────────────────────┬────────────────┘ │
│                                             │                  │
│                          ┌──────────────────▼──────────────┐  │
│                          │  APScheduler (dynamic interval)  │  │
│                          │  Reads config from DB every tick │  │
│                          └──┬────────┬─────────┬───────────┘  │
│                             ▼        ▼         ▼              │
│                        NSEScraper  PDFDownloader  PDFExtractor │
│                             │        │         │              │
│                     DuplicateEngine (5 layers)                │
│                             │        │         │              │
│                          RetryEngine (exponential backoff)    │
│                             │                                 │
│                      ArticleGenerator (Grok/OpenAI)          │
│                             │                                 │
│              ┌──────────────▼────────────────────────┐       │
│              │  MySQL (shared with PHP site)           │       │
│              │  ├── scraped_pdfs (extended)            │       │
│              │  ├── auto_generated_news (extended)     │       │
│              │  ├── scraper_settings (dynamic config)  │       │
│              │  ├── scraper_logs (extended stages)     │       │
│              │  ├── retry_queue (NEW)                  │       │
│              │  ├── duplicate_logs (NEW)               │       │
│              │  ├── worker_state (NEW)                 │       │
│              │  ├── admin_sessions (NEW)               │       │
│              │  └── processing_stats (NEW)             │       │
│              └────────────────────────────────────────┘       │
└─────────────────────────────────────────────────────────────────┘
```

---

## New API Endpoints

### Auth
| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/v1/auth/login` | Login, returns session token |
| POST | `/api/v1/auth/logout` | Invalidate token |
| GET  | `/api/v1/auth/me` | Current user info |

### Scheduler (all require auth)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET  | `/api/v1/scheduler/status` | Full scheduler + worker state |
| POST | `/api/v1/scheduler/pause` | Pause (no server restart) |
| POST | `/api/v1/scheduler/resume` | Resume from pause |
| POST | `/api/v1/scheduler/restart` | Restart scheduler |
| PUT  | `/api/v1/scheduler/config` | Update timing dynamically |

### Settings (require auth)
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/settings` | All settings with metadata |
| PUT | `/api/v1/settings` | Bulk update settings |
| PUT | `/api/v1/settings/ai-key` | Securely update API key |
| POST| `/api/v1/settings/test-ai` | Test current AI key |

### Monitoring
| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/v1/stats` | Full dashboard stats |
| GET | `/api/v1/stats/timeline` | Hourly processing chart data |
| GET | `/api/v1/worker/state` | Live worker state |
| GET | `/api/v1/retry-queue` | Retry queue with stats |
| POST| `/api/v1/retry-queue/flush` | Force retry all pending |
| GET | `/api/v1/duplicates` | Recent duplicate detections |

### Articles (extended)
| Method | Endpoint | Description |
|--------|----------|-------------|
| PUT    | `/api/v1/articles/{id}/status` | Update publish status |
| DELETE | `/api/v1/articles/{id}` | Delete article |

### PDFs (extended)
| Method | Endpoint | Description |
|--------|----------|-------------|
| DELETE | `/api/v1/pdfs/{id}` | Delete PDF + cascade articles |
| GET    | `/api/v1/pdfs?search=X&symbol=Y` | Search/filter |

---

## Duplicate Detection Logic

Every PDF goes through 2 checks before downloading:

1. **URL Hash** — SHA-256 of the PDF URL (was in v1, now logs to `duplicate_logs`)
2. **Content Hash** — MD5 of downloaded bytes, checked against existing downloads

Every AI-generated article goes through 3 checks before saving:

3. **Title Hash** — SHA-256 of lowercase title, matched against `auto_generated_news`
4. **Slug Conflict** — Exact slug match in `auto_generated_news`
5. **PHP News Title** — Case-insensitive match in existing `news` table

All duplicate detections are logged to `duplicate_logs` with type and source PDF info.

---

## Retry Engine Logic

| Stage | Max Attempts | Base Delay | Max Delay |
|-------|-------------|-----------|-----------|
| download | 5 | 2 min | 60 min |
| extract | 3 | 1 min | 30 min |
| ai_generate | 3 | 5 min | 120 min |
| db_insert | 5 | 1 min | 15 min |

**Error Classification:**
- `permanent` — bad PDF, too large, no text extractable → skipped immediately, no retry
- `transient` — timeout, 502/503/504, connection error → retried with exponential backoff
- `unknown` → retried up to max attempts

---

## Dashboard Usage

### Login
Use your existing admin or editor account from the `users` table. The session lasts 8 hours.

### Scheduler Controls
- **Run Pipeline** — Triggers one full cycle immediately (bypasses time window)
- **Pause** — Stops new ticks without killing the scheduler
- **Resume** — Resumes from pause
- Settings → Scheduler Timing → changes apply on the very next tick

### AI Key Rotation
Settings → AI Configuration → Update API Key field → Save. The new key is stored in `scraper_settings` and takes effect immediately (no restart).

### Retries
Retries view shows all pending/exhausted retry queue entries. "Flush Queue" sets all pending next_retry_at to NOW so they run on the next pipeline tick.

---

## Security Notes

1. Dashboard is protected by session token auth (JWT-style)
2. Only `admin` and `editor` roles can access
3. API key updates go through a separate secure endpoint
4. Sessions expire after 8 hours
5. Always run behind Nginx — never expose port 8000 directly
6. Set `APP_SECRET_KEY` to a strong random string in `.env`

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| Can't login | Check your user has `role=admin` or `role=editor` and `status=active` in `users` table |
| Migration fails | Check MySQL user has ALTER/CREATE TABLE privileges |
| bcrypt import error | `pip install bcrypt==4.1.3` |
| Dashboard shows "Backend not reachable" | Check uvicorn is running on port 8000 |
| Scheduler not respecting new timing | Settings changes apply on next tick — wait up to 1 minute |
| Duplicates not being detected | Check `duplicate_check_title=true` in Settings view |
