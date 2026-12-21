import { useContext, useState } from "react";
import {
  ArrowUpRight,
  Bookmark,
  CheckCircle2,
  CircleAlert,
  CircleDashed,
  Database,
  GitMerge,
  RefreshCw,
  Search,
  Settings2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import {
  Dashboard,
  ago,
  api,
  date,
  href,
  message,
  useData,
  useDebounce,
  type Assignment,
  type LibraryData,
  type Source,
} from "./lib/api";
import { Empty, Heading } from "./cards";
import { AccountSettings } from "./auth";

function SourceRow({ source: s }: { source: Source }) {
  const { updated, refresh, notify } = useContext(Dashboard);
  const [interval, set] = useState(String(s.interval));
  async function save(enabled: boolean, minutes: number) {
    if (!Number.isInteger(minutes) || minutes < 5 || minutes > 10080) {
      set(String(s.interval));
      notify("Choose 5 to 10,080 minutes");
      return;
    }
    try {
      await api("sources/" + s.slug, "PUT", { interval: minutes, enabled });
      updated();
      notify(s.name + " settings saved");
    } catch (e) {
      set(String(s.interval));
      notify(message(e));
    }
  }
  return (
    <div className="source-row">
      <div>
        <b>{s.name}</b>
        <div
          title={
            s.last_success
              ? "Last success · " +
                new Date(s.last_success * 1000).toLocaleString()
              : ""
          }
          className={"minor " + (s.error ? "warn" : "")}
        >
          {s.error ? (
            <CircleAlert />
          ) : s.last_success ? (
            <CheckCircle2 />
          ) : (
            <CircleDashed />
          )}
          {!s.configured
            ? s.slug === "rawg"
              ? "Set RAWG_API_KEY in .env"
              : "Set IGDB credentials in .env"
            : !s.enabled
              ? "Paused"
              : s.running
                ? "Syncing…"
                : (s.error ? s.error + " · " : s.count + " updates · ") +
                  ago(s.last_success)}
        </div>
      </div>
      <label className="minutes">
        <input
          type="number"
          aria-label={s.name + " interval in minutes"}
          min="5"
          max="10080"
          value={interval}
          onChange={(e) => set(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") e.currentTarget.blur();
          }}
          onBlur={() => {
            if (String(s.interval) !== interval)
              save(s.enabled, Number(interval));
          }}
        />{" "}
        min
      </label>
      <button
        className="icon-btn"
        title={"Sync " + s.name}
        aria-label={"Sync " + s.name}
        onClick={() => refresh(s.slug)}
        disabled={s.running || !s.configured || !s.enabled}
      >
        <RefreshCw className={s.running ? "animate-spin" : ""} />
      </button>
      <Switch
        checked={s.enabled}
        aria-label={"Enable " + s.name}
        onCheckedChange={(v) => save(v, s.interval)}
      />
    </div>
  );
}

function EditRecord({
  record: r,
  close,
}: {
  record: Assignment;
  close: () => void;
}) {
  const { updated, notify } = useContext(Dashboard);
  const [q, set] = useState(r.title);
  const [target, pick] = useState<number>();
  const [error, warn] = useState("");
  const { data } = useData<LibraryData>(
    "games?limit=12&q=" + encodeURIComponent(useDebounce(q)),
  );
  async function save(action: string) {
    try {
      await api("records/" + r.id, "PUT", { action, game_id: target });
      updated();
      notify("Match updated");
      close();
    } catch (e) {
      warn(message(e));
    }
  }
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className="panel-dialog">
        <DialogTitle>Correct match</DialogTitle>
        <DialogDescription>
          Choose the game that owns “{r.title}” from {r.source}. This choice
          takes priority over automatic matching.
        </DialogDescription>
        <div className="search-input">
          <Search />
          <input
            aria-label="Find target game"
            placeholder="Find target game"
            value={q}
            onChange={(e) => {
              set(e.target.value);
              pick(undefined);
            }}
          />
        </div>
        <div className="results">
          {data?.items.map((g) => (
            <button
              key={g.id}
              aria-pressed={g.id === target}
              onClick={() => pick(g.id)}
            >
              <b>{g.title}</b>
              <span>
                {date(g.release_date || g.release_label)} · #{g.id}
              </span>
            </button>
          ))}
          {!data?.total && <p>No matching games. Try a shorter search.</p>}
        </div>
        {error && <p className="warn">{error}</p>}
        <div className="flex flex-wrap gap-2">
          <Button disabled={!target} onClick={() => save("assign")}>
            Save match
          </Button>
          {r.manual && (
            <Button variant="secondary" onClick={() => save("reset")}>
              Use automatic
            </Button>
          )}
          {r.kind === "game" && (
            <Button variant="secondary" onClick={() => save("split")}>
              Split into own game
            </Button>
          )}
          <Button variant="secondary" onClick={() => save("block")}>
            Ignore record
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

function Corrections() {
  const { status } = useContext(Dashboard);
  const [q, setQ] = useState("");
  const [source, setSource] = useState("");
  const [view, setView] = useState("");
  const [offset, setOffset] = useState(0);
  const [editing, edit] = useState<Assignment>();
  const { data, error } = useData<{ items: Assignment[]; more: boolean }>(
    "records?" +
      new URLSearchParams({
        q: useDebounce(q),
        view,
        source,
        offset: String(offset),
      }),
  );
  return (
    <section>
      <Heading icon={<GitMerge />}>Manual corrections</Heading>
      <div className="filters corrections">
        <div className="search-input">
          <Search />
          <input
            placeholder="Game title or source ID"
            aria-label="Find source record"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
          />
        </div>
        <select
          aria-label="Source"
          value={source}
          onChange={(e) => {
            setSource(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All sources</option>
          {status?.sources
            .filter(
              (s) =>
                ["Catalog", "Listings"].includes(s.group) || s.slug === "rawg",
            )
            .map((s) => (
              <option key={s.slug} value={s.slug}>
                {s.name}
              </option>
            ))}
        </select>
        <select
          aria-label="Match type"
          value={view}
          onChange={(e) => {
            setView(e.target.value);
            setOffset(0);
          }}
        >
          <option value="">All records</option>
          <option value="unmatched">Unmatched</option>
          <option value="manual">Manual</option>
        </select>
      </div>
      {error && <Empty>{error}</Empty>}
      <div className="panel">
        {data?.items.map((r) => (
          <div key={r.id} className="record">
            <div>
              <b dir="auto">{r.title}</b>{" "}
              {r.url && (
                <a
                  aria-label="Open source"
                  href={href(r.url)}
                  rel="noreferrer"
                  target="_blank"
                >
                  <ArrowUpRight className="inline" size={14} />
                </a>
              )}
              <div className="minor">
                {r.source} · {r.external_id}
              </div>
            </div>
            <div>
              <span className="minor">{r.manual ? "Manual" : "Automatic"}</span>{" "}
              {r.canonical || (r.manual ? "Ignored" : "Unmatched")}
            </div>
            <Button variant="secondary" size="sm" onClick={() => edit(r)}>
              Correct
            </Button>
          </div>
        ))}
        {data && !data.items.length && <p>No records found.</p>}
      </div>
      <div className="pagination">
        <Button
          disabled={!offset}
          variant="secondary"
          onClick={() => setOffset(offset - 20)}
        >
          Previous
        </Button>
        {1 + offset / 20}
        <Button
          disabled={!data?.more}
          variant="secondary"
          onClick={() => setOffset(offset + 20)}
        >
          Next
        </Button>
      </div>
      {editing && <EditRecord record={editing} close={() => edit(undefined)} />}
    </section>
  );
}

export function Settings() {
  const { status: s, refresh, updated, notify } = useContext(Dashboard);
  const [tab, select] = useState("Sources");
  async function save(key: string, value: boolean) {
    try {
      await api("preferences", "PUT", {
        pc_only: s?.pc_only,
        prioritize_watchlist: s?.prioritize_watchlist,
        [key]: value,
      });
      updated();
      notify("Preferences saved");
    } catch (e) {
      notify(message(e));
    }
  }
  if (!s) return <div className="loading" />;
  return (
    <article className="settings page">
      <Heading
        icon={<Settings2 />}
        right={
          <Button
            variant="secondary"
            disabled={!!s.running}
            onClick={() => refresh()}
          >
            <RefreshCw className={s.running ? "animate-spin" : ""} />
            {s.running ? "Syncing…" : "Refresh all"}
          </Button>
        }
      >
        Settings
      </Heading>
      <div className="tabs">
        {["Sources", "Preferences", "Corrections", "Account"].map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => select(t)}>
            {t}
          </button>
        ))}
      </div>
      {tab === "Sources" ? (
        <>
          <p className="prose-copy">
            Last successful sync ·{" "}
            {s.last_success
              ? new Date(s.last_success * 1000).toLocaleString()
              : "Never"}
            . Intervals are in minutes.
          </p>
          {["Catalog", "Activity", "Reviews", "News", "Listings"].map(
            (group) => (
              <section key={group}>
                <Heading icon={<Database />}>{group}</Heading>
                <div className="panel">
                  {s.sources
                    .filter((item) => item.group === group)
                    .map((item) => (
                      <SourceRow source={item} key={item.slug} />
                    ))}
                </div>
              </section>
            ),
          )}
        </>
      ) : tab === "Preferences" ? (
        <section>
          <Heading icon={<Bookmark />}>Watchlist & discovery</Heading>
          <div className="panel">
            <label className="pref">
              Prioritize news about watchlisted games
              <Switch
                checked={s.prioritize_watchlist}
                onCheckedChange={(v) => save("prioritize_watchlist", v)}
              />
            </label>
            <label className="pref">
              Only show PC games in release sections
              <Switch
                checked={s.pc_only}
                onCheckedChange={(v) => save("pc_only", v)}
              />
            </label>
          </div>
        </section>
      ) : tab === "Account" ? (
        <AccountSettings />
      ) : (
        <Corrections />
      )}
    </article>
  );
}
