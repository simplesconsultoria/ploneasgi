# Changelog

<!--
   You should *NOT* be adding new change log entries to this file.
   You should create a file in the news directory instead.
   For helpful instructions, please see:
   https://github.com/plone/plone.releaser/blob/master/ADD-A-NEWS-ITEM.rst
-->

<!-- towncrier release notes start -->

## 1.0.0a2 (2026-12-15)


### Bug fixes:

- Fixed the ZODB never being closed on shutdown when `create_app` gets the WSGI app that `build_wsgi_app` returned, which is what every documented `server.py` does. A database ploneasgi opened is now closed and its FileStorage index saved, while a test layer's database still stays open. @ericof [#16](https://github.com/simplesconsultoria/ploneasgi/issues/16)


### Documentation:

- The tutorial and the guides now install ploneasgi from PyPI instead of from the GitHub repository. @ericof 

## 1.0.0a1 (2026-12-15)


### Breaking changes:

- Changed native HTTP route handlers registered with `<ploneasgi:route />` to sync functions, `handler(ctx, request)`, that return a Starlette `Response`: they run in a worker thread inside the context the permission was checked in, so a request opens one ZODB connection and authenticates once instead of twice. The request body is read before the handler runs and reaches `ctx.request.form`; `NotAuthenticated` becomes a 401, `Unauthorized` a 403 and a malformed body a 400. Websocket handlers are unchanged. @ericof [#5](https://github.com/simplesconsultoria/ploneasgi/issues/5)


### New features:

- Added `refuse="close"` to websocket routes: a refused client's socket is accepted and closed with code 1008, which a browser can see, instead of a handshake rejected with HTTP 403, which a browser reports as 1006 like a network failure. The documentation now describes both. @ericof [#7](https://github.com/simplesconsultoria/ploneasgi/issues/7)
- `create_app` now leaves the database open on shutdown when it was given a `wsgi_app`, since it did not open it, so a test can enter the application's lifespan without closing the test layer's database. @ericof [#8](https://github.com/simplesconsultoria/ploneasgi/issues/8)
- Added VirtualHostMonster support for native routes, so they are reachable through the rewrite a deployment already emits and need no additional reverse-proxy rule. @ericof 
- Added `PLONE_MAX_REQUEST_BODY_SIZE` (default 1 GB, as in waitress): larger request bodies are refused with a 413 before Zope runs. @ericof 
- Added `ploneasgi.context.run_authenticated`, which gives a native ASGI route an authenticated Plone context — ZODB connection, current site and security manager — inside a worker thread, and tears it down afterwards. @ericof 
- Added `ploneasgi.testing`, a `PloneSandboxLayer` with integration and functional variants, so projects can test code that reaches Plone from a worker thread. Install it with the `testing` extra. @ericof 
- Added `ploneasgi.wsgi.WSGIMiddleware`, an ASGI/WSGI adapter that streams response bodies from the event loop instead of the worker thread, so a slow client no longer pins a thread for the length of its download. @ericof 
- Added a `<ploneasgi:route />` ZCML directive so add-ons can register native ASGI routes, with a permission — named by its id, as in any other ZCML directive — checked against the portal before the handler runs. @ericof 
- Added an ASGI-layer access log covering every route, including websockets, and recording time-to-first-byte separately from total duration. Replaces `paste.translogger`. @ericof 
- Native routes now share the WSGI requests' worker budget: `create_app` publishes the adapter's limiter as `app.state.zodb_limiter`, and `run_authenticated` uses it unless given one. @ericof 
- The adapter now stops streaming a response when the client disconnects, instead of reading the body to the end, and the access log marks such a request `incomplete=client-gone`. An upload cut short by a disconnect is no longer passed to Zope. @ericof 


### Internal:

- Prepared releases with repoplone 2.x, published to PyPI by trusted publishing from GitHub Actions; the build backend is now hatchling, which reads the version from `ploneasgi.__version__`. @ericof [#12](https://github.com/simplesconsultoria/ploneasgi/issues/12)
- Added continuous integration that runs the lint, both halves of the test suite and the starvation benchmark gate on every pull request, a change log check for news fragments, and weekly Dependabot updates for GitHub Actions and Python dependencies. @ericof 
- Made the documentation build fail on any Sphinx warning, in CI and in make docs-html. @ericof 
- Tested against Plone 6.2.2, with the lock file moved to the versions of its release constraints. @ericof 


### Documentation:

- The tutorial now shows the project layout after the route is written, so `endpoints.py` is not missed. @ericof [#9](https://github.com/simplesconsultoria/ploneasgi/issues/9)
- Added pages for deciding whether ploneasgi fits a deployment, the tested versions, running a deployment, and troubleshooting. The homepage now has entry points by goal and states the alpha status. The migration guide covers validation and rollback, and the route guide compares ZCML routes with routes passed to `create_app`. @ericof [#14](https://github.com/simplesconsultoria/ploneasgi/issues/14)
- Added documentation, published to GitHub Pages: a tutorial, how-to guides, concepts, and a reference for settings, the route directive, the access log, and the Python API. @ericof 


### Tests

- Added `make bench-routes`, which serves a native route checked and run in one context beside the same route checked and run in two, and compares their requests per second, on their own and beside page renders. @ericof [#5](https://github.com/simplesconsultoria/ploneasgi/issues/5)
- Added `make bench-plone`, which runs the starvation gate against a generated Plone instance and checks VirtualHostMonster rewrites, streamed downloads and the ZCML route guard on a running server. @ericof 
- Added `make bench-storage`, which runs the Plone starvation gate on ZEO, RelStorage and PGJsonb with cold blob caches, starting PostgreSQL in Docker or using `BENCH_PG_DSN`. @ericof 
- Added a self-contained benchmark harness: `benchmarks/driver.py` generates load, `benchmarks/run.py` starts and stops the server around it, and `make bench-starve` / `bench-throughput` / `bench-capacity` / `bench-compare` drive them. `make bench-test` runs the starvation claim as an assertion, including the a2wsgi arm that must starve for the comparison to mean anything. @ericof 
- Added coverage for `context.py` and `zopeapp.py`, the two modules that need a real Plone and previously had none. The security assertions were mutation-tested, and the Zope-free import boundary is now checked in-process as well as by `make test-no-plone`. @ericof
