import { createContext, useContext, useEffect, useState } from "react";

export interface Game {
  id: number;
  title: string;
  cover?: string;
  background?: string;
  description?: string;
  watchlisted: boolean;
  metacritic?: number;
  critic_rating?: number;
  igdb_rating?: number;
  players?: number;
  popularity?: number;
  release_date?: string;
  release_label?: string;
  upcoming?: boolean;
  platforms: string[];
  genres: string[];
}
export type LinkInfo = { name: string; url: string };
export type Story = {
  id: number;
  title: string;
  published: string;
  summary?: string;
  image?: string;
  links: LinkInfo[];
};
export type HomeData = {
  recent: Game[];
  spotlight: Game[];
  upcoming: Game[];
  news: Story[];
};
export type LibraryData = { items: Game[]; total: number };
export type Variant = {
  title: string;
  url: string;
  version?: string;
  size?: string;
  edition?: string;
  published?: string;
  release?: string;
};
export interface Details extends Game {
  reviews: Story[];
  steam_reviews?: number;
  steam_positive?: number;
  publishers: string[];
  developers: string[];
  screenshots: string[];
  videos: { id: string; title: string }[];
  stores: LinkInfo[];
  releases: { platform: string; date: string }[];
  editions: string[];
  listings: Record<string, Variant[]>;
  news: Story[];
  rawg_url?: string;
  metacritic_url?: string;
  requirements?: { minimum?: string; recommended?: string };
}
export type Source = {
  slug: string;
  name: string;
  group: string;
  enabled: boolean;
  configured: boolean;
  running: boolean;
  interval: number;
  count: number;
  last_success?: number;
  error?: string;
};
export type Status = {
  last_success: number;
  running: number;
  revision: number;
  pc_only: boolean;
  prioritize_watchlist: boolean;
  sources: Source[];
};
export type Assignment = {
  id: number;
  title: string;
  kind: string;
  source: string;
  external_id: string;
  url?: string;
  game_id?: number;
  canonical?: string;
  manual: boolean;
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    detail: string,
  ) {
    super(detail);
  }
}

export const apiOrigin: string =
  import.meta.env.MODE === "pages" ? import.meta.env.VITE_API_ORIGIN : "";

export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
  signal?: AbortSignal,
): Promise<T> {
  const response = await fetch(apiOrigin + "/api/" + path, {
    method,
    signal: apiOrigin
      ? AbortSignal.any([
          ...(signal ? [signal] : []),
          AbortSignal.timeout(20000),
        ])
      : signal,
    credentials: apiOrigin ? "include" : "same-origin",
    redirect: "error",
    referrerPolicy: "no-referrer",
    cache: "no-store",
    headers:
      method === "GET"
        ? {}
        : { "X-GameDeck": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    if (
      response.status === 401 &&
      !["auth/login", "auth/session"].includes(path)
    ) {
      window.dispatchEvent(new Event("gamedeck:expired"));
    }
    const failure = await response.json().catch(() => ({}));
    throw new ApiError(
      response.status,
      typeof failure.detail === "string"
        ? failure.detail
        : "Request failed. Please try again.",
    );
  }
  return response.json();
}
export const Dashboard = createContext<{
  status?: Status;
  revision: number;
  updated: () => void;
  refresh: (source?: string) => Promise<void>;
  notify: (msg: string) => void;
}>({
  revision: 0,
  updated: () => {},
  refresh: async () => {},
  notify: () => {},
});
export function useData<T>(path: string) {
  const [result, set] = useState<{ data?: T; path: string; error?: string }>({
    path: "",
  });
  const { revision } = useContext(Dashboard);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    api<T>(path, "GET", undefined, controller.signal)
      .then((data) => set({ path, data }))
      .catch((e) => {
        if (!controller.signal.aborted)
          set((prev) => ({
            path,
            data: prev.path === path ? prev.data : undefined,
            error: e.message,
          }));
      });
    return () => controller.abort();
  }, [path, revision]);
  return result.path === path ? result : { data: undefined, error: undefined };
}
export function useDebounce(value: string) {
  const [delayed, set] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => set(value), 160);
    return () => clearTimeout(timer);
  }, [value]);
  return delayed;
}
export function date(text?: string) {
  if (!text) return "TBA";
  if (!/^\d{4}-\d\d-\d\d/.test(text)) return text;
  return new Date(text.slice(0, 10) + "T12:00:00Z").toLocaleDateString(
    "en-US",
    { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" },
  );
}
export function ago(timestamp?: number | string) {
  if (!timestamp) return "Never synced";
  const min = Math.floor(
    (Date.now() -
      (typeof timestamp === "string"
        ? Date.parse(timestamp)
        : timestamp * 1000)) /
      60000,
  );
  return min < 1
    ? "Just now"
    : min < 60
      ? min + "m ago"
      : min < 1440
        ? Math.floor(min / 60) + "h ago"
        : date(new Date(Date.now() - min * 60000).toISOString());
}
export const href = (url?: string) =>
  url && /^https?:\/\//i.test(url) ? url : undefined;
export const message = (e: unknown) =>
  e instanceof Error ? e.message : "Request failed";
