import { useContext, useEffect, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  ArrowUpRight,
  CalendarDays,
  CircleCheck,
  CircleAlert,
  Clapperboard,
  Gamepad2,
  Images,
  Layers3,
  Link2,
  LoaderCircle,
  Monitor,
  PackageOpen,
  ShoppingBag,
  UsersRound,
} from "lucide-react";
import {
  api,
  Dashboard,
  date,
  href,
  message,
  useData,
  type Details,
} from "./lib/api";
import { Art, Empty, Heading, News, Watch } from "./cards";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";

function External({ to, children }: { to: string; children: ReactNode }) {
  return (
    <a target="_blank" rel="noreferrer" href={href(to)}>
      {children}
      <ArrowUpRight size={15} />
    </a>
  );
}

function Gallery({ game: g }: { game: Details }) {
  const [active, pick] = useState(0);
  const [image, show] = useState("");
  const video = g.videos[active];
  return (
    <>
      {g.videos.length > 0 && (
        <section>
          <Heading icon={<Clapperboard />}>Trailers & gameplay</Heading>
          <iframe
            className="w-full aspect-video rounded-xl"
            src={
              "https://www.youtube-nocookie.com/embed/" +
              encodeURIComponent(video.id)
            }
            title={video.title}
            allow="encrypted-media; picture-in-picture; fullscreen"
            loading="lazy"
            allowFullScreen
          />
          <div className="tabs">
            {g.videos.map((v, i) => (
              <button
                key={v.id}
                aria-pressed={i === active}
                onClick={() => pick(i)}
              >
                {v.title}
              </button>
            ))}
          </div>
        </section>
      )}
      {!!g.screenshots.length && (
        <section>
          <Heading icon={<Images />}>Screenshots</Heading>
          <div className="shots">
            {g.screenshots.map((url, i) => (
              <button
                key={url}
                onClick={() => show(url)}
                aria-label={"Open screenshot " + (i + 1)}
              >
                <Art url={url} />
              </button>
            ))}
          </div>
          <Dialog open={!!image} onOpenChange={(v) => !v && show("")}>
            <DialogContent className="sm:max-w-5xl">
              <DialogTitle>{g.title}</DialogTitle>
              <Art url={image} />
            </DialogContent>
          </Dialog>
        </section>
      )}
    </>
  );
}

type LinkSource = {
  slug: string;
  name: string;
  state: "idle" | "loading" | "success" | "empty" | "error" | "disabled";
  count: number;
  error: string | null;
};
type LinkSearch = {
  running: boolean;
  retry_after: number;
  sources: LinkSource[];
};

function LinkResult({ source }: { source: LinkSource }) {
  const { name, state, count, error } = source;
  const Icon =
    state === "loading"
      ? LoaderCircle
      : state === "success"
        ? CircleCheck
        : state === "error"
          ? CircleAlert
          : Link2;
  const text = {
    idle: "",
    loading: "Searching…",
    success: count === 1 ? "1 listing found" : count + " listings found",
    empty: "No matches found",
    error: error || "Could not reach this source",
    disabled: "Disabled in Settings",
  };
  return (
    <div className="flex items-center gap-2 text-sm text-muted-foreground">
      <Icon
        size={16}
        className={
          state === "loading"
            ? "animate-spin"
            : state === "success"
              ? "text-primary"
              : state === "error"
                ? "text-amber-400"
                : ""
        }
      />
      <span>
        <b className="text-foreground">{name}</b> · {text[state]}
      </span>
    </div>
  );
}

function Availability({ game: g }: { game: Details }) {
  const { updated } = useContext(Dashboard);
  const [attempt, search] = useState(0);
  const [job, setJob] = useState<LinkSearch>();
  const [failure, setFailure] = useState("");
  const [wait, setWait] = useState(0);
  const path = `games/${g.id}/download-links`;
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    let last: LinkSearch | undefined;
    function countdown(until: number) {
      const seconds = Math.max(0, Math.ceil((until - Date.now()) / 1000));
      setWait(seconds);
      if (seconds) timer = window.setTimeout(() => countdown(until), 1000);
    }
    async function check() {
      try {
        const method = attempt && !last ? "POST" : "GET";
        const next = await api<LinkSearch>(
          path,
          method,
          undefined,
          controller.signal,
        );
        if (controller.signal.aborted) return;
        setJob(next);
        // Publish each source's results without waiting for the other crawler.
        if (
          (last || attempt) &&
          next.sources.some(
            (s) =>
              ["success", "empty", "error"].includes(s.state) &&
              last?.sources.find((prev) => prev.slug === s.slug)?.state !==
                s.state,
          )
        )
          updated();
        last = next;
        if (next.running) timer = window.setTimeout(check, 1200);
        else countdown(Date.now() + next.retry_after * 1000);
      } catch (e) {
        if (!controller.signal.aborted) setFailure(message(e));
      }
    }
    check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [path, attempt]);
  const pending = !failure && (!job || job.running);
  const searching = pending && (attempt > 0 || job?.running);
  const results = job?.sources.filter((s) => s.state !== "idle") ?? [];
  const disabled = job?.sources.every((s) => s.state === "disabled");
  return (
    <section className="availability">
      <Heading
        icon={<PackageOpen />}
        right={
          <Button
            variant="secondary"
            className="rounded-lg text-primary"
            title="Search VGDL and Downloadha"
            aria-label="Find Download Links"
            disabled={pending || wait > 0 || disabled}
            onClick={() => {
              setJob(undefined);
              setFailure("");
              search((n) => n + 1);
            }}
          >
            {searching ? <LoaderCircle className="animate-spin" /> : <Link2 />}
            {searching ? "Finding links…" : "Find Download Links"}
            {wait > 0 && !disabled && <span>({wait}s)</span>}
          </Button>
        }
      >
        Source listings
      </Heading>
      <div role="status">
        {failure ? (
          <p className="mb-3 text-amber-400">
            Could not check links. {failure}
          </p>
        ) : results.length > 0 ? (
          <div className="mb-4 grid gap-2">
            {results.map((s) => (
              <LinkResult key={s.slug} source={s} />
            ))}
          </div>
        ) : searching ? (
          <p className="mb-3 text-muted-foreground">
            Searching VGDL and Downloadha…
          </p>
        ) : null}
      </div>
      {!Object.keys(g.listings).length && !searching && (
        <Empty>
          No matching listings yet.{" "}
          <Link className="text-primary" to="/settings">
            Check sources
          </Link>
        </Empty>
      )}
      {Object.entries(g.listings).map(([name, variants]) => (
        <div key={name} className="panel mb-3">
          <h3>{name}</h3>
          {variants.map((v, i) => (
            <div className="listing" key={i}>
              <div>
                <b dir="auto">
                  {[v.release, v.edition].filter(Boolean).join(" · ") ||
                    v.title}
                </b>
                <div className="minor">
                  {[
                    v.version && "Version " + v.version,
                    v.size,
                    v.published && date(v.published),
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </div>
              </div>
              <External to={v.url}>Original listing</External>
            </div>
          ))}
        </div>
      ))}
    </section>
  );
}

function Stats({ game: g }: { game: Details }) {
  return (
    <div className="stats">
      <div>
        <b>{g.metacritic ?? "—"}</b>
        {g.metacritic_url ? (
          <External to={g.metacritic_url}>Metacritic</External>
        ) : (
          "Metacritic"
        )}
      </div>
      <div>
        <b>{g.igdb_rating != null ? Math.round(g.igdb_rating) : "—"}</b>IGDB
        users
      </div>
      <div>
        <b>{g.critic_rating != null ? Math.round(g.critic_rating) : "—"}</b>IGDB
        critics
      </div>
      <div>
        <b>{g.players != null ? g.players.toLocaleString() : "—"}</b>
        <span className="flex items-center gap-1">
          <UsersRound size={15} /> On Steam
        </span>
      </div>
    </div>
  );
}

export function Detail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data: g, error } = useData<Details>("games/" + id);
  if (error && !g)
    return (
      <Empty>
        {error}.{" "}
        <Link className="text-primary" to="/library">
          Return to library
        </Link>
      </Empty>
    );
  if (!g) return <div className="loading" />;
  return (
    <article className="detail">
      {error && (
        <p role="status" className="mb-4 text-amber-400">
          Could not refresh this game. Showing the last saved details.
        </p>
      )}
      <button
        className="text-link mb-5"
        onClick={() =>
          window.history.state?.idx ? navigate(-1) : navigate("/")
        }
      >
        <ArrowLeft size={16} />
        Back
      </button>
      <div className="detail-banner">
        <div className="hero-image">
          <Art url={g.background || g.cover} priority />
        </div>
        <div className="box-art">
          <Art url={g.cover || g.background} alt={g.title} priority />
        </div>
        <div className="detail-copy">
          <div className="meta">
            <span>
              <CalendarDays size={16} />
              {date(g.release_date || g.release_label)}
            </span>
          </div>
          <h1>{g.title}</h1>
          <div className="flex gap-2 flex-wrap mb-5">
            {g.genres.map((genre) => (
              <Link
                className="chip"
                key={genre}
                to={"/library?genre=" + encodeURIComponent(genre)}
              >
                {genre}
              </Link>
            ))}
          </div>
          <Watch game={g} />
        </div>
      </div>
      <Stats game={g} />
      <div className="detail-grid">
        <div>
          <section>
            <Heading icon={<Gamepad2 />}>About the game</Heading>
            <p className="prose-copy">
              {g.description || "No description available yet."}
            </p>
            <dl>
              {!!g.genres.length && (
                <>
                  <dt className="min-[651px]:hidden">Genres</dt>
                  <dd className="min-[651px]:hidden">{g.genres.join(", ")}</dd>
                </>
              )}
              {!!g.developers.length && (
                <>
                  <dt>Developer</dt>
                  <dd>{g.developers.join(", ")}</dd>
                </>
              )}
              {!!g.publishers.length && (
                <>
                  <dt>Publisher</dt>
                  <dd>{g.publishers.join(", ")}</dd>
                </>
              )}
              {g.rawg_url && (
                <>
                  <dt>More info</dt>
                  <dd>
                    <External to={g.rawg_url}>RAWG</External>
                  </dd>
                </>
              )}
            </dl>
          </section>
          <Gallery game={g} />
          {g.requirements && (
            <section>
              <Heading icon={<Monitor />}>PC requirements</Heading>
              <div className="specs">
                {Object.entries(g.requirements).map(([tier, text]) => (
                  <div key={tier} className="panel">
                    <h3 className="capitalize">{tier}</h3>
                    <div className="prose-copy whitespace-pre-line">{text}</div>
                  </div>
                ))}
              </div>
            </section>
          )}
          <Availability key={g.id} game={g} />
        </div>
        <aside>
          {(g.reviews.length > 0 ||
            (!!g.steam_reviews && g.steam_positive != null)) && (
            <section>
              <Heading icon={<Gamepad2 />}>Reviews</Heading>
              <div className="panel stores">
                {!!g.steam_reviews && g.steam_positive != null && (
                  <div className="release">
                    <b>{g.steam_positive}% positive</b>
                    <span>
                      {g.steam_reviews.toLocaleString()} Steam reviews
                    </span>
                  </div>
                )}
                {g.reviews.flatMap((review) =>
                  review.links.map((l) => (
                    <External key={l.url} to={l.url}>
                      {l.name} · {date(review.published)}
                    </External>
                  )),
                )}
              </div>
            </section>
          )}
          {!!g.stores.length && (
            <section>
              <Heading icon={<ShoppingBag />}>Stores</Heading>
              <div className="panel stores">
                {g.stores.map((s) => (
                  <External key={s.url} to={s.url}>
                    {s.name}
                  </External>
                ))}
              </div>
            </section>
          )}
          <section>
            <Heading icon={<CalendarDays />}>Release dates</Heading>
            <div className="panel">
              {(g.releases.length
                ? g.releases
                : g.platforms.map((platform) => ({ platform, date: "" }))
              ).map((r) => (
                <div className="release" key={r.platform + r.date}>
                  {r.platform}
                  <span>{date(r.date)}</span>
                </div>
              ))}
            </div>
          </section>
          {!!g.editions.length && (
            <section>
              <Heading icon={<Layers3 />}>Editions</Heading>
              <div className="panel">
                {g.editions.map((e) => (
                  <div className="release" key={e}>
                    {e}
                  </div>
                ))}
              </div>
            </section>
          )}
        </aside>
      </div>
      <News stories={g.news} related />
    </article>
  );
}
