import { useEffect, useState } from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router-dom";
import {
  ArrowUpDown,
  Bookmark,
  ChevronLeft,
  ChevronRight,
  LibraryBig,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog";
import { date, useData, useDebounce, type LibraryData } from "./lib/api";
import { Art, Empty, GameCard, Heading } from "./cards";

export function SearchBox({
  open,
  close,
}: {
  open: boolean;
  close: () => void;
}) {
  const [value, setValue] = useState("");
  const q = useDebounce(value.trim());
  const navigate = useNavigate();
  const { data, error } = useData<LibraryData>(
    open ? "games?limit=6&q=" + encodeURIComponent(q) : "",
  );
  return (
    <Dialog open={open} onOpenChange={(v) => !v && close()}>
      <DialogContent className="search-dialog" aria-describedby={undefined}>
        <DialogTitle className="sr-only">Search games</DialogTitle>
        <DialogDescription className="sr-only">
          Search your local library
        </DialogDescription>
        <form
          className="search-input"
          onSubmit={(e) => {
            e.preventDefault();
            close();
            navigate("/library?q=" + encodeURIComponent(value.trim()));
          }}
        >
          <Search />
          <input
            autoFocus
            maxLength={200}
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="Search games..."
            aria-label="Search games"
          />
        </form>
        <div className="minor">
          {error || (q ? "Search results" : "Popular games")}
        </div>
        <div className="results">
          {data?.items.map((g) => (
            <Link key={g.id} onClick={close} to={"/game/" + g.id}>
              <Art url={g.cover} />
              <b>{g.title}</b>
              <span>{date(g.release_date || g.release_label)}</span>
            </Link>
          ))}
          {data?.total === 0 && <Empty>No games match this search.</Empty>}
        </div>
      </DialogContent>
    </Dialog>
  );
}

export function Library({
  watched = false,
  embedded = false,
}: {
  watched?: boolean;
  embedded?: boolean;
}) {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const [filters, setFilters] = useState(false);
  const q = params.get("q") || "";
  const [input, setInput] = useState(q);
  const delayed = useDebounce(input);
  useEffect(() => setInput(q), [q]);
  function change(key: string, val: string) {
    const next = new URLSearchParams(params);
    if (key !== "offset") next.delete("offset");
    val ? next.set(key, val) : next.delete(key);
    setParams(next, { replace: true, preventScrollReset: true });
  }
  useEffect(() => {
    if (delayed !== q) change("q", delayed);
  }, [delayed]);
  const offset = Number(params.get("offset")) || 0;
  const criteria = new URLSearchParams(params);
  criteria.set("watched", String(watched));
  criteria.set("limit", "24");
  const { data, error } = useData<LibraryData>("games?" + criteria.toString());
  const { data: facets } = useData<{ platforms: string[]; genres: string[] }>(
    "facets",
  );
  const active = ["genre", "platform", "period"].some((k) => params.has(k));
  function page(direction: number) {
    change("offset", String(offset + 24 * direction));
    document.getElementById("library")?.scrollIntoView();
  }
  return (
    <section className={embedded ? "block-section" : "page"} id="library">
      <Heading
        icon={watched ? <Bookmark /> : <LibraryBig />}
        right={
          data && (
            <span className="minor">
              {data.total.toLocaleString()}{" "}
              {data.total === 1 ? "game" : "games"}
            </span>
          )
        }
      >
        {watched ? "Watchlist" : "Game library"}
      </Heading>
      <div className="filters">
        <div className="search-input">
          <Search />
          <input
            maxLength={200}
            value={input}
            placeholder="Search library..."
            aria-label="Search library"
            onChange={(e) => setInput(e.target.value)}
          />
          {input && (
            <button aria-label="Clear search" onClick={() => setInput("")}>
              <X />
            </button>
          )}
        </div>
        <Button
          variant="secondary"
          className={"filter-toggle " + (active ? "text-primary" : "")}
          onClick={() => setFilters(!filters)}
        >
          <SlidersHorizontal />
          Filters
        </Button>
        <div className={"options " + (filters ? "visible-options" : "")}>
          <select
            aria-label="Genre"
            value={params.get("genre") || ""}
            onChange={(e) => change("genre", e.target.value)}
          >
            <option value="">All genres</option>
            {facets?.genres.map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
          <select
            aria-label="Platform"
            value={params.get("platform") || ""}
            onChange={(e) => change("platform", e.target.value)}
          >
            <option value="">All platforms</option>
            {facets?.platforms.map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
          <select
            aria-label="Release window"
            value={params.get("period") || ""}
            onChange={(e) => change("period", e.target.value)}
          >
            <option value="">All releases</option>
            <option value="recent">Recent releases</option>
            <option value="released">Released</option>
            <option value="upcoming">Upcoming</option>
          </select>
          {active && (
            <button
              onClick={() => {
                setInput("");
                setParams({}, { replace: true });
              }}
            >
              Clear
            </button>
          )}
        </div>
        <label className="order">
          <ArrowUpDown size={16} />
          <select
            aria-label="Sort games"
            value={params.get("sort") || ""}
            onChange={(e) => change("sort", e.target.value)}
          >
            <option value="">{q ? "Relevance" : "Popularity"}</option>
            <option value="newest">Latest dates</option>
            <option value="soonest">Earliest dates</option>
            <option value="score">Metacritic</option>
            <option value="igdb">IGDB rating</option>
            <option value="players">Steam players</option>
            <option value="title">Title A–Z</option>
          </select>
        </label>
      </div>
      {error ? (
        <Empty>{error}</Empty>
      ) : !data ? (
        <div className="loading" />
      ) : data.items.length ? (
        <div className="grid-games">
          {data.items.map((g) => (
            <GameCard key={g.id} game={g} metric={params.get("sort") || ""} />
          ))}
        </div>
      ) : (
        <Empty>
          {watched && !location.search ? (
            <>
              Use the bookmark button on a game to add it here.{" "}
              <Link className="text-primary" to="/library">
                Explore the library
              </Link>
            </>
          ) : (
            <>
              No games found.{" "}
              <button
                className="text-primary"
                onClick={() => {
                  setInput("");
                  setParams({}, { replace: true });
                }}
              >
                Reset filters
              </button>
            </>
          )}
        </Empty>
      )}
      {data && (offset > 0 || data.total > 24) && (
        <div className="pagination">
          <Button
            disabled={!offset}
            variant="secondary"
            onClick={() => page(-1)}
          >
            <ChevronLeft />
            Previous
          </Button>
          {Math.floor(offset / 24) + 1} / {Math.ceil(data.total / 24)}
          <Button
            disabled={offset + 24 >= data.total}
            variant="secondary"
            onClick={() => page(1)}
          >
            Next
            <ChevronRight />
          </Button>
        </div>
      )}
    </section>
  );
}
