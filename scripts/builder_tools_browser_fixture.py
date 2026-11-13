"""Opt-in disposable Gateway search using real signed identities and synthetic policy.

Gateway search/filtering/authentication are the application implementations. The
existing in-memory development catalog and local baseline Policy service are fixture
sources; actual tool execution remains the existing no-external-effect fixture.
"""
import time

import httpx


def install(provider, token_ttl_seconds):
    from capability_gateway import auth, config, main, state
    from capability_gateway.catalog import MemoryCatalog
    from capability_gateway.registry import SEED, SEED_BINDINGS
    from console_api import gateway_client
    from runtime.config import settings
    from policy_service import main as policy

    config.KEYCLOAK_TOKEN_URL = settings.jwt_issuer + "/protocol/openid-connect/token"
    config.JWT_ISSUER = settings.jwt_issuer
    config.JWKS_URL = settings.jwks_url
    config.SERVICE_AUDIENCE = "capability-gateway"
    config.USER_AUDIENCE = frozenset({"ai-runtime"})
    config.TRUSTED_CALLERS = frozenset({"console-api"})
    identity_transport = provider.transport()
    policy.settings = policy.Settings("baseline", "http://unused", 1.0, "dev")
    policy_transport = httpx.ASGITransport(app=policy.app)
    config.POLICY_URL = "http://builder-tools-policy"
    # Loopback egress pass-through: gateway outbound requests to real local
    # loopback servers (127.0.0.1/localhost/::1, any port) are delegated to the
    # real httpx transport so connector probe/invoke can reach them; every other
    # host keeps the synthetic Mock responses. The synthetic sources above
    # (idp.test identity/JWKS, builder-tools-policy) are non-loopback hosts, so
    # ticket.* catalog, JWKS and policy fixture semantics are unchanged.
    loopback_transport = httpx.AsyncHTTPTransport()
    loopback_hosts = frozenset({"127.0.0.1", "localhost", "::1"})

    async def fixture_sources(request):
        if request.url.path == "/authz/check-batch":
            return await policy_transport.handle_async_request(request)
        if str(request.url) == settings.jwks_url:
            return await identity_transport.handle_async_request(request)
        if request.url.host in loopback_hosts:
            return await loopback_transport.handle_async_request(request)
        return httpx.Response(404, json={"detail": "fixture source unavailable"})

    config.transport = httpx.MockTransport(fixture_sources)
    auth.reset_for_tests()
    # Match the existing opt-in r2-isolated-quality Runtime profile exactly.
    # Only synthetic metadata labels change; binding and policy rules are reused.
    local_public = {"ticket.search", "ticket.get", "ticket.close_batch"}
    state.catalog = MemoryCatalog(
        [cap.model_copy(update={"data_class": "public"}) if cap.name in local_public else cap for cap in SEED],
        SEED_BINDINGS,
    )
    state.es = None
    gateway_client.set_transport_for_tests(httpx.ASGITransport(app=main.app))
    gateway_client._token = (
        provider.token({"sub": "sa-console", "azp": "console-api", "client_id": "console-api",
                        "aud": "capability-gateway", "preferred_username": "service-account-console-api",
                        "exp": int(time.time()) + token_ttl_seconds}),
        time.monotonic() + token_ttl_seconds - 30,
    )
