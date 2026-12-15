"""The orderly shutdown, checked against a running instance.

``serve.py`` composes the app the way every documented ``server.py`` does: it
builds the WSGI app itself, to collect ZCML routes, and passes it to
``create_app``. 1.0.0a1 shipped with that path never closing the database,
while the unit suite stayed green. So the close is checked here, on a real
server stopped with ``SIGTERM``, as a service manager stops it.

A module of its own: the ``live`` fixture keeps a server on the same
FileStorage for the whole of ``test_plone_live``, and FileStorage admits one
process at a time.
"""

from . import plone_server

import pytest


pytestmark = pytest.mark.bench_plone


def test_sigterm_closes_the_database(plone_instance, tmp_path):
    log = tmp_path / "server.log"
    with plone_server(plone_instance, log):
        pass  # leaving the block sends SIGTERM and waits for the exit

    text = log.read_text()
    assert "Application shutdown complete" in text, text[-2000:]
    assert "Closing ZODB" in text, text[-2000:]
