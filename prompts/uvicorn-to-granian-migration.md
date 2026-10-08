# Migration Plan: `uvicorn` → `granian`

**Date:** 2026-10-06
**Status:** Planned
**Branch:** `vue3` (or a dedicated `granian` branch)
**Scope:** `pyproject.toml`, `uv.lock`, `docker-compose-dev-traefik-ssl.yml`,
`docker-compose-traefik-ssl.yml`, optionally `.devcontainer/docker-compose-dev-traefik-ssl.yml`
and `python_magnetdb/storage.py`

---

## Context

The FastAPI backend (`python_magnetdb.web:app`) is served by uvicorn, started
with `--reload` in both compose files. [Granian](https://github.com/emmett-framework/granian)
is an HTTP server written in Rust that also implements ASGI.

**Expected gains: be realistic.** Request time in magnetdb is dominated by the
Django ORM, S3 transfers and pandas/matplotlib work, not by HTTP handling, so
latency will not change much. The concrete benefits are:

- worker lifecycle management built in: respawn of crashed workers, restart
  after a maximum RSS (`--workers-max-rss`) or lifetime (`--workers-lifetime`).
  This is useful for processes that load large pandas frames;
- slightly lower memory and tail latency on the HTTP layer;
- optional Prometheus metrics exporter (`--metrics`).

The large performance wins were in application code and are already done
separately: vectorised timestamp parsing in `routes/api/records.py`, and
releasing S3 connections plus 1 MB chunked downloads in
`models/storage_attachment.py`.

---

## Compatibility Assessment

Checked against **granian 2.8.4** (latest 2.x at time of writing) with a FastAPI
app reproducing magnetdb's patterns, run with `--interface asgi --workers 2`.

| Feature used by magnetdb | Where | Result under granian |
|---|---|---|
| Sync `def` endpoints (Django ORM in threadpool) | all routes | ✅ run in `AnyIO worker thread` as before |
| `Depends()` reading `Authorization` header / query param | `dependencies.py` | ✅ |
| `StreamingResponse` over a sync generator | `routes/api/attachments.py` | ✅ 5 MB streamed intact |
| `UploadFile` multipart upload | attachments, records, parts… | ✅ 3 MB upload intact |
| `CORSMiddleware` with credentials (preflight) | `web.py` | ✅ |
| Swagger UI `/docs`, `/openapi.json` | FastAPI | ✅ |
| Lifespan / websockets / startup events | — | not used |
| `request.client`, `request.url`, proxy headers | — | not used (see note below) |

**Proxy headers.** Uvicorn only trusts `X-Forwarded-*` from `127.0.0.1` by
default, so behind Traefik in Docker they were never applied. Nothing changes.
If client IPs or scheme are needed later, granian provides
`granian.utils.proxies.wrap_asgi_with_proxy_headers(app, trusted_hosts=...)`.

---

## Current Usage Inventory

| File | Line | Current |
|---|---|---|
| `pyproject.toml` | 30 | `"uvicorn>=0.30.3,<1.0.0"` |
| `docker-compose-dev-traefik-ssl.yml` | 47 | `uv run --no-sync uvicorn python_magnetdb.web:app --reload --host 0.0.0.0` |
| `docker-compose-traefik-ssl.yml` | 45 | `uv run --no-sync uvicorn python_magnetdb.web:app --reload --host 0.0.0.0` |
| `.devcontainer/docker-compose-dev-traefik-ssl.yml` | 41 | `poetry run uvicorn …` (still on Poetry, already out of date) |
| `prompts/*.md` | — | historical references, leave as is |

`uvloop` and `watchfiles` stay as dependencies. Granian's `--loop auto` picks up
uvloop, and `management/commands/celery_worker.py` imports `watchfiles` directly.

---

## Flag Mapping

| uvicorn | granian | Note |
|---|---|---|
| *(implicit ASGI)* | `--interface asgi` | **required**: granian defaults to `rsgi` |
| `--host 0.0.0.0` | `--host 0.0.0.0` | default is `127.0.0.1` in both |
| `--port 8000` (default) | `--port 8000` (default) | Traefik label unchanged |
| `--reload` | `--reload` | needs the `granian[reload]` extra |
| `--reload-dir` | `--reload-paths` | default watches the whole working dir |
| access log on by default | `--access-log` | **off by default** in granian |
| `--workers N` | `--workers N` | |
| `--log-level` | `--log-level` | |
| — | `--respawn-failed-workers`, `--workers-max-rss`, `--workers-lifetime` | new |

Every flag also has a `GRANIAN_*` environment variable (e.g. `GRANIAN_WORKERS`),
so tunables can live in the compose `environment:` block.

---

## Steps

### 1. Dependencies

```diff
# pyproject.toml
-    "uvicorn>=0.30.3,<1.0.0",
+    "granian[reload]>=2.8,<3.0",
```

```bash
uv lock
```

Commit `uv.lock` with it: the containers run `uv sync --locked`.

### 2. Development compose (`docker-compose-dev-traefik-ssl.yml`)

```bash
# Start API server
uv run --no-sync granian --interface asgi --host 0.0.0.0 --port 8000 \
    --reload --reload-paths python_magnetdb --access-log \
    python_magnetdb.web:app
```

`--reload-paths python_magnetdb` keeps the watcher off `.venv/`, `web/node_modules/`
and `data/`. Without it, every `uv sync` or npm install inside the bind-mounted
working dir would trigger reloads.

### 3. Production compose (`docker-compose-traefik-ssl.yml`)

**Decision needed:** this file currently also runs with `--reload`. Proposed:
drop `--reload` and use workers, with the count set from the environment.

```yaml
    command:
      - /bin/bash
      - -c
      - |
        uv sync --locked
        uv run --no-sync granian --interface asgi --host 0.0.0.0 --port 8000 \
            --access-log --respawn-failed-workers \
            python_magnetdb.web:app
    environment:
      # …existing variables…
      GRANIAN_WORKERS: "2"
      GRANIAN_WORKERS_MAX_RSS: "2048"   # MiB, restart a worker that grows past this
```

Start with **2 workers** and read the multi-worker risks below before going higher.

### 4. Devcontainer (optional)

`.devcontainer/docker-compose-dev-traefik-ssl.yml` still uses `poetry install`
and `poetry run`, which no longer match `pyproject.toml`. Either port it to `uv`
plus granian like step 2, or remove it. This is a separate concern, so don't let
it block this migration.

### 5. Documentation

Add one line to `README-dev.md` stating that the API runs under granian, with
the dev command from step 2. `README.md` has no uvicorn reference.

---

## Multi-worker Risks

Moving from one process to several brings up two existing issues that a
single uvicorn process hid. Both apply equally to `uvicorn --workers`.

1. **Bucket creation race at import.** `python_magnetdb/storage.py` runs
   `bucket_exists()` and then `make_bucket()` when the module is imported. On a
   fresh S3 store, two workers starting at the same moment can both see the
   bucket as missing; the second `make_bucket` fails and that worker dies at
   startup. `--respawn-failed-workers` makes this recoverable. The clean fix is
   to tolerate the error:

   ```python
   from minio.error import S3Error

   if not s3_client.bucket_exists(s3_bucket):
       try:
           s3_client.make_bucket(s3_bucket)
       except S3Error as e:
           if e.code not in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
               raise
   ```

2. **PostgreSQL connection count.** Django normally closes DB connections
   through its `request_started` / `request_finished` signals, which FastAPI
   never sends. Connections are per thread, so each AnyIO threadpool thread
   (up to 40 per worker) keeps its own connection open, and they are not
   released even after AnyIO retires idle threads. Measured: a burst of 60
   requests leaves 40 connections open per worker indefinitely. Against
   PostgreSQL's default `max_connections = 100`, 2 workers plus Celery is
   already close to the limit.

   The fix is to call `django.db.close_old_connections()` **in the same thread
   that did the DB work**: wrap sync endpoints through a custom `APIRoute`
   class, and wrap the `get_user` dependency. A FastAPI `yield` dependency or a
   middleware does not work, because they run in a different thread from the
   endpoint. Combined with Django's native psycopg pool (`OPTIONS: {"pool": …}`),
   this caps connections per worker at the pool's `max_size`.

---

## Verification Checklist

Run on the dev stack after steps 1–2, then on the production compose after step 3.

- [ ] `uv lock` succeeds; container starts with `uv sync --locked`
- [ ] Startup log shows `Starting granian`, `Listening at: http://0.0.0.0:8000` and one `Started worker-N` per worker
- [ ] `https://api.magnetdb.local/api/...` responds through Traefik
- [ ] `https://swagger.magnetdb.local/docs` loads and "Try it out" works
- [ ] LemonLDAP login from the Vue app; authenticated calls succeed
- [ ] Upload an attachment, download it back, compare checksums
- [ ] Open a record visualisation (`/api/records/{id}/visualize`)
- [ ] Run a simulation end to end (exercises Celery, which is unaffected, and S3)
- [ ] Dev only: edit a file in `python_magnetdb/`, check the reload; edit a file in `web/`, check there is no reload
- [ ] Access log lines appear
- [ ] Production: kill a worker PID inside the container and check it respawns
- [ ] Production: `SELECT count(*) FROM pg_stat_activity;` stays well under `max_connections` under normal use

---

## Rollback

Revert the `pyproject.toml`, `uv.lock` and compose commits, then
`docker compose up -d --build`. No data or schema changes are involved.

---

## Open Decisions

| Question | Proposal |
|---|---|
| Keep `--reload` in `docker-compose-traefik-ssl.yml`? | No: use workers (step 3) |
| Number of workers | 2 to start; revisit after measuring PostgreSQL connections |
| Fix the bucket race in `storage.py` in the same change? | Yes: small and isolated |
| Port or delete the `.devcontainer` setup? | Separate task |
| Enable `--metrics` (Prometheus)? | Only if a scraper is deployed |
