# Plan: Closing Django DB Connections and Pooling Them in the FastAPI Backend

**Date:** 2026-10-06
**Status:** Planned
**Branch:** `vue3` (or a dedicated `db-pool` branch)
**Scope:** `pyproject.toml`, `uv.lock`, `python_magnetdb/settings.py`, new `python_magnetdb/db.py`,
`python_magnetdb/dependencies.py`, `python_magnetdb/web.py`, the 20 router modules in
`python_magnetdb/routes/api/`, both `docker-compose*-traefik-ssl.yml`
**Related:** `prompts/uvicorn-to-granian-migration.md` (multi-worker risks)

---

## Problem

The API runs the Django ORM inside FastAPI. Django closes its database connections
from the `request_started` / `request_finished` signals, which FastAPI never sends.
Django connections are also **per thread**: each AnyIO threadpool thread (up to 40
per process) that touches the ORM opens its own connection and keeps it open.

Two consequences, both present **today** with a single uvicorn process:

1. **Connections pile up.** After a burst of requests, up to 40 connections per
   process stay open indefinitely. They are not released even when AnyIO retires
   idle threads. With several workers, plus Celery and pgAdmin, this reaches
   PostgreSQL's default `max_connections = 100`.
2. **The API stays broken after a PostgreSQL restart.** Threads keep their dead
   connections and Django never replaces them, so every request that lands on
   such a thread fails until the API is restarted.

### Measured

Throwaway `postgres:17`, Django 5.2.17, psycopg 3.3, granian 2.8.4 with 1 worker,
and an app that reproduces magnetdb's pattern (a sync `get_user`-style dependency
doing a query, plus a sync endpoint doing a 0.3 s query).

| Setup | 60 concurrent requests | Peak conns | Conns left open afterwards | 10 requests after PG restart |
|---|---|---|---|---|
| Current code | 60 OK | 40 | **40** | **10 failed** |
| B: close after each request | 60 OK | 40 | 0 | — |
| C: psycopg pool (max 5) only | **35 failed** | 5 | 5 | — |
| **B + C** | 60 OK | 5 | 5 (kept in pool) | 5 failed |
| **B + C + `CONN_HEALTH_CHECKS`** | 60 OK | 5 | 5 (kept in pool) | **0 failed** (the first waited ~16 s for the pool to reconnect) |

---

## Solution: B + C

- **B: close connections in the thread that used them.** Wrap every sync endpoint,
  and the `get_user` dependency, so that `django.db.close_old_connections()` runs
  before and after the call, **in the same worker thread**.
  A FastAPI middleware or a `yield` dependency cannot do this: they run on the
  event loop or in a different threadpool thread, and therefore see a different
  Django connection.
- **C: Django's native psycopg pool** (Django ≥ 5.1). With a pool, "closing" a
  connection returns it to the pool instead of disconnecting. The pool's
  `max_size` is a hard cap per process, and connections are reused, so the
  reconnect cost that B alone would add disappears.
- **`CONN_HEALTH_CHECKS = True`** makes Django pass
  `check=ConnectionPool.check_connection` to the pool, so a dead connection is
  discarded on checkout instead of failing a request.

C without B is unsafe: threads never give their connection back, the pool runs
dry, and requests fail with `PoolTimeout`. This is the 35 failures in the table.

### Design decisions

| Decision | Choice | Reason |
|---|---|---|
| Where to close | Custom `APIRoute` class, plus a decorator on `get_user` | Runs inside the endpoint's own thread; one place to maintain |
| Enable the pool where | **API only**, via the `DATABASE_POOL_MAX_SIZE` env var | Celery 5.6.3's Django fixup already closes connections around every task and calls `close_pool()` under prefork, so a pool brings the worker nothing. Leaving the variable unset keeps current behaviour. |
| Cap the AnyIO threadpool too? | No | Requests beyond `max_size` wait on the pool (`timeout`); a second limit adds nothing |
| Pool `timeout` | 30 s (psycopg default) | 5 s produced a failure while the pool was reconnecting after a PG restart; 30 s produced none |
| `CONN_MAX_AGE` | stays `0` | Required by Django when pooling is enabled |

### Pool sizing

A request holds its connection **from its first query until the endpoint returns**,
including any S3 download, pandas or matplotlib work done after the query
(`records.py` `visualize`, for example). Size the pool for concurrent *requests*,
not concurrent *queries*. Each request checks out a connection twice, once in
`get_user` and once in the endpoint, which is cheap with a pool.

Proposed start: `max_size = 10` per API worker.

| Consumer | Connections |
|---|---|
| API | `workers × max_size` → 2 × 10 = **20** |
| Celery | 1 per prefork child; concurrency defaults to the host's CPU count |
| pgAdmin, `psql`, migrations | ~5 |
| **PostgreSQL limit** | `max_connections = 100` (image default) |

If `workers × max_size + Celery concurrency` approaches 100, set
`celery … worker --concurrency N` explicitly or raise `max_connections`.

---

## Steps

Two phases that can be deployed and rolled back independently. Phase 1 alone
already removes the pile-up.

### Phase 1: close connections per request (B)

**1.1 New module `python_magnetdb/db.py`**

```python
import functools
import inspect

from django.db import close_old_connections
from fastapi.routing import APIRoute


def closing_db(fn):
    """Release this thread's Django connections around a sync call.

    FastAPI does not emit Django's request signals, and Django connections are
    per thread, so this must wrap the function that runs in the worker thread.
    """
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        close_old_connections()
        try:
            return fn(*args, **kwargs)
        finally:
            close_old_connections()
    return wrapper


class DjangoDBRoute(APIRoute):
    def __init__(self, path, endpoint, **kwargs):
        if not inspect.iscoroutinefunction(endpoint):
            endpoint = closing_db(endpoint)
        super().__init__(path, endpoint, **kwargs)
```

`functools.wraps` keeps the original signature visible to FastAPI through
`__wrapped__`, so path, query, `Form`, `File` and `Depends` parameters are
unaffected. This was verified with a `Depends` parameter.

**1.2 Use the route class in every router** (20 files)

```diff
-router = APIRouter()
+router = APIRouter(route_class=DjangoDBRoute)
```

`admin/audit_logs.py`, `admin/config.py`, `admin/users.py`, `attachments.py`,
`cad_attachments.py`, `home.py`, `magnet_parts.py`, `magnets.py`, `materials.py`,
`mesh_attachments.py`, `parts.py`, `probes.py`, `records.py`, `servers.py`,
`sessions.py`, `simulations.py`, `site_magnets.py`, `sites.py`, `user.py`,
`visualisations.py`.

`probes.py` is not mounted in `web.py` today. Change it anyway so it is correct
when it gets mounted.

**1.3 Wrap the auth dependency** (`python_magnetdb/dependencies.py`)

`get_user` runs as a separate threadpool call (85 endpoints use it), so the
route class does not cover it:

```diff
 def get_user(action=False):
+    @closing_db
     def handler(request: Request) -> User:
```

**1.4 Guard in `web.py`**

Fail at startup if a future router forgets the route class:

```python
from fastapi.routing import APIRoute
from .db import DjangoDBRoute

unwrapped = [r.path for r in app.routes
             if isinstance(r, APIRoute) and not isinstance(r, DjangoDBRoute)]
if unwrapped:
    raise RuntimeError(f"routes without DjangoDBRoute: {unwrapped}")
```

Any new sync dependency that queries the DB must also be decorated with
`@closing_db`. Add a comment to that effect next to `get_user`.

### Phase 2: pool and health checks (C)

**2.1 Dependency**

```diff
-    "psycopg[binary]>=3.2.1,<4.0.0",
+    "psycopg[binary,pool]>=3.2.1,<4.0.0",
```

then `uv lock`.

**2.2 `python_magnetdb/settings.py`**

```python
DATABASES = {
    'default': {
        "ENGINE": "django.db.backends.postgresql",
        # …existing keys…
        'CONN_HEALTH_CHECKS': True,
    }
}

# Connection pool, enabled per service (API only): see prompts/postgres-connection-pooling-plan.md
if getenv('DATABASE_POOL_MAX_SIZE'):
    DATABASES['default']['OPTIONS'] = {
        'pool': {
            'min_size': int(getenv('DATABASE_POOL_MIN_SIZE') or 1),
            'max_size': int(getenv('DATABASE_POOL_MAX_SIZE')),
            'timeout': float(getenv('DATABASE_POOL_TIMEOUT') or 30),
        }
    }
```

**2.3 Compose files**: add to the **API service only** (`web-api`), not to `web-worker`:

```yaml
    environment:
      # …existing variables…
      DATABASE_POOL_MAX_SIZE: "10"
```

---

## Limits: What This Does Not Cover

The route class only wraps the endpoint function. DB access in any of these
would bypass it; none exist today:

- generators passed to `StreamingResponse` (the attachment download streams from S3 only);
- `BackgroundTasks`;
- `async def` endpoints. These must not call the ORM directly anyway; use
  `sync_to_async` or keep them sync.

---

## Verification Checklist

Run on the dev stack after each phase. `$TOKEN` is a valid API key.

- [ ] API starts; no `RuntimeError: routes without DjangoDBRoute`
- [ ] Vue app: login, browse magnets, parts, sites and records; open a record visualisation
- [ ] Upload and download an attachment
- [ ] Burst: all 200
  ```bash
  seq 1 60 | xargs -P 60 -I{} curl -sk -o /dev/null -w "%{http_code}\n" \
      -H "Authorization: $TOKEN" https://api.magnetdb.local/api/magnets | sort | uniq -c
  ```
- [ ] Connections after the burst: Phase 1 → near 0 from the API; Phase 2 → at most `workers × max_size`
  ```bash
  docker exec magnetdb-postgres psql -U magnetdb -d magnetdb -c \
      "select state, count(*) from pg_stat_activity where datname='magnetdb' group by state;"
  ```
- [ ] Phase 2: `docker restart magnetdb-postgres`, wait for it, then repeat the burst: no 500s
- [ ] Celery: run a simulation setup and a simulation; worker log shows no DB or pool errors

---

## Rollback

- Phase 2: remove `DATABASE_POOL_MAX_SIZE` from the compose file and restart the
  API. The pool is disabled without a code change. Revert the commit to drop the
  dependency.
- Phase 1: revert the commit. No schema or data changes are involved.

---

## Open Decisions

| Question | Proposal |
|---|---|
| `max_size` per worker | 10, then adjust using `pg_stat_activity` under real use |
| Set Celery `--concurrency` explicitly? | Yes, if the host has many CPUs; keeps the connection budget predictable |
| Ship with or before the granian migration? | Before: it fixes a problem that exists today and makes `--workers > 1` safe |
