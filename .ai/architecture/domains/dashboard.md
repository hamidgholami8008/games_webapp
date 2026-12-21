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
checked: 2026-12-21 working-tree
sources: app/main.py (guard, authorize), app/auth.py (initialize, validate_session, edit), migrations/versions/0002_account.py, frontend/src/auth.tsx (SessionGate), tests/test_auth.py, compose.yaml, deploy/update.sh

Middleware requires a valid server-side session before private route handlers or request validation. The login page, assets, sign-in POST and health check remain public. The sole account is provisioned offline. Changing credentials revokes all old sessions. The browser only receives an opaque cookie and the username. An HTTPS origin activates the Secure cookie and controls write-origin checks. The Nginx site must overwrite the forwarded IP.

The VPS updater separates a clean main checkout from the live Compose configuration, secrets and named SQLite volume. It pins images by commit and keeps the previous database snapshot for rollback. Health checks use /healthz because /api/status is private.
