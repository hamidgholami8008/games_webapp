# GameDeck

A personal PC-first gaming dashboard. One FastAPI process serves a built React application and runs bounded background jobs. SQLite holds the canonical catalog, source records, news clusters, watchlist, corrections, and sync state.

## Run with Docker Compose

1. On a new installation, optionally copy `.env.example` to `.env` and fill in the server credentials. Keep an existing `.env` in place.
2. Run `docker compose up -d --build` from the directory containing `compose.yaml`.
3. Open [GameDeck](http://127.0.0.1:8000). Initial results appear progressively during the first sync. Subsequent visits read saved data immediately.

Use `docker compose ps` to check health. Stop with `docker compose stop` and resume with `docker compose start`. After changing environment variables, use `docker compose up -d` to recreate the service. The named volume `gamedeck-data` survives container rebuilds. Removing that volume erases the library, settings, and manual decisions. For a consistent offline backup, stop the service, run `docker compose cp gamedeck:/srv/data ./gamedeck-backup`, and start the service again. Keep backups private.

The default host binding is loopback. The app has no user accounts. For remote use, provide access control and HTTPS in front of it and preserve the original host and scheme. Keep a single Uvicorn worker so only one scheduler runs.

| Variable | Purpose |
| --- | --- |
| `IGDB_CLIENT_ID`, `IGDB_CLIENT_SECRET` | [Twitch app credentials for IGDB](https://api-docs.igdb.com/). Used on the server to obtain a short-lived access token. |
| `RAWG_API_KEY` | Optional [RAWG](https://rawg.io/apidocs) enrichment and Metacritic scores. |
| `GAMEDECK_PORT` | Optional host port for Compose, default 8000. |
| `GAMEDECK_DB` | Native Python runs can override the default `data/gamedeck.db` path. |

Steam, RSS, and public listing discovery can run without keys. No credential entry form exists in the frontend. The root `.env` is excluded from Git and Docker build context. Never use `VITE_` variables for secrets. Avoid sharing expanded Compose configuration or container inspection output, which can include environment values.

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

RSS adapters use cache validators and content signatures. Listing adapters independently check publisher rules and one public index per run. Par30Games also inspects up to three permitted new or changed listing pages. Only text metadata and original listing links are kept. The application does not retrieve game archives, installers, or download parts. Access challenges are reported in Settings. Listings are limited to what publishers expose. A publisher can block access or change their markup.

Stored metadata stays accessible when providers fail. Artwork loads directly from remote image hosts and trailers use privacy-enhanced YouTube embeds. Networks that block those hosts may show a fallback or unavailable video. Game matching and headline grouping are heuristic. Ambiguous source matches can require a manual correction.

## Native development

Use Python 3.12 and Node 22. The native database is separate from the Compose volume. Stop the container first if using the same port.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest ruff
npm --prefix frontend ci
npm --prefix frontend run build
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
