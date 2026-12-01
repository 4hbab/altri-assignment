"""API-25: the OpenAPI document is served and lists every endpoint the frontend uses (PLAT-5)."""

from __future__ import annotations

import base64
import hashlib
import re

import httpx
import pytest

pytestmark = pytest.mark.api

# contracts.md section 4, REST routes (the WebSocket is not an OpenAPI operation). "{}" = any path parameter.
REQUIRED_OPERATIONS = [
    ("GET", "/api/health"),
    ("GET", "/api/clock"),
    ("GET", "/api/users"),
    ("POST", "/api/session"),
    ("DELETE", "/api/session"),
    ("GET", "/api/me"),
    ("GET", "/api/agenda"),
    ("GET", "/api/teams"),
    ("GET", "/api/teams/{}"),
    ("GET", "/api/teams/{}/scorecard"),
    ("PUT", "/api/teams/{}/measurables/{}/scores/{}"),
    ("POST", "/api/teams/{}/measurables/{}/scores/{}/issue"),
    ("GET", "/api/teams/{}/issues"),
    ("POST", "/api/teams/{}/issues"),
    ("PATCH", "/api/teams/{}/issues/{}"),
    ("POST", "/api/teams/{}/issues/{}/solve"),
    ("POST", "/api/teams/{}/issues/{}/todos"),
    ("GET", "/api/teams/{}/todos"),
    ("PATCH", "/api/teams/{}/todos/{}"),
    ("GET", "/api/teams/{}/rocks"),
    ("GET", "/api/teams/{}/meetings/active"),
    ("GET", "/api/teams/{}/meetings/last-summary"),
    ("POST", "/api/teams/{}/meetings"),
    ("POST", "/api/teams/{}/meetings/{}/join"),
    ("POST", "/api/teams/{}/meetings/{}/advance"),
    ("PUT", "/api/teams/{}/meetings/{}/rating"),
    ("POST", "/api/teams/{}/meetings/{}/end"),
    ("GET", "/api/teams/{}/meetings/{}"),
    ("GET", "/api/teams/{}/meetings/{}/summary"),
]


def _operations(doc: dict) -> set[tuple[str, str]]:
    ops = set()
    for path, item in doc["paths"].items():
        norm = re.sub(r"\{[^}]+\}", "{}", path)
        for method in item:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                ops.add((method.upper(), norm))
    return ops


def test_API_25_openapi_lists_every_frontend_endpoint(anon: httpx.Client) -> None:
    r = anon.get("/openapi.json")
    assert r.status_code == 200, r.text
    doc = r.json()
    assert str(doc.get("openapi", "")).startswith("3."), doc.get("openapi")
    ops = _operations(doc)
    missing = [op for op in REQUIRED_OPERATIONS if op not in ops]
    assert not missing, f"undocumented operations: {missing}"


def test_API_25_write_operations_document_their_request_bodies(anon: httpx.Client) -> None:
    doc = anon.get("/openapi.json").json()
    with_body = {
        ("PUT", "/api/teams/{}/measurables/{}/scores/{}"),
        ("POST", "/api/teams/{}/issues"),
        ("PATCH", "/api/teams/{}/issues/{}"),
        ("POST", "/api/teams/{}/issues/{}/solve"),
        ("POST", "/api/teams/{}/issues/{}/todos"),
        ("PATCH", "/api/teams/{}/todos/{}"),
        ("POST", "/api/teams/{}/meetings/{}/advance"),
        ("PUT", "/api/teams/{}/meetings/{}/rating"),
        ("POST", "/api/session"),
    }
    found = set()
    for path, item in doc["paths"].items():
        norm = re.sub(r"\{[^}]+\}", "{}", path)
        for method, op in item.items():
            if (method.upper(), norm) in with_body and "requestBody" in op:
                found.add((method.upper(), norm))
    assert found == with_body, f"missing request body schemas: {sorted(with_body - found)}"


def test_API_25_make_issue_documents_its_409(anon: httpx.Client) -> None:
    doc = anon.get("/openapi.json").json()
    op = doc["paths"]["/api/teams/{team_id}/measurables/{measurable_id}/scores/{week}/issue"]["post"]
    assert "409" in op["responses"], sorted(op["responses"])


@pytest.mark.parametrize(("schema", "field"), [("ScoreIn", "expected"), ("PriorityIn", "expected_priority")])
def test_API_25_expected_fields_document_absent_not_null(anon: httpx.Client, schema: str, field: str) -> None:
    """INT-21: an absent `expected` / `expected_priority` (last write wins) differs from an explicit `null`
    ("I saw an empty cell / no priority"), so the schema must not claim a `null` default."""
    doc = anon.get("/openapi.json").json()
    body = doc["components"]["schemas"][schema]
    prop = body["properties"][field]
    assert "default" not in prop, prop
    assert field not in body.get("required", []), body.get("required")
    assert "INT-21" in prop.get("description", ""), prop
    assert {"type": "null"} in prop["anyOf"], prop


def test_API_25_score_and_priority_writes_document_their_409(anon: httpx.Client) -> None:
    doc = anon.get("/openapi.json").json()
    put = doc["paths"]["/api/teams/{team_id}/measurables/{measurable_id}/scores/{week}"]["put"]
    patch = doc["paths"]["/api/teams/{team_id}/issues/{issue_id}"]["patch"]
    assert "409" in put["responses"] and "409" in patch["responses"]


def test_API_25_interactive_docs_are_served(anon: httpx.Client) -> None:
    r = anon.get("/docs")
    assert r.status_code == 200
    assert "text/html" in r.headers.get("content-type", "")


def test_API_25b_docs_assets_are_pinned_and_integrity_checked(anon: httpx.Client) -> None:
    """The Swagger UI page loads one exact release with SRI hashes, under a CSP that allows only them."""
    r = anon.get("/docs")
    html, csp = r.text, r.headers.get("content-security-policy", "")
    pinned = r'(?:src|href)="(https://[^"]+)" integrity="(sha384-[A-Za-z0-9+/=]+)" crossorigin'
    assets = re.findall(pinned, html)
    assert {url.rsplit("/", 1)[1] for url, _ in assets} == {"swagger-ui-bundle.js", "swagger-ui.css"}, html
    for url, _ in assets:
        assert re.search(r"swagger-ui-dist@\d+\.\d+\.\d+/", url), f"not an exact version: {url}"
        assert url in csp
    assert "default-src 'none'" in csp and "'unsafe-eval'" not in csp
    inline = re.findall(r"<script>(.*?)</script>", html, re.S)
    assert len(inline) == 1
    digest = base64.b64encode(hashlib.sha256(inline[0].encode()).digest()).decode()
    assert f"'sha256-{digest}'" in csp, "the inline init script is allowed by its hash, not unsafe-inline"
