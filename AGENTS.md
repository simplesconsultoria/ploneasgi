# AGENTS.md — ploneasgi

Guidance for anyone — human or agent — working on **ploneasgi**.

---

## Project overview

**ploneasgi** runs Plone under an ASGI server with no PasteDeploy `.ini` file, and
without spending a worker thread on a client's download.

The central claim, and the thing every change is measured against:

> Under WSGI a large download holds a worker thread for the duration of the
> *client's transfer*, not the duration of the work. Four slow clients take a
> four-thread site down. ASGI is the first architecture in which Plone can serve
> a large file without spending a thread on it.

This is **alpha** software: the API and settings may change between releases.
It was extracted from a proof of concept, and its numbers come from one
laptop — see "Evidence discipline".

---

## Tech stack

| Concern | Technology |
|---|---|
| Runtime | Python 3.14 only |
| ASGI framework | Starlette |
| Server | uvicorn (+ `httptools`, `websockets`; deliberately not `uvicorn[standard]`, which pulls uvloop) |
| Threading | anyio capacity limiters |
| ZCML | `zope.configuration`, `zope.component`, `zope.schema` |
| Packaging | uv, `hatchling` (version in `src/ploneasgi/__init__.py`) |
| Release | repoplone 2.x, PyPI trusted publishing |
| Tests | pytest |
| Lint/format | ruff |
| Changelog | towncrier |

---

## Project structure

```
ploneasgi/
├── src/ploneasgi/
│   ├── wsgi.py        # ASGI↔WSGI adapter — replaces a2wsgi
│   ├── accesslog.py   # ASGI-layer access log — replaces paste.translogger
│   ├── vhm.py         # VirtualHostMonster parsing + route dispatch
│   ├── zcml.py        # <ploneasgi:route /> directive + routes_from_registry
│   ├── context.py     # authenticated Plone context in a worker thread
│   ├── zopeapp.py     # Zope startup, lifespan, concurrency contract
│   ├── testing.py     # PloneSandboxLayer; needs the `testing` extra
│   ├── settings.py    # environment-only configuration
│   ├── app.py         # create_app / serve
│   └── meta.zcml      # directive declaration
├── tests/             # 161 tests, none of which need Plone
│   ├── plone/         # 59 more that do — skipped when Plone is absent
│   └── bench/         # live-server gates — deselected by default:
│                      #   3 `bench` (stand-in app), 20 `bench_plone` (real Plone),
│                      #   9 `bench_storage` (ZEO, RelStorage, PGJsonb × 3)
├── benchmarks/
│   ├── bench_adapter.py  # serves /page and /download under either adapter
│   ├── driver.py         # generates load: starve / throughput / capacity / routes
│   ├── run.py            # starts the server, runs a mode, always tears down
│   └── plone/            # the same, with a generated Zope instance as the app:
│                         #   make_instance, create_content, serve, test routes
├── docs/              # Sphinx + MyST documentation, its own uv project
│   ├── docs/          #   sources: tutorials, how-to-guides, concepts, reference
│   └── styles/        #   Vale config; project terms in config/vocabularies/Base
└── news/              # towncrier fragments
```

---

## The rule that shapes everything: stay Zope-free

`wsgi.py`, `accesslog.py` and `vhm.py` **must never import Zope, Plone or the
ZODB** — not at module level, not lazily. They are general ASGI middleware and
are tested as such.

`context.py` and `zopeapp.py` are the only modules that touch Plone, and they
import it **inside functions**, never at module scope. `testing.py` is the one
exception and imports Plone at module scope — it is an optional import path
behind the `testing` extra, which is why nothing else in the package may import
it. `zcml.py` sits in between:
it needs `zope.configuration`, which is *not* Zope — a small pure-Python closure
with no ZODB. Its permission guard resolves ids through `zope.security`, and
imports it inside the function that runs in the worker thread, where Plone is
present by definition.

The check is mechanical, and CI should keep running it:

```bash
make test-no-plone   # asserts Products, Zope2, AccessControl, plone are all absent
```

If that target ever needs Plone installed to pass, something has moved to the
wrong side of the line.

---

## Development workflow

```bash
make install         # package + test dependencies
make install-plone   # adds Plone and the test layer's harness
make test            # whatever the venv supports: 161, or 220 with Plone
make test-no-plone   # asserts Plone is absent, then runs the 161
make test-plone      # asserts Plone is present, then runs the 59
make bench-test      # asserts the starvation claim; needs a live server
make bench-plone     # the same claim and the live checks, on a real instance
make bench-storage   # the claim on ZEO, RelStorage, PGJsonb; needs Docker
make bench-compare   # interleaved ploneasgi vs a2wsgi throughput
make bench-routes    # native-route req/s: one context per request vs two
make lint            # read-only — safe for CI
make format          # the writing one
make changelog       # preview the towncrier draft
make build           # sdist + wheel
make release VERSION=1.0.0a1  # maintainers only; see "Releasing"
make docs-install    # the documentation toolchain, in docs/.venv
make docs-html       # build the docs into docs/_build/html
make docs-vale       # style check; fails on warnings, as CI does
make docs-linkcheck  # broken links
```

`make lint` passes `--no-fix` on purpose: the ruff config sets `fix = true`, so
plain `ruff check` rewrites the tree. A check target must never modify files.

---

## Documentation

The docs follow Diátaxis and the Plone documentation style: one sentence per
line, `html_meta` front matter, a label, one H1, and a closing "Related"
section. Reference pages describe only, and carry a `<!-- source: … -->`
comment naming the code they describe; when that code changes, the page changes
in the same commit. The API pages are pure `automodule`, so docstrings are
documentation — keep them reStructuredText.

Every command, output and URL in the tutorial was run against a fresh project.
Re-run it when the server script, the directive or the install line changes.
`.github/workflows/docs.yml` builds on every pull request and deploys `main` to
GitHub Pages. There is one set of docs, for `main`; it is not versioned per
release.

Every claim the docs make about performance, security, compatibility,
production readiness or shutdown behaviour must point to a test, the code, or a
maintainer decision. When reviewing a docs change, check each such sentence
against its source; "it should work" is not a source.

- `reference/compatibility.md` lists only what CI runs, with versions from
  `uv.lock`. It changes in the same commit as `ci.yml`, a storage fixture, or a
  lock bump that moves a listed version. "Untested" is the honest default.
- `how-to-guides/run-a-deployment.md` describes uvicorn's shutdown, read from
  its source and checked live on 0.52.1. Re-check it when uvicorn's minor
  version moves.

---

## Evidence discipline

This package's whole pitch is a performance and capacity claim, so the standard
for asserting one is higher than usual.

- **Interleave and repeat benchmarks.** Never run all of arm A then all of arm B
  — the machine drifts between blocks and the drift lands on the comparison. Use
  at least 3 repetitions and report the spread, not just a mean. A single run is
  noise. `make bench-compare` does the alternation for you.
- **Benchmark `127.0.0.1`, never `localhost`.** uvicorn on `0.0.0.0` is IPv4-only;
  `ab` resolves `localhost` to `::1` and fails, while `curl` silently falls back
  and hides it.
- **The harness is three pieces, and they are separate on purpose.**
  `bench_adapter.py` serves, `driver.py` measures, `run.py` owns the server's
  lifecycle around a run. The server is always a *subprocess*: hosting it
  in-process would put uvicorn's event loop in the same interpreter as the client
  driving it, which is the one arrangement guaranteed to misreport this package's
  central claim.
- **Assert categorical results only.** `make bench-test` gates on 12/12 versus
  0/12 page probes, which survives being measured on whatever machine CI
  allocated. Never assert a MiB/s threshold — put those numbers in a commit
  message, with the spread and the machine.
- **The a2wsgi arm must keep failing.** `TestA2wsgiStarves` pins the incumbent
  behaviour; if it ever stops starving, the load has stopped being slow enough or
  the body has stopped streaming, and every ploneasgi assertion beside it has
  quietly become a tautology.
- **Read the installed library's source before attributing a cost.** The venv is
  right there and it is cheaper than a wrong hypothesis. The a2wsgi overhead was
  first blamed on `h11`; reading `a2wsgi/wsgi.py` showed the real mechanism was a
  blocking cross-thread round trip per chunk.
- **Say where a number came from.** Throughput measured on a warm page cache over
  loopback is not a production profile. Starvation results are categorical and
  travel much better than MiB/s.

---

## Testing conventions

- Tests are driven through the **raw ASGI protocol**, not Starlette's
  `TestClient` — that keeps every `http.response.body` event visible, which is
  the behaviour this package exists to control.
- **Mutation-test anything security-related.** A passing security test proves
  nothing until you have watched it fail: swap `restrictedTraverse` for
  `unrestrictedTraverse`, or delete `noSecurityManager()` from a teardown, and
  confirm the intended test breaks. A test that survives the mutation is
  decoration.
- **Unit tests are not enough for the Plone-facing paths.** The suite was fully
  green while native routes rejected the Zope *root* administrator, because the
  code asked only `portal.acl_users`. Only a real server found it. Anything
  touching authentication or traversal gets checked against a running instance.
- Plone-dependent tests need the **functional** layer, not integration. Anything
  that commits so a second connection can see it will hit
  `plone.testing.zope.TestIsolationBroken` under the integration layer — loudly,
  which is the good case. The bad case is the test that *doesn't* commit: it
  passes under either layer while proving nothing about cross-thread visibility.
  Verified by mutation: swapping the `portal` fixture to `integration` errors 5
  of 7 authorization tests and leaves 2 passing vacuously.
- The Zope-free rule is checked **two** ways. `make test-no-plone` removes Plone
  from the environment; `tests/test_zopeapp.py::TestStaysZopeFree` imports each
  module in a subprocess and inspects `sys.modules`. Only the second one still
  works in a job that has Plone installed — which is every job running the other
  half of the suite.

---

## Invariants that must not regress

- **Zope traffic passes through untouched.** In `vhm.py`, any request whose
  rewritten path does not start with the reserved prefix must reach the WSGI
  mount with its scope *identical* — same object, no added keys, `Host` header
  unmodified. Rewriting Zope's path corrupts every URL Plone generates, which is
  worse than any routing bug. `TestZopeTrafficIsUntouched` exists for this alone.
- **The adapter must not buffer streamed responses.** Never wrap the app in
  Starlette's `BaseHTTPMiddleware`; it pumps responses through memory streams and
  silently undoes the streaming.
- **A route with no permission is a configuration error.** `<ploneasgi:route />`
  refuses to register one unless it says `unguarded="true"`. A forgotten
  permission and a deliberately open endpoint must never look identical.
- **One context per native HTTP request.** The guard and the sync handler
  share one `run_authenticated` call — one thread hop, one connection, one
  authentication. `TestOneContextPerRequest` counts `db.open()`; a second
  call queues behind page renders on the shared limiter, and `make
  bench-routes` shows what that costs.
- **Discovery stays explicit.** `create_app` scans nothing and looks nothing up.
  ZCML-registered routes reach it because the project calls
  `routes_from_registry()` and passes the result in.

---

## Coding conventions

- Type hints on new code.
- Docstrings in **reStructuredText** — `:param:`, `:returns:`, `:raises:`. Never
  Google or NumPy style.
- Comments explain *why*, especially where the obvious implementation is wrong.
  Several modules encode hard-won traps this way; do not strip them as noise.
- Imports follow the ruff isort config: single line, no sections, `from` first.
- Concrete return types (`list`, `dict`) rather than abstract ones, unless the
  function genuinely branches.

---

## What NOT to do

- Do not import Zope or Plone from `wsgi.py`, `accesslog.py` or `vhm.py`.
- Do not add a registration framework, entry-point scanning or a middleware
  registry to `create_app`. The moment one appears, PasteDeploy has been
  reinvented with extra steps.
- Do not quote a performance delta from a single, non-interleaved run.
- Do not claim the access log's `bytes` is what the client received. The
  adapter stops at `http.disconnect` and marks `incomplete=client-gone`, but
  bytes already handed to uvicorn may never have left the socket buffer.
- Do not let a test's fake `receive` raise or return `http.disconnect` once
  its messages run out, unless the test is about a disconnect: the adapter
  watches `receive` while streaming. Use `tests.receiver`, which waits, as a
  server does.
- Do not use `unrestrictedTraverse` plus a permission check on the target. That
  skips the checks on every intermediate step, which is the shape of most
  path-traversal disclosure bugs.
- Do not widen `requires-python` without a CI matrix that actually exercises the
  added versions.

---

## Known gaps

- **`build_wsgi_app` is unit-tested with Zope's `make_wsgi_app` stubbed out.**
  Starting a real Zope from it is exercised end to end by `make bench-plone`,
  which generates an instance, serves it, and checks that `SIGTERM` closes the
  database.
- PGJsonb's S3 tier is untested (it would need MinIO); its PostgreSQL `bytea`
  blobs are covered by `make bench-storage`. ZEO and RelStorage run with
  unshared blob directories only.
- On a networked storage the first read of a blob is fetched *in the worker
  thread*, while ZODB unghosts the `Blob` — 3.7 s for 50 MB on RelStorage, one
  laptop. The claim holds (that is work, not transfer), but a burst of cold
  large downloads can occupy every worker. Nothing in the adapter can move it:
  it happens inside the WSGI call.
- POSIX only, for the unlink-safety argument in the adapter.

---

## Changelog

- Every feature or bugfix **must** include a news fragment in `news/`.
- With an issue: `news/<issue-number>.<type>`. Without: `news/+<slug>.<type>`.
- Types: `breaking`, `feature`, `bugfix`, `documentation`, `internal`, `tests`.
- Past tense, user-oriented, ending with `@github_username`.
- Run `make changelog` to preview before committing.

---

## Releasing

- A maintainer releases with `make release VERSION=…`. repoplone (pinned in the
  `release` dependency group, configured by `repository.toml`) bumps the
  version, builds the changelog from `news/`, tags, and creates the GitHub
  release.
- Publishing the GitHub release runs `.github/workflows/release.yml`, which
  builds and uploads to PyPI through trusted publishing: no token is stored
  anywhere. A failed upload is retried by running that workflow by hand with
  the tag.
- The version is written in one place, `__version__` in
  `src/ploneasgi/__init__.py`; hatchling reads it and repoplone rewrites it
  through `hatch version`. `version.txt` holds the repository's version for
  repoplone. Neither `uv.lock` records it, so a release does not stale them.
- Never edit the version by hand outside a release.
