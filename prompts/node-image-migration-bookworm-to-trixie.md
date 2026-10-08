# Migration Plan: `node:18-bookworm` → `node:22-trixie`

**Date:** 2026-05-05 (completed 2026-05-06)  
**Branch:** `node22`  
**Scope:** `web/Dockerfile`, `web/Dockerfile-dev`, `web/package.json`, `web/package-lock.json`

---

## Context

Both web Dockerfiles previously used `node:18-bookworm` as their build base.
Node 18 reached End-of-Life on **2025-04-30**. The migration proceeded in two
stages on this branch:

1. **`node:18-bookworm` → `node:20-trixie`** — initial safe step; verified all
   packages are compatible and fixed a CSS minification regression.
2. **`node:20-trixie` → `node:22-trixie`** — enabled by the Vue CLI 4 → 5
   (Webpack 4 → 5) migration which eliminated the `--openssl-legacy-provider`
   requirement. Node 22 is the current Active LTS with security support until
   **April 2027**.

---

## Final State

| File | Value |
|------|-------|
| `web/Dockerfile` | `FROM node:22-trixie AS builder` |
| `web/Dockerfile-dev` | `FROM node:22-trixie AS builder` |
| `@vue/cli-service` | `~5.0.0` (Webpack 5) |
| ESLint | `^9.0.0` (flat config) |
| TailwindCSS | `^3.x` (PostCSS 8) |

---

## OS-Level Differences (Bookworm → Trixie)

| Component | Bookworm (old) | Trixie (current) | Impact |
|-----------|---------------|-----------------|--------|
| Debian | 12 | 13 | None for the JS stack |
| glibc | 2.36 | 2.41 | Backwards-compatible; no recompilation needed |
| OpenSSL | 3.0.x | 3.4.x | Both are OpenSSL 3 |
| Node.js | 18.x | 22.x | All packages verified compatible |
| apt packages | Bookworm | Trixie | `apt-utils`, `dialog`, `sudo` stable across releases |

---

## Migration Steps

### Step 1 — Update `web/Dockerfile` and `web/Dockerfile-dev` to `node:20-trixie` ✅

```diff
-FROM node:18-bookworm AS builder
+FROM node:20-trixie AS builder
```

### Step 2 — Fix CSS minification failure (`js-yaml` incompatibility) ✅

**Root cause:** The global `"js-yaml": "^4.1.0"` override forced `cosmiconfig`
and `svgo` onto js-yaml 4, which removed the `yaml.safeLoad` API they depend on.

**Fix:** Added nested overrides in `web/package.json`:

```json
"cosmiconfig": { "js-yaml": "^3.14.1" },
"svgo":        { "js-yaml": "^3.14.1" }
```

### Step 3 — Vue CLI 4 → 5 (Webpack 4 → 5) ✅

Required to eliminate `--openssl-legacy-provider` and unblock Node 22.
See `prompts/vue-cli-4-to-5-migration.md` for full details.

Key changes: `@vue/cli-*` bumped to `~5.0.0`, TailwindCSS 2 → 3 (PostCSS 8),
`babel-eslint` → `@babel/eslint-parser`, removed `--openssl-legacy-provider`
from scripts and Dockerfiles, webpack `resolve.fallback` for `stream`/`assert`.

### Step 4 — ESLint 8 → 9 with flat config ✅

`eslint` bumped to `^9.0.0`, `eslint-plugin-vue` to `^10.0.0`, `eslintConfig`
section in `package.json` replaced by `web/eslint.config.js` (flat config).
`lint` script changed from `vue-cli-service lint` to `eslint src/` directly.
`lintOnSave: false` added to `vue.config.js`.

### Step 5 — Update Dockerfiles to `node:22-trixie` ✅

```diff
-FROM node:20-trixie AS builder
+FROM node:22-trixie AS builder
```

### Step 6 — Build and verify ✅

| Check | Result |
|-------|--------|
| `npm run lint` | ✅ No errors |
| `npm run build` | ✅ Clean (warnings: bundle size only) |
| `npm run serve` | ✅ Compiled successfully |
| Browser smoke test | ✅ All views, forms, charts, Monaco editor |

---

## Rollback

Restore both `FROM` lines and the associated package changes from git:

```bash
git checkout -- web/Dockerfile web/Dockerfile-dev \
                web/package.json web/package-lock.json \
                web/tailwind.config.js web/vue.config.js
rm -rf web/node_modules
docker run --rm -v $(pwd)/web:/app -w /app node:20-trixie npm install
```

The `node:18-bookworm` and `node:20-trixie` images remain available in the
Docker Hub registry and local Docker cache.

---

## Long-Term Recommendations

| Item | Priority | Status |
|------|----------|--------|
| Upgrade `@vue/cli-service` 4.x → 5.x (Webpack 5) | High | ✅ Done |
| Replace `babel-eslint` with `@babel/eslint-parser` | Medium | ✅ Done |
| Upgrade ESLint 6 → 9 with flat config | Medium | ✅ Done |
| Upgrade PostCSS 7 → 8 + TailwindCSS 2 → 3 | Medium | ✅ Done |
| Replace `Vue.filter` with global properties (Vue 3 prep) | Medium | ✅ Done |
| Vue 2 → Vue 3 migration | Low (long-term) | 🔲 Pending |
| Consider Vite as alternative to Vue CLI 5 | Low | 🔲 Pending |
