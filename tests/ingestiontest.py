"""Ingestion on a seeded database (the `url` fixture): its rows as `ingestion` writes them, requests to its API, and
its worker against a fake gateway."""

import hashlib
import json
import math
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import psycopg
import yaml
from contracts import validate
from fastapi.testclient import TestClient
from ig_common import gateway
from ig_common.worker import Worker
from ig_ingestion import journal, sealing, worker
from jsonschema import Draft202012Validator
from pgtest import connect, role_url
from pipelinetest import bind

# Rows: each chunk gets a unit vector on one axis under the profile `EMBEDDING`.
CHUNKING = "chunking:p@" + hashlib.sha256(b"{}").hexdigest()[:12]
EMBEDDING = "embedding:p@" + hashlib.sha256(b"{}").hexdigest()[:12]
OTHER = "embedding:q@000000000000"
VECTOR = "INSERT INTO ingestion.chunk_vectors (corpus_id, chunk_id, embedding_profile, vector) VALUES (%s, %s, %s, %s)"


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "reference"
JOURNAL = os.environ.get("IG_REFERENCE_JOURNAL", "")
STAND_IN = "http://source.test/w/api.php"  # the source's address as a deployment names it


def page(title: str, **fields: Any) -> httpx.Response:
    """The source's answer for one title, in its API's shape."""
    return httpx.Response(200, json={"batchcomplete": True, "query": {"pages": [{"ns": 0, "title": title} | fields]}})


def unit(axis: int, scale: float = 1.0) -> str:
    return str([scale if i == axis else 0.0 for i in range(4)])


def add(
    conn: psycopg.Connection,
    external_id: str,
    axes: Sequence[int],
    version: int = 1,
    state: str = "ready",
    corpus: str = "c",
    texts: Sequence[str] | None = None,
    metadata: dict[str, Any] | None = None,
) -> list[int]:
    """Version `version` of document `external_id`, its current one, in `state`, with a chunk per axis, of `texts` if
    given, and the document's `metadata`; their ids by ordinal. The ids descend with the ordinal, so an order by id is
    not the order of `position`."""
    [(document,)] = conn.execute(
        "INSERT INTO ingestion.documents (corpus_id, external_id, title, current_version, metadata)"
        " VALUES (%s, %s, 't', %s, %s) ON CONFLICT (corpus_id, external_id)"
        " DO UPDATE SET current_version = excluded.current_version RETURNING document_id",
        (corpus, external_id, version, json.dumps(metadata or {})),
    ).fetchall()
    digest = hashlib.sha256(f"{external_id}/{version}".encode()).hexdigest()
    conn.execute(
        "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state, chunking_profile,"
        " embedding_profile) VALUES (%s, %s, %s, %s, %s, %s)",
        (document, version, digest, state, CHUNKING, EMBEDDING),
    )
    [(section,)] = conn.execute(
        "INSERT INTO ingestion.sections (document_id, document_version, chunking_profile, section_ordinal, text,"
        " token_count, char_start, char_end) VALUES (%s, %s, %s, 0, 'section', 1, 0, 7) RETURNING section_id",
        (document, version, CHUNKING),
    ).fetchall()
    chunks = []
    for ordinal, axis in reversed(list(enumerate(axes))):
        [(chunk,)] = conn.execute(
            "INSERT INTO ingestion.chunks (corpus_id, document_id, document_version, chunking_profile, ordinal,"
            " section_id, text, token_count, char_start, char_end) VALUES (%s, %s, %s, %s, %s, %s, %s, 1, 0, 1)"
            " RETURNING chunk_id",
            (
                corpus,
                document,
                version,
                CHUNKING,
                ordinal,
                section,
                texts[ordinal] if texts else f"{external_id}/{version}/{ordinal}/é",
            ),
        ).fetchall()
        conn.execute(VECTOR, (corpus, chunk, EMBEDDING, unit(axis)))
        chunks.append(chunk)
    return chunks[::-1]


def supersede(
    conn: psycopg.Connection,
    external_id: str,
    axes: Sequence[int],
    version: int,
    corpus: str = "c",
    texts: Sequence[str] | None = None,
) -> list[int]:
    """The version before `version` superseded, then `version` ready, as the worker does it (02 §7.2)."""
    conn.execute(
        "UPDATE ingestion.document_versions SET state = 'superseded' WHERE document_version = %s AND document_id ="
        " (SELECT document_id FROM ingestion.documents WHERE corpus_id = %s AND external_id = %s)",
        (version - 1, corpus, external_id),
    )
    return add(conn, external_id, axes, version, corpus=corpus, texts=texts)


def seal(conn: psycopg.Connection, corpus: str, max_chunks: int | None = None) -> tuple[str, int] | None:
    """A seal in a transaction of its own, as a request to seal makes one."""
    with conn.transaction():
        return sealing.seal(conn, corpus, max_chunks)


# The API.
CURATOR = {"X-User-Id": "curator-1", "X-User-Roles": "curator"}
READER = {"X-User-Id": "reader-1", "X-User-Roles": "reader"}
OPERATOR = {"X-User-Id": "operator-1", "X-User-Roles": "operator"}
DOCUMENTS = "/v1/corpora/c/documents"
TRACEPARENT = "00-" + "a" * 32 + "-" + "b" * 16 + "-01"
NEW_VERSION = [  # what registering a second version of the one document writes
    "INSERT INTO ingestion.document_versions (document_id, document_version, content_hash, state, chunking_profile,"
    " embedding_profile) SELECT document_id, 2, repeat('0', 64), 'registered', chunking_profile, embedding_profile"
    " FROM ingestion.document_versions",
    "UPDATE ingestion.documents SET current_version = 2",
]


def register(
    client: TestClient,
    external_id: str,
    content: bytes,
    headers: dict[str, str] = CURATOR,
    media: str = "text/plain",
    corpus: str = "c",
    **fields: str,
) -> Any:
    data = {"external_id": external_id, "title": f"title {external_id}"} | fields
    files = {"file": ("upload.bin", content, media)}
    return client.post(f"/v1/corpora/{corpus}/documents", data=data, files=files, headers=headers)


# The worker, against a fake gateway that checks its caller, validates every embeddings request against the gateway's
# contract and answers a unit vector a text.
ROUTE, MODEL, DIMENSIONS = "embedding_test", "provider/model-a", 4
# separators other than the splitter's usual ones: the worker applies the profile's
SPLITTING = {"type": "recursive_char", "chunk_size": 40, "chunk_overlap": 8, "separators": ["\n\n", " ", ""]}
ROUTED = {
    "route": ROUTE,
    "expected_model": MODEL,
    "dimensions": DIMENSIONS,
    "normalise": True,
    "query_prefix": "",
    "passage_prefix": "",
    "centring": "none",
    "storage": "full",
}
TEXT = "﻿First paragraph of the synthetic document, with words.\r\n\r\nSecond paragraph, ü and ж,\r\nlonger" + (
    " word" * 20
)
PER_REQUEST = 2
_contract = yaml.safe_load((Path(__file__).parents[1] / "docs/ssd/contracts/llm-gateway.openapi.yaml").read_text())
EMBEDDINGS_REQUEST = Draft202012Validator(
    {"$ref": "#/components/schemas/EmbeddingsRequest", "components": _contract["components"]}
)


def embedded(text: str) -> list[float]:
    """The fake gateway's vector of a text."""
    values = [b - 127.5 for b in hashlib.sha256(text.encode()).digest()[:DIMENSIONS]]
    norm = math.sqrt(sum(v * v for v in values))
    return [v / norm for v in values]


class Gateway:
    """The gateway's routes and embeddings, `vector` a text's vector. `failures` are answered first, one an
    embeddings request: a response, or an exception raised as the transport's. A request whose texts it `refuses`, as a
    filter before the model server does by what it reads in them, is answered as the provider's refusal, and kept."""

    def __init__(self) -> None:
        self.route = {"route": ROUTE, "capability": "embeddings", "provider": "stub", "model": MODEL}
        self.route |= {"dimensions": DIMENSIONS, "normalize": True, "query_prefix": "", "passage_prefix": ""}
        self.vector = embedded
        self.failures: list[httpx.Response | Exception] = []
        self.refuses: Callable[[list[str]], bool] = lambda texts: False
        self.refused: list[list[str]] = []
        self.requests: list[list[str]] = []
        self.during: Callable[[], None] | None = None  # called once, inside the first embeddings request
        self.down = 0  # requests of any kind refused first, as by a gateway that is not up
        self.ready = True  # the gateway's own `/ready`: every route it probes has passed (08 §7, rule 1)
        self.heard: list[tuple[str | None, str | None]] = []  # each request's correlation id and traceparent
        self.caller, self.input_type = "ingestion", "passage"  # whose requests, and for what

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert (request.headers["Authorization"], request.headers["X-Caller"]) == ("Bearer token", self.caller)
        self.heard.append((request.headers.get("X-Correlation-Id"), request.headers.get("traceparent")))
        if self.down:
            self.down -= 1
            raise httpx.ConnectError("refused")
        if request.url.path == "/ready":
            if self.ready:
                return httpx.Response(200, json={"status": "ready"})
            refusal = {"code": "dependency_unavailable", "message": "not ready", "retryable": True}
            return httpx.Response(503, json={"error": refusal})
        if request.url.path == "/v1/routes":
            return httpx.Response(200, json={"routes": [self.route]})
        assert request.url.path == "/v1/embeddings"
        body = json.loads(request.content)
        EMBEDDINGS_REQUEST.validate(body)
        assert (body["model"], body["input_type"]) == (ROUTE, self.input_type)
        if self.during:
            self.during, during = None, self.during
            during()
        if self.refuses(body["input"]):
            self.refused.append(body["input"])
            refusal = {"code": "upstream_error", "message": "the backend refused", "retryable": False}
            return httpx.Response(502, json={"error": refusal})
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return failure
        self.requests.append(body["input"])
        # in reverse order: a vector's index places it
        data = [{"index": i, "embedding": self.vector(text)} for i, text in enumerate(body["input"])][::-1]
        usage = {"prompt_tokens": 0, "total_tokens": 0}
        answer = {"object": "list", "data": data, "model": MODEL, "route": ROUTE, "provider": "stub"}
        return httpx.Response(200, json=answer | {"dimensions": DIMENSIONS, "usage": usage})


def client_of(fake: Gateway) -> httpx.Client:
    return gateway.client("http://gateway", "token", "ingestion", httpx.MockTransport(fake))


def run(
    url: str,
    blobs: Path,
    gateway: Gateway,
    deadline: float = 0.0,
    routes: worker.RoutesReady | None = None,
    max_chunks: int = 400,
) -> bool:
    """One job, if one is claimable, by a worker that validates its jobs and events; `routes` is the readiness a job
    that finds the route away clears; its finish seals by `max_chunks`."""
    client = client_of(gateway)
    routes = routes or worker.RoutesReady(role_url(url, "ingestion"), client)
    process = worker.handler(blobs, client, PER_REQUEST, deadline, routes, max_chunks)
    with Worker(role_url(url, "ingestion"), "ingestion", {worker.JOB: process}, validate=validate) as one:
        return one.run_once()


def sweep(url: str, max_chunks: int = 400) -> int:
    with connect(url, "ingestion") as conn:
        return worker.sweep(conn, max_chunks)


def bind_parity(url: str, corpus: str = "c") -> None:
    """The operator binds the ingestion service's parity profiles to `corpus` (09 §3.2), here as `coordinator`."""
    for profile in journal.PARITY:
        bind(url, corpus, profile["name"], **{profile["kind"]: profile["config"]})
