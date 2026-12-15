---
myst:
  html_meta:
    "description": "The Python, Plone, storage, and server versions that ploneasgi's continuous integration tests."
    "property=og:description": "The Python, Plone, storage, and server versions that ploneasgi's continuous integration tests."
    "property=og:title": "Compatibility"
---

(reference-compatibility)=

# Compatibility

<!-- source: .github/workflows/ci.yml, uv.lock, tests/bench/__init__.py -->

This page lists what ploneasgi's continuous integration runs on every pull request.
A combination is **tested** when a CI job runs it.
Everything else is **untested**.
ploneasgi makes no support commitment beyond this list.

(reference-compatibility-tested)=

## Tested

| Component | Version | CI job |
| --- | --- | --- |
| Python | 3.14 | every job |
| Operating system | Ubuntu, the GitHub Actions `ubuntu-latest` image | every job |
| Plone | `Products.CMFPlone` 6.2.2, with Zope 6.2 and ZODB 6.3 | Tests with Plone, both Plone benchmark jobs |
| FileStorage | the version in ZODB 6.3 | Starvation gate and live checks on Plone |
| ZEO | 6.2 | Starvation gate on networked storages |
| RelStorage | 4.3.0, on PostgreSQL 17 | Starvation gate on networked storages |
| PGJsonb | `zodb-pgjsonb` 1.19.0, on PostgreSQL 17, blobs in `bytea` | Starvation gate on networked storages |
| uvicorn | 0.52.1, with `httptools` 0.8.0 and `websockets` 17.0.1 | every test job |
| Starlette | 1.3.1 | every test job |
| anyio | 4.14.2 | every test job |

The versions are those in the repository's `uv.lock`.
They change when the lock file changes.

(reference-compatibility-untested)=

## Untested

- Python versions other than 3.14.
  The package declares `requires-python = ">=3.14"`.
- macOS and Windows.
  ploneasgi relies on POSIX behavior.
  Windows is out of scope.
- Plone versions other than 6.2.2.
- The PGJsonb S3 blob tier.
- A blob directory shared between several ZEO or RelStorage clients.
- Any reverse proxy.
  The Traefik rules in {doc}`/how-to-guides/run-behind-a-proxy` were run by hand.
- More than one ploneasgi process or replica.
  {func}`~ploneasgi.app.serve` runs one process.
  Several replicas behind a proxy, sharing ZEO or RelStorage, have been run by hand.
  No CI job runs them.

## Related

- {doc}`/concepts/when-to-use-ploneasgi` weighs what these results mean for a deployment.
- {doc}`/concepts/storages` explains how a blob is fetched on each networked storage.
- {doc}`/how-to-guides/reproduce-the-benchmarks` runs the same jobs locally.
