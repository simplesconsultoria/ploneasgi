---
myst:
  html_meta:
    "description": "Which Plone deployments ploneasgi helps, what it costs, and what has been verified."
    "property=og:description": "Which Plone deployments ploneasgi helps, what it costs, and what has been verified."
    "property=og:title": "When to use ploneasgi"
---

(concepts-when-to-use)=

# When to use ploneasgi

This page helps you decide whether ploneasgi fits your Plone deployment.
It covers what changes, which workloads gain, what you give up, and what has been verified.

(concepts-when-to-use-status)=

## Status

ploneasgi is alpha software.
Its API and its settings may change between releases.
Breaking changes are listed in the [changelog](https://github.com/simplesconsultoria/ploneasgi/blob/main/CHANGELOG.md).

(concepts-when-to-use-changes)=

## What changes and what stays

ploneasgi replaces the server layer only.
uvicorn and a short `server.py` take the place of waitress, `runwsgi`, and `zope.ini`.

Plone itself stays as it is.
Your `zope.conf`, your database, your add-ons, and your proxy rules keep working.
Zope still renders every page in a {term}`worker thread`, exactly as under waitress.

(concepts-when-to-use-gains)=

## Workloads that gain

The gain is largest where clients download large files over slow connections.
Under {term}`WSGI`, each such download holds a worker thread until the client has received the last byte.
A few slow clients can occupy every thread, and page requests then wait.
Under ploneasgi, the thread is released when Zope returns, and the file streams from the {term}`event loop`.
{doc}`why-asgi` shows the measurement.

A site also gains when it needs endpoints that do not fit ZPublisher.
Websockets and other {term}`native route`s run in the same process, authenticated through Plone.

A site whose traffic is short page renders gains little.
Rendering still needs a worker thread.
ploneasgi does not make it faster.

(concepts-when-to-use-costs)=

## What you give up

- **Python 3.14 only.**
  No other version is tested.
- **One process.**
  {func}`~ploneasgi.app.serve` runs a single uvicorn process.
  You scale it with threads, through `PLONE_CONCURRENCY`, up to the ZODB {term}`pool-size`.
- **Read-only native routes.**
  Every native-route call ends in a transaction abort.
  A route cannot write to the database.
- **Buffered uploads.**
  A request body is read completely before Zope runs.
  Bodies past 512 KB are written to a temporary file.
- **No health endpoint.**
  ploneasgi adds none.
  A probe requests a Plone page.
- **A cold blob still costs a worker.**
  On ZEO, RelStorage, and PGJsonb, the first read of a blob fetches it inside the worker thread.
  {doc}`storages` explains why the adapter cannot move that fetch.

(concepts-when-to-use-verified)=

## What has been verified

Continuous integration runs the starvation measurement on every pull request.
It runs on FileStorage, ZEO, RelStorage, and PGJsonb, on a real Plone site.
The test asserts categorical results only.
Under ploneasgi, every page request is answered.
Under a2wsgi, a general-purpose WSGI adapter for ASGI servers, none is.

Proxies, several replicas, and platforms other than Linux have not been tested by CI.
{doc}`/reference/compatibility` lists the exact versions and the untested combinations.

(concepts-when-to-use-evaluate)=

## How to evaluate it

Try it on a staging copy of your site first.
{doc}`/how-to-guides/migrate-from-waitress` keeps the waitress setup intact.
You can switch back at any time.
{doc}`/how-to-guides/run-a-deployment` describes how a ploneasgi process starts, answers probes, and shuts down.

## Related

- {doc}`why-asgi` explains the starvation problem.
- {doc}`the-adapter` explains how work and transfer are split.
- {doc}`/reference/compatibility` lists what is tested.
