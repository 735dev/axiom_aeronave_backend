"""Every mounted route must be guarded. Verified over HTTP through the OpenAPI document."""

import re

import pytest

from tests.e2e.conftest import API

PUBLIC = {
    ("get", "/health"),
    ("get", "/health/ready"),
    ("post", f"{API}/auth/login/"),
    ("post", f"{API}/auth/refresh/"),
}
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}
ZERO = "00000000-0000-0000-0000-000000000000"


async def _routes(anon):
    r = await anon.get("/openapi.json")
    assert r.status_code == 200
    out = []
    for path, item in r.json()["paths"].items():
        for method in item:
            if method in HTTP_METHODS:
                out.append((method, path))
    return out


def _fill(path: str) -> str:
    return re.sub(r"\{[^}]+\}", ZERO, path)


class TestRouteRegistry:
    async def test_openapi_lists_the_expected_surface(self, anon):
        routes = await _routes(anon)
        assert len(routes) >= 30

    async def test_every_non_public_route_answers_401_without_token(self, anon):
        failures = []
        for method, path in await _routes(anon):
            if (method, path) in PUBLIC:
                continue
            r = await anon.request(method.upper(), _fill(path), json={})
            if r.status_code != 401:
                failures.append((method, path, r.status_code))
        assert not failures, failures

    async def test_public_routes_do_not_demand_a_token(self, anon):
        assert (await anon.get("/health")).status_code == 200
        assert (await anon.get("/health/ready")).status_code == 200
        assert (
            await anon.post(f"{API}/auth/login/", json={"email": "a", "password": "b"})
        ).status_code == 401

    async def test_unknown_route_does_not_leak_existence_to_anonymous(self, anon):
        r = await anon.get(f"{API}/this-route-does-not-exist/")
        assert r.status_code in (401, 404)

    async def test_every_route_rejects_garbage_token(self, make_api, anon):
        bad = make_api("garbage")
        for method, path in await _routes(anon):
            if (method, path) in PUBLIC:
                continue
            r = await bad.request(method.upper(), _fill(path), json={})
            assert r.status_code == 401, (method, path, r.status_code)

    async def test_no_permission_route_is_open_to_a_role_without_permissions(
        self, new_account, anon
    ):
        """An authenticated account without permissions can only access self-service routes."""
        account, _, _ = await new_account([])
        allowed_for_authenticated = {
            ("get", f"{API}/auth/me/"),
            ("patch", f"{API}/auth/me/"),
            ("post", f"{API}/auth/logout/"),
            ("post", f"{API}/auth/password/"),
            ("get", f"{API}/auth/me/signature/"),
            ("patch", f"{API}/auth/me/signature/"),
            ("get", f"{API}/modules/"),
            ("get", f"{API}/user-options/"),
            ("get", f"{API}/exchange-rate/"),
            ("get", f"{API}/catalog-items/"),
            ("get", f"{API}/catalog-items/{{id}}/"),
        }
        for method, path in await _routes(anon):
            if (method, path) in PUBLIC or (method, path) in allowed_for_authenticated:
                continue
            r = await account.request(method.upper(), _fill(path), json={})
            assert r.status_code == 403, (method, path, r.status_code)
