import { useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import {
  ChevronLeft,
  ChevronRight,
  Bookmark,
  BookmarkCheck,
  CalendarDays,
  ArrowUpRight,
  Newspaper,
  Star,
  ArrowRight,
  Gamepad2,
  Monitor,
  UsersRound,
  Radio,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  ago,
  api,
  Dashboard,
  date,
  href,
  message,
  type Game,
  type Story,
} from "./lib/api";

export function Art({
  url,
  alt = "",
  priority = false,
}: {
  url?: string;
  alt?: string;
  priority?: boolean;
}) {
  const [bad, setBad] = useState("");
  return url && bad !== url ? (
    <img
      alt={alt}
      src={href(url)}
      onError={() => setBad(url)}
      loading={priority ? "eager" : "lazy"}
      fetchPriority={priority ? "high" : "auto"}
    />
  ) : (
    <div className="missing">
      <Gamepad2 size={32} />
      <span>{alt}</span>
    </div>
  );
}
export function Score({ game, full = false }: { game: Game; full?: boolean }) {
  const mc = game.metacritic;
  const score = mc ?? game.igdb_rating ?? game.critic_rating;
  if (score == null) return null;
  const name = mc
    ? "Metacritic"
    : game.igdb_rating != null
      ? "IGDB"
      : "IGDB critics";
  const grade = score >= 75 ? "high" : score >= 50 ? "mixed" : "low";
  return (
    <span
      className="inline-flex items-center gap-2"
      title={name + " · " + Math.round(score) + "/100"}
    >
      <span
        className={"rating " + (mc ? "mc " + grade : "")}
        aria-label={name + " " + Math.round(score)}
      >
        {!mc && <Star size={13} fill="currentColor" />}
        {Math.round(score)}
      </span>
      {full && <span>{name}</span>}
    </span>
  );
}
export function Watch({
  game,
  compact = false,
}: {
  game: Game;
  compact?: boolean;
}) {
  const { updated, notify } = useContext(Dashboard);
  const [busy, set] = useState(false);
  const on = game.watchlisted;
  const Icon = on ? BookmarkCheck : Bookmark;
  const label = on ? "Remove from watchlist" : "Add to watchlist";
  async function toggle() {
    set(true);
    try {
      await api("games/" + game.id + "/watchlist", "PUT", { watchlisted: !on });
      updated();
      notify(on ? "Removed from watchlist" : "Added to watchlist");
    } catch (e) {
      notify(message(e));
    } finally {
      set(false);
    }
  }
  return (
    <Button
      variant="secondary"
      disabled={busy}
      title={label}
      aria-label={label}
      aria-pressed={on}
      className={
        (compact ? "quick-watch" : "action glass") + (on ? " selected" : "")
      }
      onClick={toggle}
    >
      <Icon className="size-[18px]" />
      {!compact && (on ? "Watching" : "Watchlist")}
    </Button>
  );
}
export function GameCard({ game: g, metric }: { game: Game; metric?: string }) {
  return (
    <article className="game-card">
      <Link to={"/game/" + g.id} title={g.title}>
        <div className="poster">
          <Art url={g.cover || g.background} alt={g.title} />
          <div className="badge">
            <Score game={g} />
          </div>
        </div>
        <h3>{g.title}</h3>
        <div className="minor">
          {metric === "players" && g.players != null ? (
            <>
              <UsersRound size={13} />
              {g.players.toLocaleString()} playing
            </>
          ) : (
            date(g.release_date || g.release_label)
          )}
        </div>
      </Link>
      <Watch game={g} compact />
    </article>
  );
}
export function Spotlight({ items }: { items: Game[] }) {
  const [index, select] = useState(0);
  const [pointer, setPointer] = useState(false);
  const [keyboard, setKeyboard] = useState(false);
  useEffect(() => {
    if (items.length < 2 || pointer || keyboard) return;
    const motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    let timer: number;
    function schedule() {
      clearTimeout(timer);
      if (!document.hidden && !motion.matches) {
        timer = window.setTimeout(
          () => select((index + 1) % items.length),
          6000,
        );
      }
    }
    schedule();
    document.addEventListener("visibilitychange", schedule);
    motion.addEventListener("change", schedule);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", schedule);
      motion.removeEventListener("change", schedule);
    };
  }, [index, items.length, pointer, keyboard]);

  const i = index % items.length;
  const g = items[i];
  if (!g) return null;
  const genres = g.genres
    .filter((p) => p.length < 26)
    .map((p) => p.replace("Role-playing (RPG)", "RPG"))
    .slice(0, 2);
  return (
    <section
      className="hero"
      aria-label="Release spotlight"
      aria-roledescription="carousel"
      onPointerEnter={() => setPointer(true)}
      onPointerLeave={() => setPointer(false)}
      onPointerCancel={() => setPointer(false)}
      onFocus={(event) => setKeyboard(event.target.matches(":focus-visible"))}
      onKeyDown={() => setKeyboard(true)}
      onBlur={() => setKeyboard(false)}
    >
      <div className="hero-image" aria-hidden="true">
        {items.map((item, n) => (
          <div
            key={item.id}
            className={`absolute inset-0 transition-opacity duration-500 ${n === i ? "opacity-100" : "opacity-0"}`}
          >
            <Art url={item.background} priority={n === i} />
          </div>
        ))}
      </div>
      <div className="hero-copy">
        <div className="eyebrow">
          <Radio size={17} strokeWidth={2.5} /> Release spotlight
        </div>
        <h1 className={g.title.length > 28 ? "long" : ""}>{g.title}</h1>
        <div className="meta">
          <Score game={g} full />
          <span>
            <CalendarDays size={16} />
            {date(g.release_date || g.release_label)}
          </span>
          {genres.length > 0 && (
            <span className="genres">{genres.join(" · ")}</span>
          )}
          {g.platforms.includes("PC") && (
            <span className="device">
              <Monitor size={16} />
              PC
            </span>
          )}
        </div>
        <p>
          {g.description?.match(/^.{58,122}?[.!?](?=\s)/)?.[0] || g.description}
        </p>
        <div className="actions">
          <Button asChild className="action">
            <Link to={"/game/" + g.id}>
              View details <ArrowRight className="size-[18px]" />
            </Link>
          </Button>
          <Watch game={g} />
        </div>
      </div>
      {items.length > 1 && (
        <div className="hero-nav">
          <div className="steps">
            {items.map((it, n) => (
              <button
                key={it.id}
                aria-label={"Feature " + it.title}
                aria-current={n === i}
                className={n === i ? "current" : ""}
                onClick={() => select(n)}
              />
            ))}
          </div>
          <Arrows
            label="spotlight"
            move={(n) => select((i + items.length + n) % items.length)}
          />
        </div>
      )}
    </section>
  );
}

function Arrows({ move, label }: { move: (n: number) => void; label: string }) {
  return (
    <div className="arrows">
      {[-1, 1].map((n) => (
        <button
          type="button"
          key={n}
          aria-label={(n > 0 ? "Next " : "Previous ") + label}
          onClick={() => move(n)}
        >
          {n > 0 ? <ChevronRight /> : <ChevronLeft />}
        </button>
      ))}
    </div>
  );
}

export function Heading({
  children,
  icon,
  right,
}: {
  children: ReactNode;
  icon: ReactNode;
  right?: ReactNode;
}) {
  return (
    <div className="heading">
      <h2>
        {icon}
        {children}
      </h2>
      <div className="flex items-center gap-5">{right}</div>
    </div>
  );
}

export function Shelf({
  games,
  title,
  icon,
  period,
}: {
  games: Game[];
  title: string;
  icon: ReactNode;
  period: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  function scroll(n: number) {
    const el = ref.current!;
    const end = el.scrollWidth - el.clientWidth;
    const dest =
      n > 0 && el.scrollLeft >= end - 2
        ? 0
        : n < 0 && el.scrollLeft <= 2
          ? end
          : el.scrollLeft + n * el.clientWidth;
    el.scrollTo({ left: dest, behavior: "smooth" });
  }
  return (
    <section className="block-section">
      <Heading
        icon={icon}
        right={
          <>
            <Link className="text-link" to={"/library?period=" + period}>
              View all <ArrowUpRight size={15} />
            </Link>
            {games.length > 1 && (
              <Arrows move={scroll} label={title.toLowerCase()} />
            )}
          </>
        }
      >
        {title}
      </Heading>
      {games.length ? (
        <div ref={ref} className="shelf">
          {games.map((game) => (
            <GameCard key={game.id} game={game} />
          ))}
        </div>
      ) : (
        <Empty>
          No releases available yet. Check catalog sources in Settings.
        </Empty>
      )}
    </section>
  );
}
export function Empty({ children }: { children: ReactNode }) {
  return <div className="empty">{children}</div>;
}
export function News({
  stories,
  related = false,
}: {
  stories: Story[];
  related?: boolean;
}) {
  const [all, setAll] = useState(false);
  return (
    <section id="news" className="block-section">
      <Heading
        icon={<Newspaper />}
        right={
          stories.length > 4 && (
            <button className="text-link" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : "View all"} <ArrowRight size={15} />
            </button>
          )
        }
      >
        {related ? "Related news" : "Trending news"}
      </Heading>
      <div className="stories">
        {stories.slice(0, all ? stories.length : 4).map((s) => (
          <article key={s.id}>
            <a
              target="_blank"
              rel="noreferrer"
              className="story-art"
              href={href(s.links[0].url)}
              aria-label={s.title}
            >
              <Art url={s.image} />
            </a>
            <div>
              <div className="minor">
                <strong>{s.links[0].name}</strong> · {ago(s.published)}
              </div>
              <h3>
                <a target="_blank" rel="noreferrer" href={href(s.links[0].url)}>
                  {s.title} <ArrowUpRight size={14} />
                </a>
              </h3>
              {s.links.length > 1 && (
                <div className="also">
                  Also from{" "}
                  {s.links.slice(1).map((l) => (
                    <a
                      target="_blank"
                      rel="noreferrer"
                      key={l.url}
                      href={href(l.url)}
                    >
                      {l.name}
                    </a>
                  ))}
                </div>
              )}
            </div>
          </article>
        ))}
      </div>
      {!stories.length && <Empty>No stories available yet.</Empty>}
    </section>
  );
}
