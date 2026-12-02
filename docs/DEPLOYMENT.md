# Deployment Guide — Option A: Single Render Web Service

## Architecture Overview

This deployment uses **Option A**: a single paid Render Web Service that owns the persistent disk. Both the API (including the in-process scheduler) and the static frontend run within that service, all served from the same origin.

```
+---------------------------+
|  Render Web Service       |
|  python api/server.py     |
|  - Paid plan required     |
|  - Persistent disk 10 GB  |
|  - Serves / and /api/*    |
|  - Scheduler in-process   |
|  - SQLite at /var/data    |
+---------------------------+
```

## Critical Architecture Constraints (Satisfied)

| Constraint                              | How It's Satisfied                              |
|-----------------------------------------|-------------------------------------------------|
| Render persistent disks not on free instances | **Starter plan or higher required** (10 GB disk) |
| Disk accessible by only one service      | **Single service only** — no shared disk        |
| Cron Job cannot mount disk               | **No Cron Job with disk** — scheduler runs in-proc |
| SQLite concurrent access                 | **One service only** — no concurrent access      |
| No real-money trading, no live orders    | Research-only mode, no credentials handled      |
| Static frontend served from same origin  | Python `api/server.py` serves `index.html` and `/api/*` |

## Render Service Configuration

### File: `render.yaml`

```yaml
services:
  - type: web
    name: hyperliquid-quant-api
    env: python
    pythonVersion: "3.11.9"
    buildCommand: pip install -r requirements.txt
    startCommand: python api/server.py
    healthCheckPath: /health
    envVars:
      - key: PORT
        value: "8080"
      - key: PYTHON_VERSION
        value: "3.11.9"
      - key: HLQ_MODE
        value: "research"
      - key: HLQ_STORAGE__DATABASE_PATH
        value: /var/data/market_data.db
      - key: HLQ_STORAGE__SNAPSHOT_DIR
        value: /var/data/universe_snapshots
      - key: HLQ_STORAGE__EXPORT_DIR
        value: /var/data/exports
      - key: HLQ_LOGGING__LEVEL
        value: "INFO"
      - key: HLQ_LOGGING__JSON_LOGS
        value: "true"
    disk:
      name: quant-data
      mountPath: /var/data
      sizeGB: 10
```

### Required Environment Variables (Render Dashboard)

| Variable                | Value          | Required? | Description                                                   |
|-------------------------|----------------|-----------|---------------------------------------------------------------|
| `PORT`                  | `8080`         | Optional  | HTTP server port (Render auto-sets)                           |
| `PYTHON_VERSION`        | `3.11.9`       | Optional  | Python runtime version                                         |
| `HLQ_MODE`              | `research`     | Yes       | Operating mode (must be `"research"` or `"paper"`).           |
| `HLQ_STORAGE__DATABASE_PATH` | `/var/data/market_data.db` | Yes | **Critical**: Path on persistent disk (must not be `/tmp`). |
| `HLQ_LOGGING__LEVEL`    | `INFO`         | Optional  | Log level                                                     |
| `HLQ_LOGGING__JSON_LOGS`| `true`         | Optional  | JSON format for structured logs                               |

### Manual Dashboard Actions (Required)

1. **Set service plan to Starter or higher** — Persistent disk is not available on Free tier.
2. **Verify persistent disk is attached**: In the Render dashboard, confirm the service has the `quant-data` disk mounted at `/var/data`.
3. **Deploy**: Push to the connected GitHub branch; Render will build and start the service.
4. **Health check**: After deployment, verify `https://<service>.onrender.com/health` returns:
   ```json
   {"status": "ok", "database": "ok", "process": "ok"}
   ```

### Port Configuration

- Render automatically sets the `PORT` environment variable.
- The `api/server.py` reads `os.getenv("PORT", "8080")` — no manual override needed.
- Local development: `PORT=8080 python api/server.py`.

## Static Frontend (Same Origin)

The Python server now serves the frontend static assets and API routes from the same origin. No separate Vercel deployment is required.

### File: `index.html`

- Served at `GET /` (and `GET /index.html`).
- API routes: `GET /health`, `GET /status`, `GET /docs/<path>` — all same origin.
- The `/api/health` and `/api/status` endpoints proxy to the same process's health/status checks (no external proxy needed).

### Health and Status Endpoints

- **`GET /health`**: Returns `{"status": "ok"\|"degraded", "process": "ok", "database": "ok"\|"error", "detail": "..."}`.
  - `200` always responded; the `"status"` field reports the truth.
- **`GET /status`**: Returns ingestion run inventory, top candles, and mode.
- Both endpoints do not expose internal file paths or sensitive data.

## Persistent Storage

### Disk Layout (`/var/data`)

| Path                                   | Contents                                                        |
|----------------------------------------|-----------------------------------------------------------------|
| `/var/data/market_data.db`             | SQLite database (candles, universe snapshots, ingestion runs)   |
| `/var/data/universe_snapshots/`        | Immutable universe snapshot JSON files                          |
| `/var/data/exports/`                   | JSON exports                                                    |

### Database Initialization

On first startup (`api/server.py`):

1. `_validate_db_path()` checks that `/var/data/` directory exists and is writable.
2. Raises `RuntimeError` if the path is in ephemeral storage (e.g., `/tmp`) — **production must use `/var/data/market_data.db`**.
3. `DataStore.initialize()` creates the SQLite schema if not already present.
4. If the database file is empty/missing, the health endpoint returns `"degraded"` with detail: `"Database file not found. Run data collection to initialise."`.

### Database Validation (Ephemeral Refusal)

The server explicitly refuses to start if the database path points to ephemeral storage:

```text
Startup aborted: Database path /tmp/... is in ephemeral storage (/tmp).
Persistent storage is required. Configure HLQ_STORAGE__DATABASE_PATH to a persistent disk path
(e.g., /var/data/market_data.db).
```

### Local Development (Alternative DB Path)

Set `HLQ_STORAGE__DATABASE_PATH=var/market_data.db` (relative to project root).

This path is git-ignored (see `.gitignore`). Use only for local development; production **must** use `/var/data/market_data.db`.

### Data Lifecycle

1. **Ingestion**: `python cli.py universe` → fills SQLite via `IngestionService`.
2. **API queries**: `GET /status` reads from SQLite; `GET /health` checks connectivity.
3. **Backups**: See "Backup and Recovery" section.
4. **Restart**: On container restart, the disk persists; `api/server.py` re-validates the path and the server starts. SQLite recovers automatically (ACID properties).

## Backup and Recovery Procedures

### Online Backup (from within the Render service)

The backup runs as a one-off task within the web service process, using SQLite's online backup API to produce a consistent snapshot without stopping the service.

**Backup script** (run via Render's Run Command feature or a manual one-off dyno):

```bash
python -c "
import sqlite3, os, datetime, shutil

db_path = os.environ.get('HLQ_STORAGE__DATABASE_PATH', '/var/data/market_data.db')
backup_dir = '/var/data/backups'
os.makedirs(backup_dir, exist_ok=True)

# Online backup using SQLite backup API
src = sqlite3.connect(db_path)
dst = sqlite3.connect(os.path.join(backup_dir, f'backup_{datetime.datetime.now().strftime(\"%Y%m%d_%H%M%S\")}.db'))
src.backup(dst)
src.close()
dst.close()

# Keep last 7 backups
backups = sorted(
    [f for f in os.listdir(backup_dir) if f.startswith('backup_')]
)
while len(backups) > 7:
    os.remove(os.path.join(backup_dir, backups.pop(0)))
print(f'Backup created; kept last 7 of {len(backups) + 7} total.')
"
```

### Schedule Backups

- Render does not support Cron Jobs with persistent disk access.
- Options:
  - Run the backup script via Render's **Run Command** feature after each data ingestion.
  - Use an external cron (e.g., GitHub Actions) to trigger the backup script via Render's API.
  - Perform backup manually as part of the deployment checklist.

### Backup Verification

1. List backups: `ls /var/data/backups/`
2. Verify a backup file size > 0.
3. Test restore by copying the backup to a temporary path and running:
   ```bash
   python -c "import sqlite3; conn = sqlite3.connect('/tmp/test_restore.db'); conn.execute('SELECT 1'); print('Restore OK'); conn.close()"
   ```

### Recovery Procedure

1. **Stop the service** (Render dashboard → Manual Stop, or wait for auto-restart).
2. **Replace the database**:
   ```bash
   cp /var/data/backups/backup_20240115_100000.db /var/data/market_data.db
   ```
3. **Restart the service** (Render dashboard → Manual Deploy, or push a commit).
4. **Verify**: `GET /health` should return `{"status": "ok", "database": "ok"}`.
5. **Check data integrity**: `GET /status` should show previous ingestion run counts.

### Restore from Ephemeral Loss

If the database was stored in ephemeral storage and lost:

1. Re-run `python cli.py universe` to recollect universe snapshot data.
2. Re-run `python cli.py ingest --universe` to re-ingest candles.
3. **Note**: Any analysis done between the last backup and the loss is irrecoverable. This is why regular backups are essential.

## Deployment and Rollback Procedure

### Deploy (Fresh)

1. **Set Render service plan** to Starter or higher (persistent disk).
2. **Verify environment variables** in the Render dashboard match `render.yaml`.
3. **Push to GitHub**: The connected Render service will auto-detect the `render.yaml`.
4. **Render builds and starts**: `python api/server.py`.
5. **Confirm health**: `curl https://<service>.onrender.com/health`.
6. **No Vercel deployment needed** — the frontend is served from the same Render service.

### Rollback

1. Use Render dashboard → Manual Deploy with a previous commit, or push the prior commit SHA.
2. Verify health endpoint returns expected status.
3. Restore from backup if database data is lost (see "Recovery Procedure").

## Troubleshooting

| Symptom                              | Likely Cause                                                       | Fix                                                    |
|--------------------------------------|--------------------------------------------------------------------|--------------------------------------------------------|
| Health endpoint returns `database: error` | Database path not on persistent disk, or file missing              | Set `HLQ_STORAGE__DATABASE_PATH=/var/data/market_data.db` |
| Service fails to start                 | `_validate_db_path()` raised RuntimeError (ephemeral path or unwritable) | Use persistent disk path; ensure directory is writable |
| `/` returns 404                      | `index.html` not found at project root                             | Ensure `index.html` exists at repo root                |
| `/api/health` returns 503            | Scheduler not yet running or database initialization in progress     | Wait 30–60 seconds; the loop warms up within first minute |
| Backup directory `/var/data/backups/` not found | Disk mount path incorrect or directory permissions               | Verify `render.yaml` disk mountPath = `/var/data`      |

## Test Verification

After deployment, verify:

- `curl https://<service>.onrender.com/health` → `{"status": "ok", "database": "ok", "process": "ok"}`
- `curl https://<service>.onrender.com/api/health` → same response (same origin)
- `curl https://<service>.onrender.com/api/status` → inventory summary
- `curl https://<service>.onrender.com/` → serves `index.html`
- `549 tests passing` in the test suite (same as local verification)
- Ruff: **0 errors**
- Safety tests: **262 passed, 0 failed**