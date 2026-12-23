// Anonymous deployment check. No real credentials or session cookies are used.
import assert from "node:assert/strict";

const site = "https://hamidgholami8008.github.io";
const worker = process.argv[2] || process.env.VITE_API_ORIGIN;
assert.match(worker || "", /^https:\/\/[a-z0-9-]+\.[a-z0-9-]+\.workers\.dev$/);

async function check(path, status, options = {}) {
  const response = await fetch(worker + path, {
    redirect: "error",
    signal: AbortSignal.timeout(20000),
    ...options,
  });
  assert.equal(
    response.status,
    status,
    `${path} returned HTTP ${response.status}`,
  );
  assert.match(response.headers.get("cache-control") ?? "", /no-store/i);
  if (options.headers?.Origin === site) {
    assert.equal(response.headers.get("access-control-allow-origin"), site);
    assert.equal(
      response.headers.get("access-control-allow-credentials"),
      "true",
    );
  } else {
    assert.equal(response.headers.get("access-control-allow-origin"), null);
  }
  return response;
}

assert.deepEqual(await (await check("/healthz", 200)).json(), { ok: true });
const preflight = await check("/api/auth/login", 204, {
  method: "OPTIONS",
  headers: {
    Origin: site,
    "Access-Control-Request-Method": "POST",
    "Access-Control-Request-Headers": "content-type,x-gamedeck",
  },
});
assert.match(preflight.headers.get("access-control-allow-methods"), /POST/);
assert.match(
  preflight.headers.get("access-control-allow-headers"),
  /x-gamedeck/i,
);
await check("/api/auth/session", 401, { headers: { Origin: site } });
await check("/api/status", 403, { headers: { Origin: "https://example.org" } });
await check("/login", 404);
console.log(
  "GameDeck upstream, CORS, authentication guard and route checks passed.",
);
