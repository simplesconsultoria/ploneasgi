"""A ZCML directive for registering native ASGI routes.

An add-on cannot edit the project's ``server.py``, so there has to be *some* way
for it to contribute a websocket endpoint or a native HTTP route. In this
ecosystem that mechanism is ZCML, and this module supplies one directive::

    <configure xmlns:ploneasgi="http://namespaces.plone.org/ploneasgi">
      <ploneasgi:route
          path="/notify"
          handler=".endpoints.notify"
          type="websocket"
          permission="cmf.ManagePortal"
          />
    </configure>

Paths are relative to a reserved prefix (``/++asgi++`` by default), so that one
lands at ``/++asgi++/notify``. That is not cosmetic: it is what keeps a
deployment to a *single* proxy rule.
:class:`ploneasgi.vhm.VirtualHostMiddleware` recognizes the prefix inside an
ordinary VirtualHostMonster rewrite, so registering a new route needs no
infrastructure change — and the Plone site comes out of the rewrite rather than
being restated in every path.

Two deliberate limits, both consequences of how ZCML actually works:

* **Registrations are process-wide, not per-site.** ZCML executes once at
  startup into the *global* registry; local (persistent) registrations live in
  the ZODB and can change at runtime, so a startup snapshot of them would go
  stale the moment an add-on is installed. Which site a *request* enters is
  resolved per request from the rewrite, so one registration serves every site.
* **Discovery is explicit.** :func:`routes_from_registry` is called by the
  project, not by :func:`ploneasgi.app.create_app`. "Adding a route means passing
  a route" still holds; this just lets an add-on put one in the pile.

The ``permission`` attribute is the reason this is worth having over a plain list
of routes. It is checked against the portal, inside
:func:`ploneasgi.context.run_authenticated`, before the handler is entered — so
an endpoint cannot forget to authorize itself.

The two route types run differently, because they last differently:

* An **http** handler is a sync function, called in the worker thread inside
  the same context the permission was checked in::

      def whoami(ctx: PloneContext, request: Request) -> Response:
          return JSONResponse({"user": ctx.user.getUserName()})

  One thread hop, one ZODB connection, one authentication per request. A
  ``StreamingResponse`` or ``FileResponse`` still sends its body on the event
  loop, after the thread is released.
* A **websocket** handler is ``async def handler(websocket)``. A session lasts
  as long as the client stays, and must not hold a worker thread; the check
  runs in a call of its own before the socket is accepted.
"""

from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from functools import partial
from http import HTTPStatus
from ploneasgi.context import NotAuthenticated
from ploneasgi.context import run_authenticated
from ploneasgi.context import SiteNotFound
from ploneasgi.vhm import DEFAULT_PREFIX
from ploneasgi.vhm import SITE_KEY
from ploneasgi.wsgi import BodyTooLarge
from ploneasgi.wsgi import ClientGone
from ploneasgi.wsgi import MAX_BODY_SIZE
from ploneasgi.wsgi import read_body
from starlette.responses import PlainTextResponse
from starlette.responses import Response
from starlette.routing import BaseRoute
from starlette.routing import Route
from starlette.routing import WebSocketRoute
from typing import Any
from zope.configuration.fields import GlobalObject
from zope.interface import Interface
from zope.schema import Bool
from zope.schema import TextLine

import logging


logger = logging.getLogger("ploneasgi.zcml")

HTTP = "http"
WEBSOCKET = "websocket"

#: Websocket close code for a policy violation (RFC 6455). Used when a
#: connection is refused for lack of a permission. A client only ever sees it
#: when the route refuses with :data:`REFUSE_CLOSE`; see there.
WS_POLICY_VIOLATION = 1008

#: Refuse a websocket by closing it before it is accepted. The server rejects
#: the handshake with HTTP ``403`` and sends no close frame, so nothing confirms
#: that the endpoint exists. A browser exposes neither the status nor a close
#: code to the page: ``onclose`` fires with ``1006``, exactly as for a network
#: failure, so a client cannot tell a refusal from an outage.
REFUSE_REJECT = "reject"

#: Refuse a websocket by accepting it and closing at once with
#: :data:`WS_POLICY_VIOLATION`. A browser sees ``1008`` and can stop
#: reconnecting; the price is confirming that the endpoint exists. Opt-in, for
#: routes where that is no secret.
REFUSE_CLOSE = "close"


class IASGIRouteRegistration(Interface):
    """Marker for a registered route, so the registry can be queried for them."""


@dataclass(frozen=True)
class ASGIRoute:
    """One registered route, as declared in ZCML.

    :ivar path: Path pattern, relative to the reserved prefix.
    :ivar handler: The endpoint callable: ``handler(ctx, request)`` returning a
        ``Response`` for http, ``async handler(websocket)`` for websocket.
    :ivar type: ``http`` or ``websocket``.
    :ivar methods: HTTP methods; ignored for websocket routes.
    :ivar permission: Id of the permission required on the portal, or ``None``.
    :ivar site: Fallback site id for requests arriving with no VHM rewrite.
    :ivar name: Route name.
    :ivar refuse: How a websocket that fails the check is refused:
        :data:`REFUSE_REJECT` or :data:`REFUSE_CLOSE`.
    """

    path: str
    handler: Callable[..., Any]
    type: str = HTTP
    methods: tuple[str, ...] = field(default_factory=lambda: ("GET",))
    permission: str | None = None
    site: str | None = None
    name: str = ""
    refuse: str = REFUSE_REJECT


def _site_for(scope: Any, route: ASGIRoute) -> str:
    """Determine which Plone site a request is addressed to.

    The proxy's VirtualHostMonster rewrite is authoritative when present: it
    reflects the host the client actually asked for, which is the whole point of
    virtual hosting. ``site=`` on the directive is the fallback for direct
    access with no proxy in front, which in practice means development.

    :param scope: The ASGI connection scope.
    :param route: The registered route.
    :returns: The site id.
    :raises SiteNotFound: When nothing names a site.
    """
    site = scope.get(SITE_KEY) or route.site
    if not site:
        raise SiteNotFound(
            f"no site for {route.path!r}: the request carried no VirtualHostBase "
            'rewrite, the route declares no site="...", and no default site is '
            "configured (PLONE_SITE_ID)"
        )
    return site


def _permission_title(permission_id: str) -> str | None:
    """Translate a ZCML permission id into the title Zope checks against.

    ZCML names permissions by id (``zope2.View``, ``cmf.ManagePortal``), the
    convention of every other directive a Plone developer writes. Zope's
    security machinery knows them only by title (``View``, ``Manage portal``)
    and treats any other string as an unknown permission granted to Manager
    alone — so passing the id straight through refuses Anonymous on
    ``zope2.View`` and Site Administrator on ``plone.app.controlpanel.Overview``,
    while looking correct to the one user who tests it.

    Runs inside the worker thread, where Zope is importable.

    :param permission_id: The permission id from the directive.
    :returns: The permission title, or ``None`` when no such id is registered.
    """
    from zope.component import queryUtility
    from zope.security.interfaces import IPermission

    permission = queryUtility(IPermission, name=permission_id)
    return None if permission is None else permission.title


def _permitted(ctx: Any, route: ASGIRoute) -> bool:
    """Check the route's permission against the portal, as the context's user.

    Runs inside the worker thread, with the context established.

    :param ctx: The authenticated context.
    :param route: The registered route.
    :returns: Whether the request may proceed.
    """
    permission = route.permission
    if permission is None:
        return True
    title = _permission_title(permission)
    if title is None:
        # Fail closed. Zope would treat the unknown name as Manager-only,
        # which hides a typo for exactly the user most likely to test it.
        logger.error(
            "route %s declares unknown permission %r; refusing every request",
            route.path,
            permission,
        )
        return False
    return ctx.check_permission(title, ctx.portal)


async def _is_allowed(scope: Any, route: ASGIRoute) -> bool:
    """Check a websocket route's permission before the socket is accepted.

    Its own connection, closed before the handler runs: a websocket session
    lasts as long as the client stays, and must not hold a worker thread or a
    ZODB connection for that long. HTTP routes check inside the handler's own
    call instead; see :func:`_guarded_http`.

    :param scope: The ASGI connection scope.
    :param route: The registered route.
    :returns: Whether the connection may proceed.
    """
    if route.permission is None:
        return True
    return bool(
        await run_authenticated(
            scope, partial(_permitted, route=route), site_id=_site_for(scope, route)
        )
    )


def _status_for(exc: Exception) -> int | None:
    """The HTTP status a Zope exception from a handler stands for.

    Runs inside the worker thread, where Zope is importable; imported only once
    a handler has raised, so a Zope-free caller never reaches it.

    :param exc: What the handler, or the request's form parsing, raised.
    :returns: ``403`` for ``Unauthorized``, ``400`` for ``BadRequest``, or
        ``None`` for anything else, which is left to propagate as a 500.
    """
    from zExceptions import BadRequest
    from zExceptions import Unauthorized

    if isinstance(exc, Unauthorized):
        return 403
    if isinstance(exc, BadRequest):
        return 400
    return None


def _respond(ctx: Any, request: Any, route: ASGIRoute) -> Any:
    """Check the permission, then call the handler, in one context.

    Runs inside the worker thread. The guard and the handler share one ZODB
    connection, one authentication and one snapshot: what was checked is what
    the handler reads.

    :param ctx: The authenticated context.
    :param request: The Starlette request; its body has already been read.
    :param route: The registered route.
    :returns: The handler's response, or the refusal.
    """
    if not _permitted(ctx, route):
        return PlainTextResponse("Forbidden", status_code=403)
    try:
        # After the guard, so a refused client cannot learn anything from how
        # its body parses. Fills ctx.request.form, as the publisher would.
        ctx.request.processInputs()
        return route.handler(ctx, request)
    except NotAuthenticated:
        return PlainTextResponse("Unauthorized", status_code=401)
    except Exception as exc:
        status = _status_for(exc)
        if status is None:
            raise
        return PlainTextResponse(HTTPStatus(status).phrase, status_code=status)


def _max_body_size(scope: Any) -> int | None:
    """The request body limit of the application serving a request.

    :param scope: The ASGI connection scope.
    :returns: ``app.state.max_body_size`` as :func:`ploneasgi.app.create_app`
        publishes it (``None`` for no limit), or the adapter's default when the
        application published none.
    """
    state = getattr(scope.get("app"), "state", None)
    return getattr(state, "max_body_size", MAX_BODY_SIZE)


def _guarded_http(route: ASGIRoute) -> Callable[..., Any]:
    """Wrap an HTTP handler in its permission check.

    One :func:`ploneasgi.context.run_authenticated` call per request:
    authenticate, check the permission, call the sync handler, return its
    ``Response``. A streaming body is then sent on the event loop, after the
    thread and the ZODB connection are released.

    The request body is read first, on the event loop: a handler in a thread
    cannot ``await`` it. It is held to the same limit as Zope's requests, and
    read before the permission check, as the adapter reads it before Zope runs.

    :param route: The registered route.
    :returns: The endpoint Starlette should call.
    """

    async def endpoint(request: Any) -> Any:
        scope = request.scope
        try:
            site_id = _site_for(scope, route)
        except SiteNotFound as exc:
            logger.info("no such site %s for %s", exc, route.path)
            return PlainTextResponse("Not Found", status_code=404)
        try:
            body = await read_body(
                scope, request.receive, max_body_size=_max_body_size(scope)
            )
        except BodyTooLarge:
            # Closing: the rest of the body is still on the socket.
            return PlainTextResponse(
                "Request Entity Too Large",
                status_code=413,
                headers={"Connection": "close"},
            )
        except ClientGone:
            logger.debug("client disconnected before its request body arrived")
            return Response(status_code=400)  # nobody is left to receive it
        try:
            return await run_authenticated(
                scope,
                partial(_respond, request=request, route=route),
                site_id=site_id,
                body=body,
            )
        except SiteNotFound as exc:
            # The site comes from a client-supplied Host header via the
            # rewrite, so an unknown one is a 404, not a traceback.
            logger.info("no such site %s for %s", exc, route.path)
            return PlainTextResponse("Not Found", status_code=404)
        finally:
            body.close()

    endpoint.__name__ = getattr(route.handler, "__name__", "endpoint")
    return endpoint


def _guarded_websocket(route: ASGIRoute) -> Callable[..., Any]:
    """Wrap a websocket endpoint in its permission check.

    By default the connection is closed *without* being accepted when the check
    fails, and the server rejects the handshake with HTTP ``403``. Accepting
    first and closing after would leak the fact that the endpoint exists and
    hand an unauthorized client a live socket, however briefly. A route that
    declares ``refuse="close"`` accepts that trade, so a browser can see the
    refusal; see :data:`REFUSE_CLOSE`.

    :param route: The registered route.
    :returns: The endpoint Starlette should call.
    """

    async def endpoint(websocket: Any) -> Any:
        try:
            allowed = await _is_allowed(websocket.scope, route)
        except SiteNotFound as exc:
            logger.info("no such site %s for %s", exc, route.path)
            allowed = False
        if not allowed:
            if route.refuse == REFUSE_CLOSE:
                # Accepted only to carry the close code. The status of a
                # rejected handshake never reaches a page script; 1008 does.
                await websocket.accept()
            await websocket.close(code=WS_POLICY_VIOLATION)
            return None
        return await route.handler(websocket)

    endpoint.__name__ = getattr(route.handler, "__name__", "endpoint")
    return endpoint


def build_route(route: ASGIRoute, prefix: str = DEFAULT_PREFIX) -> BaseRoute:
    """Turn a registration into a Starlette route.

    Declared paths are relative to the reserved prefix. Mounting every native
    route under one prefix is what lets a deployment keep a single proxy rule:
    :class:`ploneasgi.vhm.VirtualHostMiddleware` recognizes the prefix inside an
    ordinary VirtualHostMonster rewrite, so adding a route needs no proxy change
    at all.

    :param route: The registered route.
    :param prefix: Reserved path prefix.
    :returns: A ``Route`` or ``WebSocketRoute``.
    """
    path = prefix.rstrip("/") + route.path
    name = route.name or route.path
    if route.type == WEBSOCKET:
        return WebSocketRoute(path, _guarded_websocket(route), name=name)
    return Route(path, _guarded_http(route), methods=list(route.methods), name=name)


def routes_from_registry(
    registry: Any = None, prefix: str = DEFAULT_PREFIX
) -> list[BaseRoute]:
    """Collect every ZCML-registered route as a Starlette route.

    Call this *after* Zope has started — ZCML has not executed before that — and
    pass the result to :func:`ploneasgi.app.create_app`::

        wsgi_app = build_wsgi_app(settings)
        app = create_app(settings, routes=routes_from_registry(), wsgi_app=wsgi_app)

    Ordering is by type and path so the route table is deterministic across
    restarts; Starlette matches in list order, and a non-deterministic order
    would make an overlapping pattern win at random.

    :param registry: Component registry to read; defaults to the global one.
    :param prefix: Reserved path prefix to mount the routes under.
    :returns: The routes, ready to pass to ``create_app``.
    """
    from zope.component import getGlobalSiteManager

    site_manager = registry or getGlobalSiteManager()
    registrations = sorted(
        site_manager.getUtilitiesFor(IASGIRouteRegistration), key=lambda pair: pair[0]
    )
    routes = [build_route(route, prefix) for _, route in registrations]
    logger.info("registered %d ASGI route(s) from ZCML under %s", len(routes), prefix)
    return routes


class IASGIRouteDirective(Interface):
    """Schema for the ``<ploneasgi:route />`` directive."""

    path = TextLine(
        title="Path",
        description=(
            "Starlette path pattern, relative to the reserved prefix — declare "
            "/notify and it is served at /++asgi++/notify. Which Plone site it "
            "enters comes from the proxy's VirtualHostMonster rewrite, not from "
            "this path."
        ),
        required=True,
    )

    handler = GlobalObject(
        title="Handler",
        description=(
            "The endpoint. For http routes, a sync function called in a worker "
            "thread with a PloneContext and the Starlette Request, returning a "
            "Response. For websocket routes, an async function called with the "
            "WebSocket. Dotted name, relative names like .endpoints.notify "
            "included — zope.configuration resolves it."
        ),
        required=True,
    )

    type = TextLine(
        title="Type",
        description="Either 'http' or 'websocket'.",
        required=False,
        default=HTTP,
    )

    methods = TextLine(
        title="Methods",
        description="Space-separated HTTP methods. Ignored for websocket routes.",
        required=False,
        default="GET",
    )

    permission = TextLine(
        title="Permission",
        description=(
            "Id of the permission required on the portal (zope2.View, "
            "cmf.ManagePortal), checked before the handler runs. An id that is "
            "not registered refuses every request. Omitting it means the "
            "endpoint is responsible for its own authorization, which is rarely "
            "what you want."
        ),
        required=False,
    )

    site = TextLine(
        title="Site",
        description=(
            "Fallback Plone site id, used only when a request arrives without "
            "a VirtualHostMonster rewrite — direct access in development. Behind "
            "a proxy the rewrite is authoritative and this is ignored."
        ),
        required=False,
    )

    name = TextLine(
        title="Name",
        description="Route name; defaults to the path.",
        required=False,
        default="",
    )

    unguarded = Bool(
        title="Unguarded",
        description=(
            "Acknowledge that a route with no permission is intentional. "
            "Required when permission is omitted, so that unauthenticated "
            "endpoints are always a deliberate choice rather than a typo."
        ),
        required=False,
        default=False,
    )

    refuse = TextLine(
        title="Refuse",
        description=(
            "Websocket routes only: how a client that fails the permission "
            "check is refused. 'reject' (the default) rejects the handshake "
            "with HTTP 403, revealing nothing, but a browser reports it as "
            "close code 1006, like a network failure. 'close' accepts and "
            "closes with 1008, which a browser can see, and so confirms that "
            "the endpoint exists."
        ),
        required=False,
    )


def routeDirective(
    _context: Any,
    path: str,
    handler: Callable[..., Any],
    type: str = HTTP,  # noqa: A002 - the ZCML attribute is named `type`
    methods: str = "GET",
    permission: str | None = None,
    site: str | None = None,
    name: str = "",
    unguarded: bool = False,
    refuse: str | None = None,
) -> None:
    """Register one ASGI route from ZCML.

    :param _context: The ZCML configuration context.
    :param path: Starlette path pattern.
    :param handler: The endpoint callable, already resolved by ``GlobalObject``.
    :param type: ``http`` or ``websocket``.
    :param methods: Space-separated HTTP methods.
    :param permission: Permission required on the portal.
    :param site: Fallback site id for requests with no VHM rewrite.
    :param name: Route name.
    :param unguarded: Required when ``permission`` is omitted.
    :param refuse: How a refused websocket is turned away: ``reject`` or
        ``close``. Websocket routes only.
    :raises ValueError: On an unknown type, a missing site, an unacknowledged
        missing permission, or a ``refuse`` that is unknown or on an http route.
    """
    from zope.component.zcml import handler as registry_handler

    if type not in (HTTP, WEBSOCKET):
        raise ValueError(f"type must be '{HTTP}' or '{WEBSOCKET}', not {type!r}")

    if refuse is not None and type != WEBSOCKET:
        # An http refusal is always a 403 response; accepting the attribute
        # there would suggest it changes something.
        raise ValueError(f"route {path!r}: refuse applies to websocket routes only")

    if refuse not in (None, REFUSE_REJECT, REFUSE_CLOSE):
        raise ValueError(
            f"route {path!r}: refuse must be '{REFUSE_REJECT}' or "
            f"'{REFUSE_CLOSE}', not {refuse!r}"
        )

    if permission is None and not unguarded:
        # A missing permission is indistinguishable from a forgotten one, and the
        # consequence is an endpoint anyone can reach. Make it say so out loud.
        raise ValueError(
            f"route {path!r} declares no permission. Add one, or set "
            'unguarded="true" to state that it is deliberately open.'
        )

    if not path.startswith("/"):
        raise ValueError(
            f"route path {path!r} must start with '/'. Paths are relative to the "
            "reserved prefix: declare '/notify', not '++asgi++/notify'."
        )

    route = ASGIRoute(
        path=path,
        handler=handler,
        type=type,
        methods=tuple(methods.split()),
        permission=permission,
        site=site,
        name=name,
        refuse=refuse or REFUSE_REJECT,
    )

    # Two add-ons claiming the same path is a genuine conflict, and ZCML's
    # discriminator machinery reports it with both file locations — much better
    # than last-one-wins at request time. The utility name must be exactly as
    # unique as the discriminator: keyed on the path alone, an http and a
    # websocket route on one path passed the conflict check and then the second
    # silently replaced the first in the registry.
    _context.action(
        discriminator=("ploneasgi:route", type, path),
        callable=registry_handler,
        args=(
            "registerUtility",
            route,
            IASGIRouteRegistration,
            f"{type}:{path}",
        ),
    )
    if name:
        # An explicit name is what url_for resolves, so two routes sharing one
        # is a conflict too — not a reason to drop either.
        _context.action(discriminator=("ploneasgi:route-name", name))
