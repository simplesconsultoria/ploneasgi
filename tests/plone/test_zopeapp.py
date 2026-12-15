"""The Zope-facing half of :mod:`ploneasgi.zopeapp`.

These need Zope importable but not a running site, so they take no layer — they
substitute a stub for ``Zope2.DB``. That is deliberate rather than lazy:
:func:`ploneasgi.zopeapp.lifespan` *closes* the database when told to, and the
tests that check it does would take the layer's down with every other test in
this directory.
"""

from ploneasgi.settings import Settings
from ploneasgi.zopeapp import check_concurrency_contract
from ploneasgi.zopeapp import lifespan

import asyncio
import logging
import pytest


class FakeDB:
    """Stands in for ``Zope2.DB``.

    :ivar pool_size: What :meth:`getPoolSize` reports.
    :ivar closed: Whether :meth:`close` was called.
    """

    def __init__(self, pool_size=7):
        self.pool_size = pool_size
        self.closed = False

    def getPoolSize(self):
        """The ZODB spelling, which is what the code under test calls."""
        return self.pool_size

    def close(self):
        self.closed = True


@pytest.fixture
def zope2(monkeypatch):
    """``Zope2`` with a stub database, restored on teardown.

    :param monkeypatch: pytest's patcher.
    :returns: The ``Zope2`` module.
    """
    import Zope2

    monkeypatch.setattr(Zope2, "DB", FakeDB(), raising=False)
    return Zope2


class TestConcurrencyContract:
    """More workers than ZODB connections means requests block, silently."""

    def test_warns_when_concurrency_exceeds_the_pool(self, zope2, caplog):
        zope2.DB.pool_size = 4

        with caplog.at_level(logging.WARNING, logger="ploneasgi.zopeapp"):
            check_concurrency_contract(Settings(concurrency=8))

        assert "exceeds ZODB pool-size" in caplog.text
        # The numbers have to be in the message: a warning that does not say
        # which two values disagree cannot be acted on.
        assert "8" in caplog.text
        assert "4" in caplog.text

    def test_silent_when_concurrency_fits(self, zope2, caplog):
        zope2.DB.pool_size = 8

        with caplog.at_level(logging.WARNING, logger="ploneasgi.zopeapp"):
            check_concurrency_contract(Settings(concurrency=4))

        assert caplog.text == ""

    def test_equal_is_within_contract(self, zope2, caplog):
        """The boundary. ``>`` not ``>=`` — a pool exactly the size of the
        worker count is the intended configuration, not a warning."""
        zope2.DB.pool_size = 4

        with caplog.at_level(logging.WARNING, logger="ploneasgi.zopeapp"):
            check_concurrency_contract(Settings(concurrency=4))

        assert caplog.text == ""

    def test_no_database_yet_is_not_an_error(self, zope2, caplog, monkeypatch):
        """Called before startup there is nothing to compare, and saying so
        with a traceback would be worse than saying nothing."""
        monkeypatch.setattr(zope2, "DB", None)

        with caplog.at_level(logging.WARNING, logger="ploneasgi.zopeapp"):
            check_concurrency_contract(Settings(concurrency=999))

        assert caplog.text == ""


class TestLifespan:
    """What ``runwsgi`` + waitress used to own: the orderly shutdown."""

    def test_closes_the_database_on_shutdown(self, zope2):
        async def cycle():
            async with lifespan(object()):
                assert zope2.DB.closed is False

        asyncio.run(cycle())
        assert zope2.DB.closed is True

    def test_closes_the_database_even_when_the_server_raises(self, zope2):
        """The close lives in a ``finally``; a crashing server must not leak
        the storage."""

        async def cycle():
            async with lifespan(object()):
                raise RuntimeError("server died")

        with pytest.raises(RuntimeError, match="server died"):
            asyncio.run(cycle())

        assert zope2.DB.closed is True

    def test_no_database_is_not_an_error(self, zope2, monkeypatch):
        monkeypatch.setattr(zope2, "DB", None)

        async def cycle():
            async with lifespan(object()):
                pass

        asyncio.run(cycle())  # must not raise

    def test_leaves_the_database_open_when_told_to(self, zope2):
        async def cycle():
            async with lifespan(object(), close_db=False):
                pass

        asyncio.run(cycle())
        assert zope2.DB.closed is False


def run_app_lifespan(app):
    """Enter and leave an app's composed lifespan, as a server would.

    :param app: The Starlette application.
    """

    async def cycle():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(cycle())


def wsgi_app(environ, start_response):
    """A WSGI app that is never called; only its presence matters here."""
    raise AssertionError("not called")


class TestWhoOpensTheDatabaseClosesIt:
    """``create_app``'s lifespan closes only a database it opened itself."""

    def test_a_prebuilt_app_leaves_the_database_open(self, zope2):
        """The test-layer case: closing would break every later test."""
        from ploneasgi.app import create_app

        app = create_app(Settings(access_log=False), wsgi_app=wsgi_app)
        run_app_lifespan(app)
        assert zope2.DB.closed is False

    def test_an_app_that_started_zope_closes_it(self, zope2, monkeypatch):
        from ploneasgi import zopeapp
        from ploneasgi.app import create_app

        monkeypatch.setattr(zopeapp, "build_wsgi_app", lambda settings: wsgi_app)
        monkeypatch.setattr(zopeapp, "check_concurrency_contract", lambda s: None)
        app = create_app(Settings(access_log=False))
        run_app_lifespan(app)
        assert zope2.DB.closed is True

    def test_the_documented_server_script_closes_it(self, zope2, monkeypatch, tmp_path):
        """What every documented ``server.py`` does: build the app first, to
        collect ZCML routes, then pass it in. ploneasgi opened that database,
        so it must still close it. Released in 1.0.0a1 without this, the
        database was never closed on shutdown."""
        from ploneasgi import zopeapp
        from ploneasgi.app import create_app
        from Zope2.Startup import run

        monkeypatch.setattr(run, "make_wsgi_app", lambda global_config, conf: wsgi_app)
        zope_conf = tmp_path / "zope.conf"
        zope_conf.write_text("")
        settings = Settings(access_log=False, zope_conf=zope_conf)

        built = zopeapp.build_wsgi_app(settings)
        app = create_app(settings, wsgi_app=built)
        run_app_lifespan(app)
        assert zope2.DB.closed is True
