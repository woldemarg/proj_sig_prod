"""The edge of the Compose project (11 §6, PL-36; plan WP4.8), checked on the host through the running proxy:

    docker compose -f deploy/compose/compose.yaml up --wait --build
    uv run --no-project --with httpx --with pyyaml python tools/compose/edge.py

- Every `/v1/` operation of the four committed OpenAPI files reaches its own service, the custom verbs and navigation's
  later sub-resources among them: the proxy names the service that answered in `X-Upstream`.
- A request without a role token, or with a service's gateway token, is refused in the error body of 10 §7 with its
  correlation id, as a path without a route is.
- The identity a request carries is replaced by its token's: a reader that claims `admin` stays a reader.
- The `reader` token lists the corpora and reads a corpus's record (PL-98), and cannot register a document; the
  `curator` token cannot seal.
- Each process's diagnostics answer an operator, with no credential in them, and refuse a reader and a request
  without a token.
- The root and every file of `web/`, the font files among them, answer a GET without a token, and the root a HEAD,
  from the proxy itself, with the headers of PL-82 and PL-101; a missing file, a path out of the folder and another
  method are refused as any other path is.

It changes nothing: every request names a new corpus that does not exist, or is refused, and the one write that a
broken identity could let through carries a body no corpus accepts. A failed check exits non-zero.
"""

import os
import re
import sys
import uuid
from pathlib import Path

import httpx
import yaml

CONTRACTS = Path(__file__).resolve().parents[2] / "docs" / "ssd" / "contracts"
WEB = Path(__file__).resolve().parents[2] / "web"
WEB_HEADERS = {  # PL-82; fonts from the page's own files (PL-101)
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self';"
    " font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-cache",
}
API = os.environ.get("IG_API_URL", "http://127.0.0.1:8080")
ROLES = ("admin", "operator", "curator", "reader")
TOKENS = {role: os.environ.get(f"IG_PROXY_TOKEN_{role.upper()}", f"dev-{role}") for role in ROLES}
GATEWAY = [os.environ.get(f"IG_GATEWAY_TOKEN_{s.upper()}", s) for s in ("ingestion", "navigation")]  # as Compose
UPSTREAMS = {
    "coordinator": "coordinator:8080",
    "ingestion": "ingestion:8081",
    "navigation": "navigation:8084",
    "agent": "agent:8087",
}
PROCESSES = (
    "coordinator",
    "ingestion",
    "graph",
    "entity",
    "analytics",
    "description",
    "navigation",
    "agent",
    "llm-gateway",
)
CORPUS = f"/v1/corpora/edge-{uuid.uuid4().hex[:8]}"  # a corpus no run has made, even one that failed
METHODS = {"get", "put", "post", "patch", "delete"}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def refused(answer: httpx.Response, status: int, code: str, by_proxy: bool = False) -> None:
    """Refused with `code`, by the proxy itself or by the service it reached."""
    error = answer.json()["error"]
    assert (answer.status_code, error["code"]) == (status, code), (answer.request.url, answer.status_code, answer.text)
    assert ("X-Upstream" not in answer.headers) == by_proxy, (answer.request.url, answer.headers.get("X-Upstream"))
    assert error["correlation_id"] == answer.headers["X-Correlation-Id"] == str(uuid.UUID(error["correlation_id"]))


def main() -> int:
    with httpx.Client(base_url=API, timeout=30) as api:
        routed = 0
        for service, upstream in UPSTREAMS.items():
            paths = yaml.safe_load((CONTRACTS / f"{service}.openapi.yaml").read_text(encoding="utf-8"))["paths"]
            for path, item in paths.items():
                url = re.sub(r"\{[^}]+\}", "x", path).replace("/v1/corpora/x", CORPUS)
                for method in sorted(item.keys() & METHODS) if path.startswith("/v1/") else ():
                    served = api.request(method, url, headers=bearer(TOKENS["reader"])).headers.get("X-Upstream")
                    assert served == upstream, (method, path, served)
                    routed += 1
        given = str(uuid.uuid4())
        anonymous = api.get("/v1/corpora", headers={"X-Correlation-Id": given})
        refused(anonymous, 401, "unauthenticated", by_proxy=True)
        assert anonymous.headers["X-Correlation-Id"] == given
        twice = [("X-Correlation-Id", given), ("X-Correlation-Id", "x")]  # two ids are none: a new one, not both
        refused(api.get("/v1/corpora", headers=twice), 401, "unauthenticated", by_proxy=True)
        forged = {"X-User-Id": "someone", "X-User-Roles": "admin"}
        refused(api.get("/v1/corpora", headers=forged), 401, "unauthenticated", by_proxy=True)
        for token in GATEWAY:
            for path in ("/v1/corpora", f"{CORPUS}/documents", f"{CORPUS}/status"):
                refused(api.get(path, headers=bearer(token)), 401, "unauthenticated", by_proxy=True)
        claimed = bearer(TOKENS["reader"]) | forged
        refused(api.put(CORPUS, json={}, headers=claimed), 403, "forbidden")  # the role is checked before the body
        refused(api.get("/elsewhere", headers=bearer(TOKENS["reader"])), 404, "not_found", by_proxy=True)
        listed = api.get("/v1/corpora", headers=bearer(TOKENS["reader"]))
        assert (listed.status_code, listed.headers.get("X-Upstream")) == (200, UPSTREAMS["coordinator"]), listed.text
        refused(api.get(CORPUS, headers=bearer(TOKENS["reader"])), 404, "not_found")  # past the role, to the corpus
        files = [f"/{path.relative_to(WEB).as_posix()}" for path in sorted(WEB.rglob("*")) if path.is_file()]
        for page in ("/", *files):
            answer = api.get(page)
            assert answer.status_code == 200 and "X-Upstream" not in answer.headers, (page, answer.status_code)
            assert {name: answer.headers.get(name) for name in WEB_HEADERS} == WEB_HEADERS, (page, answer.headers)
        assert api.get("/").content == (WEB / "index.html").read_bytes()
        assert api.head("/").status_code == 200
        # up out of the folder to a file the proxy holds; encoded, since a client drops a plain `..`
        for path in ("/missing.js", "/%2e%2e/%2e%2e/etc/caddy/Caddyfile", "/..%2f..%2fetc/caddy/Caddyfile"):
            refused(api.get(path), 401, "unauthenticated", by_proxy=True)
        refused(api.post("/"), 401, "unauthenticated", by_proxy=True)
        upload, fields = {"file": ("a.txt", b"text", "text/plain")}, {"external_id": "a", "title": "a"}
        for role, status, code in (("reader", 403, "forbidden"), ("curator", 404, "not_found")):
            register = api.post(f"{CORPUS}/documents", headers=bearer(TOKENS[role]), files=upload, data=fields)
            refused(register, status, code)
        refused(api.post(f"{CORPUS}/batches:seal", headers=bearer(TOKENS["curator"])), 403, "forbidden")
        refused(api.post(f"{CORPUS}/batches:seal", headers=bearer(TOKENS["operator"])), 404, "not_found")
        for process in PROCESSES:
            refused(api.get(f"/diagnostics/{process}"), 401, "unauthenticated", by_proxy=True)
            refused(api.get(f"/diagnostics/{process}", headers=bearer(TOKENS["reader"])), 403, "forbidden")
            answer = api.get(f"/diagnostics/{process}", headers=bearer(TOKENS["operator"]))
            assert answer.status_code == 200 and f"ig-{process}" in answer.json()["build"], (process, answer.text)
            values = [str(value) for value in answer.json()["settings"].values()]
            leaked = [v for v in values if re.search(r"://[^/]*@", v) or v in (*TOKENS.values(), *GATEWAY)]
            assert not leaked, (process, leaked)
    print(f"edge: {routed} operations reached their services; files, refusals, identities and diagnostics as specified")
    return 0


if __name__ == "__main__":
    sys.exit(main())
