---
myst:
  html_meta:
    "description": "Known ploneasgi failures, what causes each, and how to fix it."
    "property=og:description": "Known ploneasgi failures, what causes each, and how to fix it."
    "property=og:title": "Troubleshoot"
---

(how-to-troubleshoot)=

# Troubleshoot

<!-- source: src/ploneasgi/settings.py, src/ploneasgi/zopeapp.py, src/ploneasgi/vhm.py, src/ploneasgi/zcml.py, src/ploneasgi/wsgi.py -->

This guide shows you how to diagnose known ploneasgi failures.
Each section names a symptom, its cause, and the fix.

(how-to-troubleshoot-localhost)=

## A probe to `localhost` cannot connect

The default `PLONE_HOST`, `0.0.0.0`, binds IPv4 only.
`localhost` can resolve to the IPv6 address `::1`, where nothing listens.
Some clients, such as `curl`, fall back to IPv4 and hide the problem.
Others, such as `ab`, fail.

Probe and benchmark `127.0.0.1` instead.

(how-to-troubleshoot-pool)=

## Startup warns that `PLONE_CONCURRENCY` exceeds the pool size

The log says:

```text
PLONE_CONCURRENCY=8 exceeds ZODB pool-size=7; requests will block waiting for connections. Raise pool-size in zope.conf.
```

Each worker holds a ZODB connection.
With more workers than connections, a request can wait for a connection after it got a worker.

Lower `PLONE_CONCURRENCY`, or raise `pool-size` in `zope.conf`.
{doc}`tune-concurrency` explains both.

(how-to-troubleshoot-ttfb)=

## Pages slow down while the access log shows a growing `ttfb`

Requests are waiting for a worker.
Every worker is busy rendering, or fetching a blob into the cache of a networked storage.

Raise `PLONE_CONCURRENCY` within the pool size, or enlarge the blob cache.
{doc}`tune-concurrency` describes both settings.

(how-to-troubleshoot-404)=

## A native route answers `404` through the proxy

The proxy rewrite names a path that enters no Plone site.
Check the site id in the rewrite's replacement.
{doc}`run-behind-a-proxy` shows a working rule.

Without a proxy, a native route enters the site named by `PLONE_SITE_ID`, `Plone` by default.
Set it when your site has another id.

(how-to-troubleshoot-501)=

## A native route answers `501 Not Implemented`

The proxy rewrite contains a `_vh_` segment, such as `/VirtualHostRoot/_vh_ClassicUI`.
Native routes do not support `_vh_` segments.
A websocket route behind such a rule closes with code `1011`.

Reach native routes through a rule without `_vh_`.

(how-to-troubleshoot-403)=

## A route registered in ZCML answers `403`

The request lacks the route's permission.
The route works.

Send credentials of a user who has the permission, for example with `curl -u`.

(how-to-troubleshoot-1006)=

## A browser's websocket closes with `1006` and keeps reconnecting

A refused websocket is rejected during the handshake by default.
A browser reports that as close code `1006`, the same code as a network failure.

Add `refuse="close"` to the websocket route.
A refused client then sees close code `1008`, and can stop reconnecting.
{doc}`add-a-native-route` describes the trade-off.

(how-to-troubleshoot-413)=

## An upload fails with `413`

The request body is larger than `PLONE_MAX_REQUEST_BODY_SIZE`, 1 GiB by default.
ploneasgi refuses it before Zope runs.

Raise the limit, or set it to `0` to remove it.
{doc}`run-a-deployment` explains the disk space a larger limit needs.

(how-to-troubleshoot-1012)=

## Websocket clients disconnect with `1012` during a deployment

The server is shutting down.
It closes every websocket with `1012` when it receives `SIGTERM`.

Have the client reconnect after a delay.

## Related

- {doc}`/reference/settings` lists every variable.
- {doc}`/reference/access-log` describes `ttfb` and `duration`.
