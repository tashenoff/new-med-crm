"""Build bound routers from reviewed module descriptors, not client input."""
from .access import authorize
from .access_api import create_access_router
from .live_access import LiveResolver
from .grok_oauth import CLIENT_ID, GrokResolver, PrincipalResolver
from .live_source import LiveReadAdapter
from .registry import REGISTRY


def build_bound_routers(db, binding, grant_store, *, oauth_store=None):
    binding.verify(db)
    source = LiveReadAdapter(db, binding)
    grok_source = LiveReadAdapter(db, binding, principal_id=CLIENT_ID) if oauth_store is not None else None
    routers, resolvers = [], {}

    def build_resolver(spec, module):
        resolver = LiveResolver(db, binding, grant_store, spec.path)
        if oauth_store is not None:
            resolver = PrincipalResolver(resolver, GrokResolver(db, binding, oauth_store, spec.path))
        if not spec.gate:
            return resolver

        async def guarded(request):
            context = await resolver(request)
            scope = authorize(context, required_scope=spec.scope, required_permission=spec.permission)
            await getattr(module, spec.gate)(db, scope)
            return context

        return guarded

    def build_source(spec, module):
        if spec.reader_factory:
            return getattr(module, spec.reader_factory)(db, binding)

        async def read(scope, arguments):
            adapter = grok_source if scope.agent_id == CLIENT_ID and grok_source is not None else source
            return await getattr(adapter, spec.source_method)(scope, arguments)

        return read

    for name, spec in REGISTRY.items():
        module = spec.backend()
        resolver = build_resolver(spec, module)
        resolvers[name] = resolver
        routers.append(getattr(module, spec.router_factory)(resolver, build_source(spec, module)))
    routers.append(create_access_router(resolvers))
    if oauth_store is not None:
        from .oauth_server import create_oauth_router
        routers.append(create_oauth_router(db, binding, oauth_store))
    return tuple(routers)
