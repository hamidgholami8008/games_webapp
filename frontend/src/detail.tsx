import { useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  ArrowLeft,
  ArrowUpRight,
  CalendarDays,
  Clapperboard,
  Gamepad2,
  Images,
  Layers3,
  Monitor,
  PackageOpen,
  ShoppingBag,
  UsersRound,
} from "lucide-react";
import { date, href, useData, type Details } from "./lib/api";
import { Art, Empty, Heading, News, Watch } from "./cards";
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

function Availability({ game: g }: { game: Details }) {
  return (
    <section>
      <Heading icon={<PackageOpen />}>Source listings</Heading>
      {Object.keys(g.listings).length === 0 ? (
        <Empty>
          No matching listings yet.{" "}
          <Link className="text-primary" to="/settings">
            Check sources
          </Link>
        </Empty>
      ) : (
        Object.entries(g.listings).map(([name, variants]) => (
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
        ))
      )}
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
  if (error)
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
          <Availability game={g} />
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
