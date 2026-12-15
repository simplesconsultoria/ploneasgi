---
myst:
  html_meta:
    "description": "Start, probe, size, and stop a ploneasgi process under a service manager or a container runtime."
    "property=og:description": "Start, probe, size, and stop a ploneasgi process under a service manager or a container runtime."
    "property=og:title": "Run a deployment"
---

(how-to-run-a-deployment)=

# Run a deployment

<!-- source: src/ploneasgi/app.py, src/ploneasgi/zopeapp.py, src/ploneasgi/wsgi.py; uvicorn 0.52.1 server.py -->

This guide shows you how to run ploneasgi under a service manager, such as systemd, or a container runtime, such as Docker.
It covers the start command, health probes, process sizing, uploads, logs, and shutdown.

ploneasgi is alpha software.
Run it on a staging copy of your site before you run it in production.

(how-to-run-a-deployment-start)=

## Start the process

Run the server script with the project's environment:

```shell
uv run python server.py
```

Set the configuration in environment variables, or in a `.env` file next to `server.py`.
{doc}`/reference/settings` lists every variable.

The port opens only after Zope has started and the ZCML has run.
A process that listens is ready to serve.

(how-to-run-a-deployment-size)=

## Size the process

{func}`~ploneasgi.app.serve` runs one uvicorn process.
Scale it with threads.
Set `PLONE_CONCURRENCY` to the number of requests Zope may render at once, and keep it at or below the ZODB {term}`pool-size`:

```shell
PLONE_CONCURRENCY=6
```

{doc}`tune-concurrency` explains each limit.

To serve more traffic than one process can, run several replicas behind your proxy.
They need a storage that several clients can share, such as ZEO or RelStorage.
No CI job tests replicas.
Test them on your own setup.

(how-to-run-a-deployment-probe)=

## Probe its health

ploneasgi has no health endpoint.
Point the probe at a Plone page that anonymous users can read:

```shell
curl -fsS -o /dev/null http://127.0.0.1:8080/Plone
```

Probe `127.0.0.1`, not `localhost`.
The default `PLONE_HOST`, `0.0.0.0`, binds IPv4 only, and `localhost` can resolve to the IPv6 address `::1`.

(how-to-run-a-deployment-uploads)=

## Plan disk space for uploads

ploneasgi reads a request body completely before Zope runs.
A body up to 512 KB stays in memory.
A larger body is written to a temporary file, in the directory that the `TMPDIR` environment variable names.

Give that directory room for the largest upload, times the number of uploads you expect at once.
`PLONE_MAX_REQUEST_BODY_SIZE` caps one body, 1 GiB by default:

```shell
PLONE_MAX_REQUEST_BODY_SIZE=104857600
```

A body past the limit gets a `413` before Zope runs.

(how-to-run-a-deployment-logs)=

## Read the logs

ploneasgi writes every log line to standard output.
Let the service manager or the container runtime collect it.

`PLONE_LOG_LEVEL` sets the level, `INFO` by default.
`PLONE_ACCESS_LOG=1` adds one line per request.
{doc}`/reference/access-log` describes its fields.

(how-to-run-a-deployment-stop)=

## Stop the process

Send `SIGTERM`, which is what systemd and `docker stop` send.
The process then does the following, in order:

1. It stops accepting connections.
1. It closes every open websocket with close code `1012`.
1. It waits for each download in progress to finish, however long that takes.
1. It closes the ZODB, and logs `Closing ZODB`.
1. It exits, ended by the same `SIGTERM`.

A service manager kills the process when its stop timeout runs out.
A killed process cuts off the downloads in progress and leaves the ZODB without a clean close.
Set the timeout longer than your slowest expected download.
For Docker, the default is 10 seconds:

```shell
docker stop --timeout 120 my-site
```

In Docker Compose, set `stop_grace_period`.
In systemd, set `TimeoutStopSec`.

A second {kbd}`Ctrl+C` in a terminal forces the exit at once.
It skips the wait and the ZODB close.

Clients of websocket routes see close code `1012`, which means the service is restarting.
Have them reconnect after a delay.

## Related

- {doc}`migrate-from-waitress` moves an existing site to ploneasgi.
- {doc}`run-behind-a-proxy` puts the process behind your proxy.
- {doc}`troubleshoot` lists known failures and their causes.
- {doc}`/reference/compatibility` lists what is tested.
