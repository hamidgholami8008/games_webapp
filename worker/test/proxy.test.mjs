import assert from "node:assert/strict";
import test from "node:test";
import { handle } from "../src/index.mjs";

const pages = "https://hamidgholami8008.github.io";
const upstream = "https://game-deck.duckdns.org";
const edge = "https://gamedeck.example.workers.dev";
const cookie = "__Host-gamedeck-pages=" + "a".repeat(43);
const write = { "X-GameDeck": "1", "Content-Type": "application/json" };

function request(path, { method = "GET", headers = {}, body } = {}) {
  return new Request(edge + path, {
    method,
    headers: { Origin: pages, ...headers },
    body,
  });
}

function cors(response) {
  assert.equal(response.headers.get("Access-Control-Allow-Origin"), pages);
  assert.equal(
    response.headers.get("Access-Control-Allow-Credentials"),
    "true",
  );
  assert.match(response.headers.get("Vary") ?? "", /\borigin\b/i);
}

// Keep assertions outside the mock. A proxy catches upstream exceptions.
function mockOrigin(reply = () => Response.json({ ok: true })) {
  const calls = [];
  async function send(url, init) {
    calls.push({
      url: String(url),
      ...init,
      headers: new Headers(init.headers),
    });
    return reply();
  }
  return { calls, send };
}

test("public health check works without a browser Origin", async () => {
  const { calls, send } = mockOrigin();
  const response = await handle(new Request(edge + "/healthz"), send);
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { ok: true });
  assert.equal(calls[0].url, upstream + "/healthz");
});

test("GET keeps search parameters but cannot change the destination or inject credentials", async () => {
  const path =
    "/api/games?q=Halo%20%26%20Doom&sort=popular&offset=0&url=https%3A%2F%2Fother.invalid";
  const { calls, send } = mockOrigin();
  const response = await handle(
    request(path, {
      headers: {
        Host: "other.invalid",
        "X-Real-IP": "192.0.2.1",
        "X-Forwarded-For": "192.0.2.2",
        "X-Forwarded-Host": "other.invalid",
        Authorization: "Bearer ignored",
        Cookie: "unrelated=123; " + cookie + "; __Host-gamedeck=ignored",
      },
    }),
    send,
  );
  assert.equal(calls.length, 1);
  const [sent] = calls;
  assert.equal(sent.url, upstream + path);
  assert.equal(sent.method, "GET");
  assert.equal(sent.headers.get("Origin"), pages);
  assert.equal(sent.headers.get("Cookie"), cookie);
  for (const name of [
    "Host",
    "X-Real-IP",
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "Authorization",
  ])
    assert.equal(sent.headers.has(name), false, name);
  assert.equal(sent.redirect, "manual");
  assert.equal(response.status, 200);
  cors(response);
});

test("login, account changes and logout preserve request bodies and session cookie attributes", async () => {
  for (const [path, method, body] of [
    ["/api/auth/login", "POST", JSON.stringify({ username: "test" })],
    ["/api/auth/account", "PUT", JSON.stringify({ username: "بازی" })],
    ["/api/auth/logout", "POST", undefined],
  ]) {
    const value = body
      ? cookie + "; Max-Age=2592000"
      : '__Host-gamedeck-pages=""; Max-Age=0';
    const setCookie =
      value + "; Path=/; Secure; HttpOnly; SameSite=None; Partitioned";
    const { calls, send } = mockOrigin(() =>
      Response.json({ ok: true }, { headers: { "Set-Cookie": setCookie } }),
    );
    const response = await handle(
      request(path, { method, headers: write, body }),
      send,
    );
    assert.equal(calls.length, 1);
    const [sent] = calls;
    assert.equal(sent.url, upstream + path);
    assert.equal(sent.method, method);
    assert.equal(sent.headers.get("Origin"), pages);
    assert.equal(sent.headers.get("X-GameDeck"), "1");
    assert.equal(sent.headers.get("Content-Type"), "application/json");
    assert.equal(await new Response(sent.body).text(), body ?? "");
    assert.deepEqual(response.headers.getSetCookie(), [setCookie]);
    assert.deepEqual(await response.json(), { ok: true });
    cors(response);
  }
});

test("preflight permits credentialed Pages writes without contacting the VPS", async () => {
  const { calls, send } = mockOrigin();
  const response = await handle(
    request("/api/games/12/watchlist", {
      method: "OPTIONS",
      headers: {
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "content-type,x-gamedeck",
      },
    }),
    send,
  );
  assert.equal(calls.length, 0);
  assert.equal(response.status, 204);
  cors(response);
  assert.match(response.headers.get("Access-Control-Allow-Methods"), /\bPUT\b/);
  assert.match(
    response.headers.get("Access-Control-Allow-Headers"),
    /\bx-gamedeck\b/i,
  );
  assert.match(
    response.headers.get("Access-Control-Allow-Headers"),
    /\bcontent-type\b/i,
  );
  assert.ok(Number(response.headers.get("Access-Control-Max-Age")) > 0);
});

test("unsupported preflight headers and methods stay at the edge", async () => {
  const { calls, send } = mockOrigin();
  for (const [method, names] of [
    ["DELETE", "Content-Type"],
    ["PUT", "X-GameDeck, Authorization"],
  ]) {
    const response = await handle(
      request("/api/auth/login", {
        method: "OPTIONS",
        headers: {
          "Access-Control-Request-Method": method,
          "Access-Control-Request-Headers": names,
        },
      }),
      send,
    );
    assert.equal(response.status, 403);
    assert.equal(response.headers.has("Access-Control-Allow-Methods"), false);
  }
  assert.equal(calls.length, 0);
});

test("a declared body over the Nginx limit is rejected before upload to the VPS", async () => {
  const { calls, send } = mockOrigin();
  const response = await handle(
    request("/api/auth/login", {
      method: "POST",
      headers: { ...write, "Content-Length": "32769" },
      body: "a".repeat(32769),
    }),
    send,
  );
  assert.equal(response.status, 413);
  assert.equal(calls.length, 0);
  cors(response);
});

test("missing and foreign origins fail closed, including preflight", async () => {
  const { calls, send } = mockOrigin();
  for (const origin of [
    undefined,
    "null",
    pages + ".example.org",
    "https://other.github.io",
  ]) {
    for (const method of ["GET", "OPTIONS", "POST"]) {
      const req = request("/api/auth/login", { method, headers: write });
      if (origin) req.headers.set("Origin", origin);
      else req.headers.delete("Origin");
      const response = await handle(req, send);
      assert.equal(response.status, 403);
      assert.equal(response.headers.has("Access-Control-Allow-Origin"), false);
    }
  }
  assert.equal(calls.length, 0);
});

test("disallowed paths and methods and unsigned writes never reach the origin", async () => {
  const { calls, send } = mockOrigin();
  for (const path of [
    "/",
    "/login",
    "/assets/main.js",
    "/api",
    "/api-other/home",
    "//other.invalid/api/home",
    "/api/https://other.invalid",
    "/api/foo.bar",
    "/api/%2Foutside",
    "/api/%252e%252e/healthz",
  ]) {
    const response = await handle(request(path), send);
    assert.ok(response.status >= 400 && response.status < 500, path);
  }
  for (const method of ["DELETE", "PATCH"]) {
    const response = await handle(
      request("/api/home", { method, headers: write }),
      send,
    );
    assert.equal(response.status, 405);
  }
  for (const method of ["POST", "PUT"]) {
    for (const headers of [{}, { "X-GameDeck": "0" }]) {
      const response = await handle(
        request("/api/refresh", { method, headers }),
        send,
      );
      assert.equal(response.status, 403);
      cors(response);
    }
  }
  assert.equal(calls.length, 0);
});

test("API errors retain status, body, throttling hints and credentialed CORS", async () => {
  for (const status of [401, 403, 404, 422, 429]) {
    const { send } = mockOrigin(() =>
      Response.json(
        { detail: "API error" },
        { status, headers: { "Retry-After": "60" } },
      ),
    );
    const response = await handle(request("/api/auth/session"), send);
    assert.equal(response.status, status);
    assert.equal(response.headers.get("Retry-After"), "60");
    assert.match(response.headers.get("Cache-Control"), /no-store/);
    assert.deepEqual(await response.json(), { detail: "API error" });
    cors(response);
  }
});

test("a redirect or connection failure cannot disclose the upstream or replay a write", async () => {
  for (const reply of [
    () => Response.redirect("https://other.invalid/private", 307),
    () => {
      throw new Error("private diagnostic: " + upstream);
    },
  ]) {
    const { calls, send } = mockOrigin(reply);
    const response = await handle(
      request("/api/refresh", { method: "POST", headers: write }),
      send,
    );
    assert.equal(calls.length, 1);
    assert.equal(calls[0].redirect, "manual");
    assert.equal(response.status, 502);
    assert.equal(response.headers.has("Location"), false);
    cors(response);
    const { detail } = await response.json();
    assert.equal(typeof detail, "string");
    assert.doesNotMatch(detail, /private|duckdns|other\.invalid/i);
  }
});

test("HTML error pages from the VPS become sanitized JSON errors", async () => {
  for (const status of [500, 502, 503, 504]) {
    const { send } = mockOrigin(
      () =>
        new Response("<html>private diagnostics</html>", {
          status,
          headers: { "Content-Type": "text/html" },
        }),
    );
    const response = await handle(request("/api/home"), send);
    assert.equal(response.status, status === 504 ? 504 : 502);
    cors(response);
    const { detail } = await response.json();
    assert.equal(typeof detail, "string");
    assert.doesNotMatch(detail, /private|html|diagnostics/i);
  }
});

test("the upstream deadline aborts a stalled request and reports a readable 504", async () => {
  let aborted = false;
  const send = (_url, { signal }) =>
    new Promise((resolve, reject) => {
      const fallback = setTimeout(() => resolve(Response.json({})), 500);
      signal.addEventListener(
        "abort",
        () => {
          aborted = true;
          clearTimeout(fallback);
          reject(signal.reason);
        },
        { once: true },
      );
    });
  const response = await handle(request("/api/status"), send, 10);
  assert.equal(aborted, true);
  assert.equal(response.status, 504);
  cors(response);
  assert.equal(typeof (await response.json()).detail, "string");
});
