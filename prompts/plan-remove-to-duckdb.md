# Plan — remove the `to_duckdb/` directory

Status: planned (2026-10-12)

## Context

`to_duckdb/` is the DuckDB prototype written for the M1 internship. It is no
longer used by anyone. Nothing in the application, Docker setup,
`pyproject.toml` or CI depends on it; only docs and prompts mention it.

**Decision:** archive it with a git tag, then delete it. No separate repo.

## Inventory

- 15 tracked files (692 KB), history `2b9bfea` … `7e0bab6`. Includes
  `student.duckdb` (force-added despite root `.gitignore` `*.duckdb`) and
  `M25032101.json` (force-added despite `to_duckdb/.gitignore` `*.json`).
- 1 untracked file: `to_duckdb/requirements.txt` — in no commit, lost on deletion.
- No ignored local files (no venv, `.envrc` or `deprecated/`).

References outside the directory:

| File | Reference |
|---|---|
| `prompts/mysql-to-duckdb.md` | task prompt written entirely for `to_duckdb/` (both modes done) |
| `prompts/roadmap-plan/DECISIONS_LOG.md:573` | "DuckDB prototype in `to_duckdb/` … M1 internship" |
| `prompts/roadmap-plan/FUTURE_CONTEXT.md:371` | "`to_duckdb/` clarified as M1 internship prototype" |
| `prompts/roadmap-plan/PROGRESS_TRACKING.md:208` | week log entry (historical) |
| `prompts/plan-site-to-assembly-magnetdb.md:32` | "out of scope (to be removed)" |
| `.gitignore:99-100` | `*.duckdb` (generic rule) |

## Steps

1. **Archive**
   - Commit `to_duckdb/requirements.txt` so the tag contains it.
   - `git tag archive/to_duckdb-2026-10-12` and `git push origin archive/to_duckdb-2026-10-12`.
   - Recovery later: `git checkout archive/to_duckdb-2026-10-12 -- to_duckdb`.

   → verify: `git ls-tree -r --name-only archive/to_duckdb-2026-10-12 -- to_duckdb` lists 16 files.

2. **Remove** on a dedicated branch (not mixed with vue3 or the Site→Assembly work)
   - `git rm -r to_duckdb`.

   → verify: `git ls-files to_duckdb` is empty and `to_duckdb/` is gone from disk.

3. **Update references**
   - Delete `prompts/mysql-to-duckdb.md` (the task is complete; the tag keeps the code).
   - `DECISIONS_LOG.md`, `FUTURE_CONTEXT.md`: keep the old entries and add a dated
     line: "2026-10-12: `to_duckdb/` removed; archived at tag
     `archive/to_duckdb-2026-10-12`". Parquet/S3 remains the production direction.
   - `PROGRESS_TRACKING.md`: no change (history log).
   - `plan-site-to-assembly-magnetdb.md`: "to be removed" → "removed".
   - `.gitignore`: keep `*.duckdb`.

   → verify: `git grep to_duckdb` only finds the dated notes and the tag name.

4. **Check nothing broke**
   - `pytest tests/` passes as before.
   - `docker compose -f docker-compose-dev-traefik-ssl.yml config` succeeds.

5. **Commit**: `remove to_duckdb prototype (archived at tag archive/to_duckdb-2026-10-12)`.
