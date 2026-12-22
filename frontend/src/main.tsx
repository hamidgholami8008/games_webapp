import { useContext, useEffect, useState, useCallback, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  HashRouter,
  Link,
  NavLink,
  Route,
  Routes,
  useLocation,
} from "react-router-dom";
import {
  Bookmark,
  CalendarClock,
  Compass,
  LibraryBig,
  Newspaper,
  RefreshCw,
  Rocket,
  Search,
  Settings2,
  Settings as Gear,
} from "lucide-react";
import {
  api,
  ago,
  Dashboard,
  message,
  useData,
  type HomeData,
  type Status,
} from "./lib/api";
import { Empty, News, Shelf, Spotlight } from "./cards";
import { Library, SearchBox } from "./library";
import { Detail } from "./detail";
import { Settings } from "./settings";
import { SessionGate, Logout } from "./auth";
import "@fontsource-variable/inter/index.css";
import "@fontsource-variable/space-grotesk/index.css";
import "./style.css";
import "./pages.css";
import "./auth.css";

function Header() {
  const { status, refresh } = useContext(Dashboard);
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        (e.key === "/" &&
          !["INPUT", "TEXTAREA", "SELECT"].includes(
            document.activeElement?.tagName || "",
          )) ||
        ((e.ctrlKey || e.metaKey) && e.key === "k")
      ) {
        e.preventDefault();
        setOpen(true);
      }
    }
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const syncing = !!status?.running;
  const news = location.hash === "#news";
  return (
    <header>
      <div className="shell top">
        <Link to="/" className="brand">
          <img src={import.meta.env.BASE_URL + "icon.svg"} width="36" alt="" />
          GameDeck
        </Link>
        <nav>
          <NavLink
            end
            className={({ isActive }) => (isActive && !news ? "active" : "")}
            to="/"
          >
            <Compass />
            Discover
          </NavLink>
          <Link
            className={news ? "active" : ""}
            to="/#news"
            onClick={() => document.getElementById("news")?.scrollIntoView()}
          >
            <Newspaper />
            News
          </Link>
          <NavLink to="/library">
            <LibraryBig />
            Library
          </NavLink>
          <NavLink to="/watchlist">
            <Bookmark />
            Watchlist
          </NavLink>
        </nav>
        <div className="utilities">
          <button
            className="global-search"
            aria-label="Search games"
            onClick={() => setOpen(true)}
          >
            <Search />
            <span>Search games...</span>
            <kbd>/</kbd>
          </button>
          <button
            className="icon-btn"
            disabled={syncing}
            aria-label="Refresh sources"
            title={
              syncing
                ? "Syncing sources…"
                : "Refresh · " + ago(status?.last_success)
            }
            onClick={() => refresh()}
          >
            <RefreshCw className={syncing ? "animate-spin" : ""} />
          </button>
          <NavLink
            aria-label="Settings"
            title="Settings"
            className="icon-btn"
            to="/settings"
          >
            <Gear />
          </NavLink>
          <Logout compact />
        </div>
        {open && <SearchBox open close={() => setOpen(false)} />}
      </div>
    </header>
  );
}

function Home() {
  const { data, error } = useData<HomeData>("home");
  const { status } = useContext(Dashboard);
  const { hash } = useLocation();
  useEffect(() => {
    if (data && hash === "#news")
      document.getElementById("news")?.scrollIntoView();
  }, [hash, !!data]);
  if (error) return <Empty>{error}</Empty>;
  if (!data) return <div className="loading" />;
  return (
    <>
      {data.spotlight.length ? (
        <Spotlight items={data.spotlight} />
      ) : (
        !data.recent.length && (
          <div className="welcome">
            <h1>
              {status?.running
                ? "Syncing your library…"
                : "Your library is ready to sync"}
            </h1>
            <p>Games and news appear here as each source responds.</p>
            <Link className="text-link" to="/settings">
              <Settings2 size={16} />
              Source settings
            </Link>
          </div>
        )
      )}
      <Shelf
        title="Recent releases"
        icon={<Rocket />}
        games={data.recent}
        period="recent"
      />
      <News stories={data.news} />
      <Shelf
        title="Most anticipated"
        icon={<CalendarClock />}
        games={data.upcoming}
        period="upcoming"
      />
      <Library embedded />
    </>
  );
}

function App() {
  const [status, setStatus] = useState<Status>();
  const [revision, bump] = useState(0);
  const [toast, setToast] = useState("");
  const { pathname, hash } = useLocation();
  const timer = useRef<number>(0);
  function notify(msg: string) {
    setToast(msg);
    clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setToast(""), 3600);
  }
  const poll = useCallback(async () => {
    try {
      setStatus(await api<Status>("status"));
    } catch {
      notify("Unable to reach GameDeck. Retrying…");
    }
  }, []);
  useEffect(() => {
    poll();
    function visible() {
      if (!document.hidden) poll();
    }
    const id = setInterval(visible, status?.running ? 3000 : 30000);
    document.addEventListener("visibilitychange", visible);
    return () => {
      clearInterval(id);
      document.removeEventListener("visibilitychange", visible);
    };
  }, [!!status?.running]);
  useEffect(() => {
    if (!hash) window.scrollTo(0, 0);
  }, [pathname, hash]);
  function updated() {
    bump((r) => r + 1);
    poll();
  }
  async function refresh(source?: string) {
    try {
      const r = await api<{ queued: string[] }>(
        "refresh" + (source ? "?source=" + source : ""),
        "POST",
      );
      notify(
        r.queued.length
          ? "Source refresh started"
          : "No additional sources ready to sync",
      );
      poll();
    } catch (e) {
      notify(message(e));
    }
  }
  return (
    <Dashboard.Provider
      value={{
        status,
        revision: revision + (status?.revision || 0),
        updated,
        refresh,
        notify,
      }}
    >
      <Header />
      <main className="shell">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/library" element={<Library />} />
          <Route
            path="/watchlist"
            element={<Library key="watched" watched />}
          />
          <Route path="/game/:id" element={<Detail key={pathname} />} />
          <Route path="/settings" element={<Settings />} />
          <Route
            path="*"
            element={
              <Empty>
                <Link to="/">Return to Discover</Link>
              </Empty>
            }
          />
        </Routes>
      </main>
      <footer className="shell">
        <span>
          Game data from{" "}
          <a href="https://www.igdb.com/" target="_blank" rel="noreferrer">
            IGDB
          </a>
          ,{" "}
          <a
            href="https://store.steampowered.com/"
            target="_blank"
            rel="noreferrer"
          >
            Steam
          </a>{" "}
          and{" "}
          <a href="https://rawg.io/" target="_blank" rel="noreferrer">
            RAWG
          </a>
        </span>
        <Link
          to="/settings"
          title={
            status?.last_success
              ? new Date(status.last_success * 1000).toLocaleString()
              : ""
          }
        >
          {status?.running ? "Syncing · " : ""}Last sync ·{" "}
          {ago(status?.last_success)}
        </Link>
      </footer>
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
    </Dashboard.Provider>
  );
}
// Static project sites have no server-side fallback for deep links.
const Router = import.meta.env.MODE === "pages" ? HashRouter : BrowserRouter;
createRoot(document.getElementById("root")!).render(
  <Router>
    <SessionGate>
      <App />
    </SessionGate>
  </Router>,
);
