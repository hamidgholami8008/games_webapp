// Only the upstream sees its DuckDNS hostname. The browser's host-only
// session is scoped to the Worker and partitioned under the Pages site.
const backend = "https://game-deck.duckdns.org";
const pages = "https://hamidgholami8008.github.io";
const methods = ["GET", "POST", "PUT"];
const allowedHeaders = ["content-type", "x-gamedeck"];

function protect(response, allowed) {
  const headers = response.headers;
  headers.set("Cache-Control", "private, no-store");
  headers.set("X-Content-Type-Options", "nosniff");
  if (!headers.get("Vary")?.toLowerCase().split(/,\s*/).includes("origin")) {
    headers.append("Vary", "Origin");
  }
  if (allowed) {
    headers.set("Access-Control-Allow-Origin", pages);
    headers.set("Access-Control-Allow-Credentials", "true");
  } else {
    headers.delete("Access-Control-Allow-Origin");
    headers.delete("Access-Control-Allow-Credentials");
  }
  return response;
}

export async function handle(request, send = fetch, timeoutMs = 15000) {
  const url = new URL(request.url);
  const { method, headers } = request;
  const origin = headers.get("Origin");
  const allowed = origin === pages;
  const health = url.pathname === "/healthz";
  const error = (status, detail) =>
    protect(Response.json({ detail }, { status }), allowed);

  if (
    !health &&
    !/^\/api\/[a-zA-Z0-9_-]+(?:\/[a-zA-Z0-9_-]+)*$/.test(url.pathname)
  )
    return error(404, "Unknown GameDeck route.");
  if (!allowed && !(health && !origin))
    return error(403, "This request must come from GameDeck.");
  if (health && method !== "GET") return error(405, "Method not allowed.");

  if (method === "OPTIONS") {
    const wanted = headers.get("Access-Control-Request-Method");
    const names = headers.get("Access-Control-Request-Headers");
    if (
      !methods.includes(wanted) ||
      (names &&
        names
          .toLowerCase()
          .split(",")
          .some((h) => !allowedHeaders.includes(h.trim())))
    )
      return error(403, "Unsupported preflight.");
    return protect(
      new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Methods": methods.join(", "),
          "Access-Control-Allow-Headers": "Content-Type, X-GameDeck",
          "Access-Control-Max-Age": "600",
          Vary: "Origin, Access-Control-Request-Method, Access-Control-Request-Headers",
        },
      }),
      true,
    );
  }
  if (!methods.includes(method)) return error(405, "Method not allowed.");
  if (method !== "GET" && headers.get("X-GameDeck") !== "1")
    return error(403, "Missing GameDeck request header.");
  if (Number(headers.get("Content-Length")) > 32768)
    return error(413, "Request too large.");

  // Assign individual URL fields. Neither a client-supplied host nor a query
  // parameter can become the destination, even when it contains a full URL.
  const target = new URL(backend);
  target.pathname = url.pathname;
  if (!health) target.search = url.search;
  const forwarded = new Headers();
  if (!health) {
    for (const key of ["Origin", "Accept", "Content-Type", "X-GameDeck"]) {
      if (headers.has(key)) forwarded.set(key, headers.get(key));
    }
    const session = headers
      .get("Cookie")
      ?.split(";")
      .map((c) => c.trim())
      .find((c) => /^__Host-gamedeck-pages=[a-zA-Z0-9_-]{43}$/.test(c));
    if (session) forwarded.set("Cookie", session);
  }
  const signal = AbortSignal.timeout(timeoutMs);
  try {
    const result = await send(target.href, {
      method,
      headers: forwarded,
      body: method === "GET" ? undefined : request.body,
      redirect: "manual",
      cache: "no-store",
      signal,
    });
    if (result.status >= 300 && result.status < 400) {
      await result.body?.cancel();
      return error(502, "Unexpected redirect from the GameDeck server.");
    }
    if (result.status >= 500) {
      await result.body?.cancel();
      return error(
        result.status === 504 ? 504 : 502,
        "GameDeck is temporarily unavailable. Try again shortly.",
      );
    }
    // Preserve independent Set-Cookie lines and stream the body without parsing it.
    const response = new Response(result.body, result);
    for (const key of [
      "Location",
      "Refresh",
      "Connection",
      "Keep-Alive",
      "Transfer-Encoding",
    ])
      response.headers.delete(key);
    return protect(response, allowed);
  } catch {
    return signal.aborted
      ? error(504, "The GameDeck server took too long to respond. Try again.")
      : error(502, "Could not reach the GameDeck server. Try again shortly.");
  }
}

export default {
  fetch(request) {
    return handle(request);
  },
};
