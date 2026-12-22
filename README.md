# GameDeck

A personal PC-first gaming dashboard. [Open GameDeck](https://hamidgholami8008.github.io/games_webapp/) on GitHub Pages. One FastAPI process on the VPS handles authentication, API requests, scheduled jobs and a fallback copy of the interface. SQLite holds the canonical catalog, source records, news clusters, watchlist, corrections, and sync state.

## Run with Docker Compose

1. On a new installation, optionally copy `.env.example` to `.env` and fill in the server credentials. Keep an existing `.env` in place.
2. Run `docker compose build`. Before the first start, including an upgrade from the original anonymous dashboard, run `docker compose run --rm --no-deps gamedeck python -m app.auth --username admin`. Choose your username in that command. The password prompt is hidden.
3. Run `docker compose up -d --no-build` and sign in at [GameDeck](http://127.0.0.1:8000). Initial results appear progressively during the first sync. Subsequent visits read saved data immediately.

Use `docker compose ps` to check health. Stop with `docker compose stop` and resume with `docker compose start`. After changing environment variables, use `docker compose up -d` to recreate the service. The named volume `gamedeck-data` survives container rebuilds. Removing that volume erases the library, settings, and manual decisions. For a consistent offline backup, stop the service, run `docker compose cp gamedeck:/srv/data ./gamedeck-backup`, and start the service again. Keep backups private.

The host binding is loopback. Remote use requires an HTTPS reverse proxy that overwrites Host, X-Forwarded-Proto and X-Real-IP. Set `GAMEDECK_ORIGIN` before exposing the service. Keep a single Uvicorn worker so only one scheduler runs.

| Variable | Purpose |
| --- | --- |
| `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET` | [Twitch app credentials for IGDB](https://api-docs.igdb.com/). Used on the server to obtain a short-lived access token. |
| `RAWG_API_KEY` | Optional [RAWG](https://rawg.io/apidocs) enrichment and Metacritic scores. |
| `GAMEDECK_PORT` | Optional host port for Compose, default 8000. |
| `GAMEDECK_ORIGIN` | Exact public HTTPS origin without a path. Enables Secure, host-only cookies. Leave empty for loopback HTTP. |
| `GAMEDECK_ALT_ORIGIN` | Optional second HTTPS origin for the same account. Requires the primary origin. Each hostname has a separate sign-in cookie. |
| `GAMEDECK_PAGES_ORIGIN` | Optional exact frontend origin, such as `https://hamidgholami8008.github.io`. Do not include the repository path. Requires a separate primary HTTPS origin. |
| `GAMEDECK_IMAGE` | Docker image tag. The VPS updater manages this in the deployment directory. |
| `GAMEDECK_DB` | Native Python runs can override the default `data/gamedeck.db` path. |

Steam, RSS, and public listing discovery can run without keys. Provider credentials stay server-side. The root `.env` is excluded from Git and Docker build context. Never use `VITE_` variables for secrets. Avoid sharing expanded Compose configuration or container inspection output, which can include environment values.

## Sign-in and recovery

The only account is created from the command line. The service refuses to start without an account. There is no registration flow. Use **Settings → Account** with your current password to change your username or set a 12–256 character password. Saving issues a fresh session and invalidates all prior sessions. Log out from the header or Account tab. Sessions expire after 30 days and survive restarts. Passwords are hashed with Argon2id. SQLite stores only digests of the random session tokens.

If locked out, stop the service with `docker compose stop gamedeck`, then run `docker compose run --rm --no-deps gamedeck python -m app.auth --username admin --reset` and `docker compose up -d --no-build`. This replaces the account credentials and revokes existing sessions. Use the directory containing the active Compose file and its private environment file.

## Publish the frontend

Select **Settings → Pages → GitHub Actions**. The [Pages workflow](.github/workflows/pages.yml) publishes only `frontend/dist` after frontend changes on main. To rebuild on demand, use **Actions → Publish GameDeck → Run workflow**. For a different project path, change the Pages base in `frontend/vite.config.ts`. Static links use hash routing so reloading a game page works without server redirects.

The public API location defaults to `https://game-deck.duckdns.org`. To move it, set the Actions repository variable `GAMEDECK_API_ORIGIN` to the new HTTPS origin, match it with `GAMEDECK_ORIGIN` on the VPS, then redeploy both. Never put secrets into this variable. For a local Pages build, set `VITE_API_ORIGIN` to that same public origin and run `npm --prefix frontend run build:pages`.

The static site contains no private data. The browser contacts the API directly and needs network access to both sites. Only the configured Pages origin can read authenticated responses across origins. CORS trusts the full origin, so keep other projects published under that same GitHub Pages host trusted. The Pages session uses a separate Secure, HttpOnly, partitioned cookie. Browsers that block it can still sign in on the [VPS frontend](https://game-deck.duckdns.org/).

## Update the deployed VPS

Sign in to the VPS as the deployment user and run the following command from any directory.

```bash
~/gamedeck/update.sh
```

The executable links to [deploy/update.sh](deploy/update.sh) in the private `~/gamedeck/repo` checkout. It fetches GitHub main with the server's read-only deploy key and requires a clean fast-forward. The active Compose file and mode-600 environment file live one directory above the checkout. The script keeps the old service running during the build, limits each build step to 640 MiB and 0.65 CPU, and skips builds when the deployed revision matches. It uses the installed Docker Buildx with resource limits and requires 800 MiB available RAM and 2 GiB free disk before starting a new build.

During the short switch it stops only GameDeck, makes an integrity-checked SQLite snapshot at `/srv/data/pre-update.db` in the named volume, upgrades the application and checks HTTPS, login redirects and anonymous API denial. A failed switch triggers restoration of the previous image, Compose file and database. Keep independent backups because this snapshot shares the production volume. Check status with `cd ~/gamedeck && docker compose ps`. Use a persistent terminal session for long builds.

Each Nginx site forwards its own fixed Host to loopback port 4182. Certbot uses webroot validation and the existing systemd timer and Nginx reload hook. [deploy/setup-https.sh](deploy/setup-https.sh) sets up one of these hostnames once and refuses to overwrite an existing site. Normal updates do not need sudo, certificate changes or Nginx reloads.

The updater checks each configured site through local Nginx, including the TLS certificate and the login guard. To test the network path from another device, open [the health endpoint](https://game-deck.duckdns.org/healthz) there. A working connection returns `{"ok":true}` without signing in.

## Using the dashboard

- **Discover** ranks recent launches from the last 90 days by community interest, PC availability, recency, and review coverage. Upcoming games use IGDB interest and Steam wishlist or upcoming charts. Dates favor the PC launch. Unconfirmed release windows remain approximate.
- **Scores** in colored squares come from explicit Metacritic fields on RAWG or Steam. Star badges show IGDB user scores, falling back to IGDB critics. Hover for the source. Detail pages separate all three scales. Missing values appear as a dash. Steam review percentages and player counts are snapshots.
- **News** groups similar headlines within six days. Ranking uses independent coverage, available comment counts, game relevance, recency, and watchlist matches. Open any source link to read the original. Eurogamer and GameSpot review feeds also appear on related game pages.
- **Library** searches every saved title and its aliases using SQLite FTS5. Use `/` or Ctrl/Cmd+K for quick search. Genre, platform, release period, ordering, and pagination work on the local catalog. Missing scores sort last.
- **Watchlist** gives selected games priority in rotating refreshes. Settings can boost their news and restrict discovery shelves to PC.
- **Settings → Sources** shows each job's last successful check, update count, health, and interval. Edit an interval in minutes and press Enter or leave the field. The header refresh queues enabled, configured jobs. The per-source refresh updates just one job. A successful conditional check can return zero changes.
- **Settings → Corrections** lists source records including unmatched posts. Search by title or identifier. Use Correct to assign one to a game, ignore it, split an incorrectly merged game, or return to automatic matching. Each override is persisted by source and external ID. A game must retain at least one catalog record.

## Data boundaries

IGDB supplies game identity, company information, genres, releases, covers, trailers and relationships. Steam Store enrichment uses public store responses, charts, and [current player counts](https://partner.steamgames.com/doc/webapi/ISteamUserStats#GetNumberOfCurrentPlayers). Some Steam store endpoints are undocumented and can change. IGDB and Steam recheck bounded discovery windows and rotate older identifiers. Each pass only enriches a subset of the archive. Steam and listing discoveries can gain IGDB matches on the next catalog pass.

RSS adapters use cache validators and content signatures. Listing adapters independently check publisher rules. VGDL and Downloadha use permitted publisher sitemaps and verify article pages against game titles and aliases. Par30Games also inspects up to three permitted new or changed listing pages. Only text metadata and original listing links are kept. The application does not retrieve game archives, installers, or download parts. Access challenges are reported in Settings.

Select **Find Download Links** on a game to check VGDL and Downloadha. Each enabled source reports separately. The search covers a bounded portion of the publishers’ indexes, so an empty result does not rule out an older listing. A search can run for one game at a time with a five-second pause between games and a two-minute cooldown per game. Saved links remain available if a site fails. Scheduled scans continue independently.

Stored metadata stays accessible when providers fail. Artwork loads directly from remote image hosts and trailers use privacy-enhanced YouTube embeds. Networks that block those hosts may show a fallback or unavailable video. Game matching and headline grouping are heuristic. Ambiguous source matches can require a manual correction.

## Native development

Use Python 3.12 and Node 22. The native database is separate from the Compose volume. Stop the container first if using the same port.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest ruff
npm --prefix frontend ci
npm --prefix frontend run build
.\.venv\Scripts\python.exe -m app.auth --username admin
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log
```

For hot reload, run `npm --prefix frontend run dev` in a second terminal and use the Vite URL. Vite forwards API requests to port 8000. Node is only required for development and building assets.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check app tests migrations
.\.venv\Scripts\ruff.exe format --check app tests migrations
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\alembic.exe check
npm --prefix frontend run build
```

The test suite uses isolated SQLite databases and offline provider responses. Alembic runs automatically at startup. The initial migration creates FTS5 triggers on inserts, title or metadata changes, and deletes. The application has no dependency on the Telegram bot.

UI components in `frontend/src/components/ui` are adapted from [shadcn/ui](https://ui.shadcn.com/). Inter and Space Grotesk are bundled locally through Fontsource.
