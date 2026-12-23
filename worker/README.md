# GameDeck API Worker

This Worker proxies the GitHub Pages app's JSON API to the existing HTTPS
Nginx site on the VPS. It has no account identifiers, API keys, storage
bindings, scheduled tasks or runtime dependencies. The source and Wrangler
configuration contain only public routing information. Do not copy the VPS
environment file here.

## Deploy and verify

Use Node 24 and run these commands from `worker/` on a development machine.

```sh
node --test test/proxy.test.mjs
npx --yes wrangler@4.177.0 deploy --dry-run
npx --yes wrangler@4.177.0 login --use-keyring --scopes account:read user:read workers_scripts:write
npx --yes wrangler@4.177.0 whoami
npx --yes wrangler@4.177.0 deployments list --name gamedeck-api
```

Authorize Wrangler in the browser. Add `--device` to the login command if
the localhost callback is unavailable. Use the same Cloudflare account on
each deployment. A new account may need to select a free subdomain under
**Workers & Pages**. Keep the existing subdomain if one is already assigned.

The first deployment should report no existing Worker with this name. If an
unrelated service owns the name, choose a different Worker name in
`wrangler.jsonc` before proceeding. Check the upstream hostname and allowed
Pages origin in `src/index.mjs` against the VPS's `GAMEDECK_ORIGIN` and
`GAMEDECK_PAGES_ORIGIN`. The latter is the origin only, without the project path.

```sh
npx --yes wrangler@4.177.0 deploy --strict
node verify.mjs https://gamedeck-api.YOUR-SUBDOMAIN.workers.dev
```

Replace the example with the exact HTTPS URL from Wrangler, without a trailing
slash. The anonymous smoke check verifies the real upstream, origin policy,
preflight and session guard. Do not switch Pages until a browser test of the
candidate build on the Pages origin also passes. Check sign-in, a private
page after reload, search, a settings request, logout and a subsequent 401.
Confirm the browser sends API traffic only to the verified Worker.

## Operating notes

- The only public endpoint without an Origin header is `GET /healthz`.
  The Worker handles preflight locally. An allowed API request makes a
  single HTTPS fetch with a 15-second deadline. Redirects fail closed.
- The Worker terminates TLS, so it processes login requests and the opaque
  session cookie in transit. It does not store them. Request logging is
  disabled. Authentication, password hashes and session revocation remain on
  the VPS. Do not log request/response bodies or cookies during debugging.
- The browser scopes the host-only cookie to the Worker. A hostname change
  requires a fresh login. The Worker does not need its own signing key.
- The project uses only standard Workers functionality. Check the
  [free plan limits](https://developers.cloudflare.com/workers/platform/limits/)
  in Cloudflare if traffic grows. No paid plan or extra VPS service is needed.
- The upstream DNS record and certificate must remain valid. Keep the VPS
  site running when deploying or rolling back the Worker. If a release fails,
  restore the last working version in **Workers & Pages → Deployments**.
