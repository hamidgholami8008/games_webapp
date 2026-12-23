# Dashboard
status: verified
checked: 2026-12-21 working-tree
sources: app/main.py (lifespan, correct), app/db.py (migrate, writer), app/sync.py (Scheduler), app/matching.py (ingest_game, correct, relink, ingest_news), app/queries.py (dashboard, library), migrations/versions/0001_initial.py, tests/test_app.py, frontend/src/main.tsx (App), compose.yaml

A single FastAPI lifespan migrates SQLite, registers missing source defaults and starts a three-thread worker pool. Running extra web workers duplicates scheduling. The React build is served directly from frontend/dist. The browser polls local job status and refreshes views when the revision changes. Only the server reads provider secrets.

Jobs snapshot inputs, perform HTTP requests outside database transactions, and commit short batches under a process-local writer lock. WAL permits concurrent reads. A failed job keeps its last successful cursor, so retries may replay committed batches. Provider IDs and canonical URLs make this idempotent. Catalog adapters live in app/catalog.py, feed and listing adapters in app/feeds.py. Shared throttling and retries live in app/http.py.

Game.data is a materialized view over provider records. Source identity, IGDB parent relationships, compatible aliases and manual pins govern matches. Corrections can move records and rebuild both games. Listing variants belong to a publisher post and can stay unassigned. The session-local matching index lasts for one transaction. Game title and alias changes update game_search through SQLite triggers. FTS5 shadow tables are excluded from Alembic autogeneration.

News stores each URL and its cluster representative independently. Queries rank clusters locally and retain source attribution. The UI distinguishes IGDB user and critic ratings from Metacritic in cards and details.

## Sign-in and deployment
status: verified
checked: 2026-12-22 working-tree
sources: app/main.py (guard, authorize), app/auth.py (pages_origins, validate_session, edit), frontend/src/auth.tsx (SessionGate), frontend/src/lib/api.ts (api), tests/test_pages.py, compose.yaml, deploy/update.sh, .github/workflows/pages.yml

Middleware requires a valid server-side session before private route handlers or request validation. The login page, assets, sign-in POST and health check remain public. The sole account is provisioned offline. Changing credentials revokes all old sessions. The browser only receives an opaque cookie and the username. An HTTPS origin activates the Secure cookie and controls write-origin checks. The Nginx site must overwrite the forwarded IP.

The VPS updater separates a clean main checkout from the live Compose configuration, secrets and named SQLite volume. It pins images by commit and keeps the previous database snapshot for rollback. Health checks use /healthz because /api/status is private.

The Pages build uses a project subpath, hash routes and an explicit HTTPS API origin. The VPS build keeps history routing and same-site cookies. Cross-site requests use a separate partitioned HttpOnly cookie. The Pages origin is allowed only on the primary API host. The site and API deploy independently.

## Manual listing discovery
status: verified
checked: 2026-12-22 working-tree
sources: app/sync.py (Scheduler.download_links, _download), app/feeds.py (find_downloads), frontend/src/detail.tsx (Availability), tests/test_downloads.py

POST starts a bounded search. GET reads per-source progress. Workers share the scheduler pool and source locks, with transient cooldowns. Only verified listings persist via the ordinary matching path. Manual searches leave the scheduled cursor untouched.

## Cloudflare API proxy
status: verified
checked: 2026-12-23 working-tree
sources: worker/src/index.mjs (handle), worker/wrangler.jsonc, worker/test/proxy.test.mjs, worker/verify.mjs

The independently deployed Worker accepts only Pages API calls and public health checks. It forwards the exact Pages Origin and the host-only Pages session to the fixed primary HTTPS host. FastAPI keeps sole ownership of login and session state. The Worker handles preflight locally, disables caching and never follows upstream redirects. A Worker hostname change requires a fresh login.
