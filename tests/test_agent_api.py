"""The agent's API (13 §6): a session belongs to the reader who opened it, in one corpus that binds an `agent` profile;
the list by last use, page by page; a repeated key; the sweep of the sessions nobody uses."""

import contextlib
import datetime as dt
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
from fastapi.testclient import TestClient
from ig_agent import __main__ as agent
from ingestiontest import READER
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import bind
from psycopg.types.json import Jsonb

pytestmark = needs_database
SESSIONS = "/v1/corpora/c/agent/sessions"
OTHER = READER | {"X-User-Id": "reader-2"}
RETENTION = dt.timedelta(days=90)


@contextlib.contextmanager
def served(url: str) -> Iterator[TestClient]:
    nobody = httpx.Client()  # no session asks the gateway or navigation
    app = agent.create(role_url(url, "agent"), RETENTION, nobody, nobody, at_once=1, lease=60.0)
    with TestClient(app, headers=READER) as client:
        yield client


def bound(url: str) -> None:
    """Corpus `c` binds an `agent` profile, and has the alias `named`."""
    bind(url, agent={"route": "agent"})
    with connect(url, "coordinator") as conn:
        conn.execute("INSERT INTO pipeline.corpus_aliases (alias, corpus_id, switched_by) VALUES ('named', 'c', 't')")


def refused(answer: httpx.Response, status: int, code: str) -> dict[str, Any]:
    error: dict[str, Any] = answer.json()["error"]
    assert (answer.status_code, error["code"]) == (status, code), answer.text
    return error


def opened(client: TestClient, title: str | None = None, **headers: str) -> str:
    answer = client.post(SESSIONS, json={"title": title} if title else None, headers=headers)
    assert answer.status_code == 201, answer.text
    return str(answer.json()["session_id"])


def test_a_session_is_opened_where_the_corpus_binds_an_agent_and_is_its_reader_s_alone(url: str) -> None:
    with served(url) as client:
        bind(url, layout={})  # a profile of another kind makes no agent
        assert refused(client.post(SESSIONS), 409, "conflict")["details"] == {"kind": "agent"}
        assert rows(url, "SELECT count(*) FROM agent.sessions") == [(0,)]
        bound(url)
        first = opened(client, "Bridges")
        assert client.get(f"{SESSIONS}/{first}").json() == {
            "session_id": first,
            "title": "Bridges",
            "created_at": client.get(SESSIONS).json()["items"][0]["created_at"],
            "last_turn_at": None,
            "turns": [],
            "notes": [],
        }
        named = "/v1/corpora/named/agent/sessions"  # by the corpus's alias
        assert client.get(f"{named}/{first}").status_code == 200
        assert client.get(named).json() == client.get(SESSIONS).json()
        one = f"{SESSIONS}/{first}"
        for method, path, headers in (
            ("GET", one, OTHER),  # another user's, as one that does not exist
            ("DELETE", one, OTHER),
            ("GET", f"{SESSIONS}/{uuid.uuid4()}", READER),
            ("DELETE", f"{SESSIONS}/{uuid.uuid4()}", READER),
            ("GET", one.replace("/c/", "/other/"), READER),
        ):
            refused(client.request(method, path, headers=headers), 404, "not_found")
        assert client.get(SESSIONS, headers=OTHER).json() == {"items": [], "next_cursor": None}
        assert client.delete(one).status_code == 204
        refused(client.get(one), 404, "not_found")
        refused(client.delete(one), 404, "not_found")


def test_a_session_of_another_corpus_is_not_found_under_this_one(url: str) -> None:
    with served(url) as client:
        bound(url)
        session = opened(client)
        with connect(url, "coordinator") as conn:
            conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'test')")
        refused(client.get(f"/v1/corpora/d/agent/sessions/{session}"), 404, "not_found")
        refused(client.delete(f"/v1/corpora/d/agent/sessions/{session}"), 404, "not_found")
        assert client.get("/v1/corpora/d/agent/sessions").json()["items"] == []


def test_every_operation_needs_the_reader_and_refuses_what_the_contract_does_not_take(url: str) -> None:
    bound(url)
    with served(url) as client:
        for method, path in (("GET", SESSIONS), ("POST", SESSIONS), ("GET", f"{SESSIONS}/{uuid.uuid4()}")):
            refused(client.request(method, path, headers={"X-User-Id": ""}), 401, "unauthenticated")
            refused(client.request(method, path, headers={"X-User-Roles": "none"}), 403, "forbidden")
        for body in ({"title": ""}, {"title": "a" * 201}, {"title": "a\x00"}, {"name": "a"}):
            refused(client.post(SESSIONS, json=body), 400, "invalid_request")
        for query in ("limit=0", "limit=101", "cursor=1", f"cursor=1.{uuid.uuid4()}0"):
            refused(client.get(f"{SESSIONS}?{query}"), 400, "invalid_request")
        refused(client.get(f"{SESSIONS}/x"), 400, "invalid_request")


def test_the_same_key_opens_one_session_and_with_another_request_it_is_a_conflict(url: str) -> None:
    bound(url)
    with served(url) as client:
        key = {"Idempotency-Key": "k"}
        assert opened(client, "a", **key) == opened(client, "a", **key)
        refused(client.post(SESSIONS, json={"title": "b"}, headers=key), 409, "conflict")
        refused(client.post(SESSIONS, json={"title": "a"}, headers=key | OTHER), 409, "conflict")
        assert rows(url, "SELECT title FROM agent.sessions") == [("a",)]


def test_the_list_goes_by_last_use_page_by_page_and_two_used_at_once_are_each_listed_once(url: str) -> None:
    bound(url)
    with served(url) as client:
        made = [opened(client, title) for title in "abcde"]
        with connect(url, "agent") as conn:  # `a` had a turn last; `c` and `d` were opened in one microsecond
            conn.execute("UPDATE agent.sessions SET last_turn_at = now() + interval '1 hour' WHERE title = 'a'")
            at = "UPDATE agent.sessions SET created_at = %s WHERE title = ANY(%s)"
            conn.execute(at, ("2026-01-01T00:00:00.123456Z", ["c", "d"]))
            conn.execute(at, ("2026-01-01T00:00:00.123457Z", ["b"]))
        tied = sorted(made[2:4], reverse=True)
        listed: list[str] = []
        cursor, pages = "", 0
        while cursor is not None:
            page = client.get(SESSIONS, params={"limit": 2} | ({"cursor": cursor} if cursor else {})).json()
            listed += [item["session_id"] for item in page["items"]]
            cursor, pages = page["next_cursor"], pages + 1
        assert (listed, pages) == ([made[0], made[4], made[1], *tied], 3)


def test_opening_a_session_deletes_those_unused_for_the_time_a_session_is_kept(url: str) -> None:
    bound(url)
    with served(url) as client:
        kept, asked = opened(client, "kept"), opened(client, "asked")
        with connect(url, "coordinator") as conn:
            conn.execute("INSERT INTO pipeline.corpora (corpus_id, title) VALUES ('d', 'test')")
        bind(url, "d", agent={"route": "agent"})  # the sweep is of the deployment, whoever opens a session and where
        unused = client.post("/v1/corpora/d/agent/sessions", headers=OTHER).json()["session_id"]
        with connect(url, "agent") as conn:
            old = "UPDATE agent.sessions SET created_at = now() - %s WHERE session_id = ANY(%s::uuid[])"
            conn.execute(old, (RETENTION + dt.timedelta(minutes=1), [unused, asked]))
            conn.execute(old, (RETENTION - dt.timedelta(minutes=1), [kept]))
            conn.execute("UPDATE agent.sessions SET last_turn_at = now() WHERE session_id = %s", (asked,))
        new = opened(client, "new")
        assert {row[0] for row in rows(url, "SELECT session_id::text FROM agent.sessions")} == {kept, asked, new}


def test_the_metrics_count_each_corpus_s_sessions(url: str) -> None:
    bound(url)
    with served(url) as client:
        opened(client), opened(client)
        assert 'ig_agent_sessions{corpus_id="c"} 2' in client.get("/metrics").text
        assert client.get("/ready").status_code == 200


def test_a_profile_of_the_kind_agent_is_registered_by_the_service_s_role_and_no_other_kind_is_new(url: str) -> None:
    with connect(url, "agent") as conn:
        query = "SELECT pipeline.register_profile('agent', 'p', %s)"
        [(profile,)] = conn.execute(query, (Jsonb({"route": "agent"}),)).fetchall()
    assert profile.startswith("agent:p@")
