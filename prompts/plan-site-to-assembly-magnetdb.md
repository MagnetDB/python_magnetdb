# Plan A — python_magnetdb: rename `Site` → `Assembly`

Status: planned (2026-10-12)
Follow-up: [plan-site-to-assembly-magnetapi.md](plan-site-to-assembly-magnetapi.md)

## Context

The `msite_to_assembly` branches of the submodules renamed the "MSite" concept:

- **python_magnetgeo** (commit `0ee0d80`): module `MSite.py` → `Assembly.py`,
  class `MSite` → `Assembly`, YAML tag `"MSite"` → `"Assembly"`.
  Kept for compatibility: `MSite = Assembly` alias, and legacy `!<MSite>` YAML /
  `"__classname__": "MSite"` JSON still load as `Assembly`. New dumps write
  `!<Assembly>`. `python_magnetgeo.MSite` (module) no longer exists.
- **python_magnetsetup** (commits `1131649`, `b79632b`): `msite_setup` →
  `assembly_setup` (in `ana.py` and `setup.py`), `msite_simfile` →
  `assembly_simfile`. **No Python alias.** CLI `--msite` → `--assembly` (hidden
  `--msite` alias kept). Build backend moved from poetry-core to setuptools,
  version 0.1.1.

Neither submodule uses "site" as an identifier; `assembly_setup` dispatches on
the config dict shape (`"geom"` key or not). magnetsetup's CLI help
(`--assembly "Assembly name from magnetdb"`) already assumes magnetdb names the
concept "assembly".

## Decisions

- magnetdb's `Site` concept is renamed `Assembly`; `SiteMagnet` → `AssemblyMagnet`.
- **Hard cut**: no backward-compatible `/api/sites*` or `/api/site_magnets*`
  routes, no `resource_type == "site"` alias. magnetdb and python_magnetapi are
  released together.
- `to_duckdb/` is out of scope (to be removed).
- python_magnetdb itself still uses poetry (`poetry-core` backend, `poetry.lock`,
  `trixie-poetry-2.4.0` images).

## Scope

| Area | Items |
|---|---|
| Models | `Site` → `Assembly` (table `sites` → `assemblies`); `SiteMagnet` → `AssemblyMagnet` (table `site_magnets` → `assembly_magnets`, field `site` → `assembly`) |
| FK `site` | `Record` (non-null), `Simulation`, `CadAttachment`, `MeshAttachment` → `assembly` (`site_id` → `assembly_id`) |
| `Simulation` | `resource_type` property returns `'sites'` (computed, not stored) |
| API | `routes/api/sites.py` (11 endpoints), `site_magnets.py`, `web.py`; `resource_type == "site"` in simulations, visualisations, cad_attachments, mesh_attachments; response keys `"sites"`, `"site"`, `"site_magnets"` (home, magnets, parts, serializers) |
| Actions | `generate_site_config`, `generate_site_directory`, `get_site_data`, `object_geometries`, `run_simulation_setup` |
| Seeds | `crud.create_site`, `query_site`, ~10 `seed-*.py` scripts |
| Frontend | `views/sites/*` (incl. `AttachMagnetToSiteModal`), `siteService.js`, `router.js` `/sites` routes, ~10 other views, `__tests__/router.spec.js` |
| Tests/docs | `tests/test_site_geometry_config.py`, `tests/test_yaml_json_native.py`, `tests/test_yaml_json_conversion.py`, README, `migrations.md`, `TODOs.md`, `prompts/prompt-verify-magnetrun-magnettools.md` |

Library-facing breakages (fail at import once submodules are bumped):

- `python_magnetdb/models/site.py`: `from python_magnetgeo.MSite import MSite`
- `python_magnetdb/actions/object_geometries.py`: `from python_magnetsetup.ana import msite_setup`

Test breakages:

- `test_site_geometry_config.py` asserts `__classname__ == "MSite"` and `"MSite"` in YAML.
- `test_yaml_json_native.py` / `test_yaml_json_conversion.py`: `("msite1.yaml", "MSite")`
  — the loaded object is now `Assembly`.

Data: `data/cad/*.yaml` and `data/new-geometries/msite_gmshaxidata.yaml` use
`!<MSite>`; they still load via the legacy constructor, so nothing is needed now.

## Phases

### Phase 0 — Baseline and submodules

1. Run `pytest tests/` on the current submodule commits; save the results.
2. Check out `origin/msite_to_assembly` in **both** `python_magnetgeo` and
   `python_magnetsetup` (magnetsetup imports `python_magnetgeo.Assembly`).
3. `poetry lock` (magnetsetup is now 0.1.1, setuptools backend).

→ verify: `python -c "from python_magnetgeo import Assembly; from python_magnetsetup.ana import assembly_setup"`;
magnetsetup `templates/` present in the installed package (path dep is not editable).

### Phase 1 — Library alignment

- `models/site.py`: import `Assembly` from `python_magnetgeo.Assembly`,
  `MSite(...)` → `Assembly(...)` in both properties; update docstrings.
- `actions/object_geometries.py`: `msite_setup` → `assembly_setup`.

→ verify: `python manage.py check`.

### Phase 2 — Models and migration

1. `models/site.py` → `models/assembly.py`, `models/site_magnet.py` →
   `models/assembly_magnet.py`; rename classes, `db_table`, update `models/__init__.py`.
2. FK `site` → `assembly` on `AssemblyMagnet`, `Record`, `Simulation`,
   `CadAttachment`, `MeshAttachment`; `Simulation.resource_type` `'sites'` → `'assemblies'`.
3. Reverse accessors: `sitemagnet_set` → `assemblymagnet_set` (serializers, model properties).
4. Hand-write `0024_rename_site_to_assembly.py` with renames only (do not let
   `makemigrations` guess — it may emit delete+create):
   - `RenameModel("Site", "Assembly")`, `RenameModel("SiteMagnet", "AssemblyMagnet")`
   - `AlterModelTable`: `sites` → `assemblies`, `site_magnets` → `assembly_magnets`
   - `RenameField(site → assembly)` on the five models

→ verify: on a copy of the production dump, `migrate`, row counts unchanged,
`migrate python_magnetdb 0023` (rollback), `migrate` again.

### Phase 3 — Backend

- `routes/api/sites.py` → `assemblies.py`: `/api/assemblies/...` (11 endpoints).
- `routes/api/site_magnets.py` → `assembly_magnets.py`: `/api/assembly_magnets`,
  form field `site_id` → `assembly_id`.
- `/api/magnets/{id}/sites` → `/api/magnets/{id}/assemblies`; same for
  `/api/parts/{id}/sites`.
- Response keys: `"sites"` → `"assemblies"`, `"site"` → `"assembly"`,
  `"site_magnets"` → `"assembly_magnets"` (home, magnets, parts, serializers incl.
  the `sitemagnet_set` remapping).
- `resource_type == "site"` → `"assembly"` in simulations, visualisations,
  cad_attachments, mesh_attachments.
- Actions: `generate_site_config`, `generate_site_directory`, `get_site_data`,
  `run_simulation_setup` → `assembly` names.
- Seeds: `crud.create_site` / `query_site` and ~10 seed scripts.
- Remove the old routes — no aliases.

→ verify: pytest; API round-trip: create assembly → attach magnet → put in
operation → simulate → delete.

### Phase 4 — Frontend

- `views/sites/` → `views/assemblies/` (`AttachMagnetToSiteModal` → `AttachMagnetToAssemblyModal`).
- `siteService.js` → `assemblyService.js`.
- Routes `/sites*` → `/assemblies*`.
- ~10 other views (home, magnets/show, records, simulations, visualisations, `App.vue`), `router.spec.js`.

→ verify: frontend tests; manual click-through.

### Phase 5 — Tests and docs

- Update the three test files (expect `"Assembly"`, use `assembly1.yaml`,
  rename `test_msite_*` → `test_assembly_*`).
- Add a test loading legacy `msite1.yaml` → asserts an `Assembly` instance.
- README, `migrations.md`, `TODOs.md`, changelog entry flagging the **breaking API change**.

### Later (optional)

Convert `!<MSite>` → `!<Assembly>` in `data/` and in any stored site YAML before
magnetgeo removes the legacy loader ("after one release").

## Risks

- The submodule branches carry more than the rename: ~28 other magnetgeo commits
  (ring/helix tolerance, hcuts, validation…) and ~15 magnetsetup commits
  (`ana.py`/`setup.py` rewrites, packaging change). Phase 0 baseline isolates
  their fallout; merging the branches upstream first is cleaner.
- magnetsetup has no `msite_setup` alias, so Phase 0 and Phase 1 must land
  together, and python_magnetapi breaks until Plan B lands.

## Noticed, not in scope

- `routes/api/site_magnets.py`: `Site.objects.get(...)` raises `DoesNotExist`
  instead of returning `None`, so the `if not site:` 404 checks are dead and a
  bad id yields a 500.

## Release order

1. Merge magnetgeo and magnetsetup branches upstream.
2. Merge Plan A and Plan B.
3. Deploy magnetdb (runs migration) and the new python_magnetapi together; older
   magnetapi clients stop working from then on.
