# Plan B — python_magnetapi: follow the `Site` → `Assembly` rename

Status: planned (2026-10-12)
Depends on: [plan-site-to-assembly-magnetdb.md](plan-site-to-assembly-magnetdb.md) (Plan A)

## Context

Plan A renames magnetdb's `Site` concept to `Assembly` as a **hard cut**: the
old `/api/sites*` and `/api/site_magnets*` routes are removed and
`resource_type == "site"` is no longer accepted. python_magnetapi must target
the new API only — **no fallback to the old routes**. It also imports
`msite_setup`, which python_magnetsetup renamed to `assembly_setup` without an alias.

New magnetdb API (from Plan A):

| Old | New |
|---|---|
| `/api/sites`, `/api/sites/{id}`, `/api/sites/{id}/{magnets,records,mdata,geometry.yaml}` | `/api/assemblies/...` |
| `/api/sites/{id}/put_in_operation`, `/shutdown` | `/api/assemblies/{id}/put_in_operation`, `/shutdown` |
| `POST /api/site_magnets` (`site_id`, `magnet_id`, …) | `POST /api/assembly_magnets` (`assembly_id`, `magnet_id`, …) |
| `/api/magnets/{id}/sites`, `/api/parts/{id}/sites` | `/api/magnets/{id}/assemblies`, `/api/parts/{id}/assemblies` |
| keys `"sites"`, `"site"`, `"site_id"`, `"site_magnets"` | `"assemblies"`, `"assembly"`, `"assembly_id"`, `"assembly_magnets"` |
| `resource_type: "site"` | `resource_type: "assembly"` |

## Phases

### Phase 1 — Plural helper in `utils.py`

Every URL is built as `f"{api_server}/api/{mtype}s"` (~15 places), and
`get_history` reads `response[f"{otype}s"]`. With `"assembly"` this yields
`/api/assemblys`.

- Add a private helper `_plural(name)` (`"assembly"` → `"assemblies"`, otherwise
  append `s`) and use it for every URL (`mtype`, `dtype`, `otype`) and for the
  `get_history` response key.
- `get_history`: `mtype in ["part", "magnet", "site"]` → `"assembly"`; docstring
  `otype = site|record` → `assembly|record`.

→ verify: unit test `_plural("assembly") == "assemblies"`, `_plural("magnet") == "magnets"`.

### Phase 2 — Library rename

- `hoop_stress.py`, `inductances.py`: `msite_setup` → `assembly_setup`.

→ verify: both modules import with magnetsetup ≥ 0.1.1.

### Phase 3 — Object type rename and magnet-attach fix

- `site.py` → `assembly.py`: `create` and `status`; status calls hit
  `/api/assemblies/{id}/put_in_operation` and `/shutdown`.
- `cli.py`: `"site"` → `"assembly"` in the 7 `--mtype` choice lists, the create
  dispatch (`from .assembly import create as assembly_create`), the `run` check
  and its error message, and `object["site_magnets"]` → `object["assembly_magnets"]`.
- `magnet.py`: input key `"sites"` → `"assemblies"`, `mtype="site"` → `"assembly"`.
- `record.py`: `data["site"]` → `data["assembly"]`, `site_id` → `assembly_id`.
- `flow_params.py`, `hoop_stress.py`, `inductances.py`: `otype`/`mtype`
  `"site"` → `"assembly"`; `site["site"]["name"]` / `site["site_id"]` →
  `assembly["assembly"]["name"]` / `assembly["assembly_id"]`.

**Fix (pre-existing bug): attaching a magnet.**
magnetapi attaches magnets with
`add_data_to_object(mtype="site", dtype="magnet", data={"magnet_id": ...})`,
which POSTs to `/api/sites/{id}/magnets`. magnetdb has no POST on that path —
the only attach route is `POST /api/site_magnets` (used by the web frontend in
`siteService.js`). The failure goes unnoticed because `add_data_to_object` only
prints the error and returns `None`.

- In `assembly.py` (two call sites, in `create`) and `magnet.py` (one call site),
  replace the `add_data_to_object(...)` calls with a `POST /api/assembly_magnets`
  sending form data `assembly_id` and `magnet_id`.
- Do not add a matching route to magnetdb — the server side is correct.

→ verify: see Phase 4 test.

### Phase 4 — Tests, data and docs

- `tests/test_list.py`: `"site"` → `"assembly"`, `test_*_site` → `test_*_assembly`,
  imports from `python_magnetapi.assembly`.
- Extend the create test to check that the magnet is actually attached
  (`GET /api/assemblies/{id}/magnets` returns it) — this covers the attach fix.
- `tests/site.dat` → `tests/assembly.dat` (keys: `"magnets"` unchanged).
- README: `--mtype site` example → `--mtype assembly`.
- `old/simu_site.py`: rename too, or declare it out of scope.
- Bump the version; require `python-magnetsetup>=0.1.1`.

→ verify: `tests/test_list.py` passes against a magnetdb dev instance with Plan A applied.

## Release

Released together with Plan A (see its "Release order"). Older magnetapi
versions stop working once the new magnetdb is deployed.
