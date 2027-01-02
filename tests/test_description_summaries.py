"""A node's summary claimed, stored and failed (06 §7.1, §7.5; decision 25): what a claim takes follows the state
`summaries_v1` gives, two callers of one node get one claim, an expired claim is taken over and the writer that lost
it writes nothing, and a result for a node closed meanwhile is discarded; a `fresh` row is claimed for an upgrade while
a part it read as a passport has a text of the same profile (PL-140). Rows are planted; the generation arrives with
WP8.4."""

import datetime as dt
import time
from typing import Any

import pytest
from ig_description import concepts
from ig_description.summaries import CLAIM, UNWRITTEN, Claim, Summary, claim, fail, store
from pgtest import connect, held, needs_database, rows
from pipelinetest import bind
from psycopg.types.json import Jsonb

pytestmark = needs_database
LEASE, HOUR, NOW = dt.timedelta(minutes=5), dt.timedelta(hours=1), dt.timedelta(0)
OTHER = "summary:other@000000000000"
VIEW = "SELECT state, text FROM description_api.summaries_v1 WHERE (corpus_id, node_ref) = ('c', 'concept:1')"
ROW = "SELECT state, text, error, summary_profile, generating_until FROM description.summaries"
ERROR = {"code": "upstream_error", "message": "the provider failed", "retryable": True}


def plant(url: str, state: str, profile: str, until: str | None = None) -> None:
    """Concept 1's summary in `state` under `profile`, with earlier text; `until` its claim's end, past or future."""
    end = {None: None, "past": "-1 second", "future": "1 hour"}[until]
    with connect(url, "description") as conn:
        conn.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile,"
            " generating_until) VALUES ('c', 'concept:1', %s, 'Old', 'old text', '[]', %s,"
            " clock_timestamp() + %s::interval)",
            (state, profile, end),
        )


def made(profile: str, title: str = "New") -> Summary:
    usage = {"prompt_tokens": 9, "completion_tokens": 3, "total_tokens": 12}
    return Summary(title, f"{title} text.", ["concept:2"], [1, 2], {"epoch": 1}, profile, "on_demand", usage)


def claimed(url: str, profile: str, **given: Any) -> Claim | None:
    with connect(url, "description") as conn:
        return claim(conn, "c", "concept:1", profile, **({"lease": LEASE, "cooldown": HOUR} | given))


@pytest.mark.parametrize(
    ("state", "under", "until", "given", "before", "taken"),
    [
        (None, "", None, {}, None, True),  # absent
        ("fresh", "bound", None, {}, "fresh", False),
        ("fresh", "bound", None, {"refresh": True}, "fresh", True),
        ("fresh", "other", None, {}, "stale", True),  # read as stale: written under another profile (06 §7.1)
        ("stale", "bound", None, {}, "stale", True),
        ("generating", "bound", "future", {}, "generating", False),  # another caller holds it
        ("generating", "bound", "past", {}, "generating", True),  # an expired claim is taken over
        ("failed", "bound", None, {}, "failed", False),  # within its cool-down
        ("failed", "bound", None, {"cooldown": NOW}, "failed", True),
        ("closed", "bound", None, {"refresh": True}, "closed", False),  # a node not active (06 §10 criterion 3)
    ],
)
def test_what_a_claim_takes_follows_the_state_summaries_v1_gives(
    url: str, state: str | None, under: str, until: str | None, given: dict[str, Any], before: str | None, taken: bool
) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    if state:
        plant(url, state, profile if under == "bound" else OTHER, until)
    with connect(url, "description") as conn:
        assert conn.execute(VIEW).fetchone() == (None if before is None else (before, "old text"))
        token = claim(conn, "c", "concept:1", profile, **({"lease": LEASE, "cooldown": HOUR} | given))
        assert (token is not None) == taken
        after = conn.execute(VIEW).fetchone()
        assert after == (("generating", None if state is None else "old text") if taken else (before, "old text"))
        stranger = Claim(dt.datetime(2000, 1, 1, tzinfo=dt.UTC))  # no claim holds it: nothing else changes the row
        assert not store(conn, "c", "concept:1", stranger, made(profile))
        assert not fail(conn, "c", "concept:1", stranger, ERROR)
        assert conn.execute(VIEW).fetchone() == after


@pytest.mark.parametrize(
    ("read", "part", "under", "upgrade", "taken"),
    [
        ("passport", "fresh", "bound", True, True),
        ("passport", "fresh", "bound", False, False),
        ("passport", "stale", "bound", True, False),
        ("passport", "fresh", "other", True, False),
        ("description", "fresh", "bound", True, False),  # rewritten since it was selected
        ("passport", None, "bound", True, False),
    ],
)
def test_an_upgrade_takes_a_fresh_row_only_while_a_part_has_a_text_it_was_not_written_from(
    url: str, read: str, part: str | None, under: str, upgrade: bool, taken: bool
) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    plant(url, "fresh", profile)
    with connect(url, "description") as conn:
        sources = Jsonb([{"ref": "concept:2", "title": "T", "share": 1, "as": read}])
        conn.execute("UPDATE description.summaries SET sources = %s", (sources,))
        if part:
            put = "INSERT INTO description.summaries (corpus_id, node_ref, state, title, text, links, summary_profile)"
            put += " VALUES ('c', 'concept:2', %s, 'T', 'x', '[]', %s)"
            conn.execute(put, (part, profile if under == "bound" else OTHER))
        view = "SELECT upgradable FROM description_api.summaries_v1 WHERE node_ref = 'concept:1'"
        assert conn.execute(view).fetchone() == (taken or not upgrade,)
    assert (claimed(url, profile, upgrade=upgrade) is not None) == taken


@pytest.mark.parametrize(
    ("before", "refresh", "refreshing", "after"),
    [
        ("fresh", False, None, "fresh"),
        ("fresh", False, "since", "stale"),
        ("fresh", False, "begun", "stale"),  # the passport was written, and the rows not yet turned, at the claim
        ("fresh", True, "since", "failed"),
        ("stale", False, "since", "failed"),
    ],
)
def test_an_upgrade_that_fails_leaves_the_text_as_it_was_unless_a_refresh_passed_the_row_by_meanwhile(
    url: str, before: str, refresh: bool, refreshing: str | None, after: str
) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    plant(url, before, profile)
    put = "INSERT INTO description.passports (corpus_id, node_ref, top_terms, top_entities, medoid_chunks,"
    put += " member_count, members_sketch, basis, passport_profile) VALUES ('c', %s, '[]', '[]', '[]', 1, '{1}',"
    put += " %s, 'p')"
    earlier, later = ({"epoch": n, "run_id": f"00000000-0000-0000-0000-00000000000{n}"} for n in (1, 2))
    moves = "UPDATE description.passports SET basis = %s WHERE node_ref = 'concept:1'"
    with connect(url, "description") as conn:
        conn.execute(put, ("concept:1", Jsonb(later if refreshing == "begun" else earlier)))
        applied = "INSERT INTO description.applied (corpus_id, stream, run_id) VALUES ('c', 'communities', %s)"
        conn.execute(applied, (earlier["run_id"],))
        conn.execute(
            "INSERT INTO description.summaries (corpus_id, node_ref, state, summary_profile) VALUES ('c', 'concept:2',"
            " 'fresh', %s)",
            (profile,),
        )
        sources = Jsonb([{"ref": "concept:2", "title": "T", "share": 1, "as": "passport"}])
        conn.execute("UPDATE description.summaries SET sources = %s WHERE node_ref = 'concept:1'", (sources,))
    token = claimed(url, profile, upgrade=True, refresh=refresh)
    with connect(url, "description") as conn:
        conn.execute(put, ("concept:3", Jsonb(later)))  # another node's
        if refreshing:
            conn.execute(moves, (Jsonb(later),))
            conn.execute("UPDATE description.applied SET run_id = %s", (later["run_id"],))
        else:  # the same run's passport again, as a campaign that recomputes them writes it: the node has not changed
            conn.execute("UPDATE description.passports SET passport_profile = 'q' WHERE node_ref = 'concept:1'")
        assert token is not None and fail(conn, "c", "concept:1", token, ERROR)
        assert conn.execute(ROW + " WHERE node_ref = 'concept:1'").fetchone() == (
            after,
            "old text",
            ERROR,
            profile,
            None,
        )


@pytest.mark.parametrize(("state", "until"), [(None, None), ("stale", None), ("generating", "past")])
def test_a_second_caller_waits_for_the_first_claim_and_then_finds_the_node_claimed(
    url: str, state: str | None, until: str | None
) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    if state:
        plant(url, state, profile, until)
    first = {"corpus": "c", "node": "concept:1", "profile": profile, "lease": LEASE, "cooldown": HOUR}
    query = CLAIM.format(rule=UNWRITTEN)
    second = held(url, [(query, first | {"refresh": False})], lambda: claimed(url, profile), role="description")
    assert second == [None]  # it met the first claim uncommitted, waited, and found the node claimed
    assert rows(url, VIEW) == [("generating", None if state is None else "old text")]


def test_an_expired_claim_is_taken_over_and_the_writer_that_lost_it_writes_nothing(url: str) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    first = claimed(url, profile, lease=dt.timedelta(milliseconds=1))
    time.sleep(0.05)
    second = claimed(url, profile)
    assert first is not None and second is not None and second > first
    with connect(url, "description") as conn:
        assert not store(conn, "c", "concept:1", first, made(profile, "Late"))  # while the new claim is open
        assert not fail(conn, "c", "concept:1", first, ERROR)
        assert conn.execute(VIEW).fetchone() == ("generating", None)
        assert store(conn, "c", "concept:1", second, made(profile))
        assert not store(conn, "c", "concept:1", first, made(profile, "Late"))  # nor once it is stored
        assert conn.execute(VIEW).fetchone() == ("fresh", "New text.")


def test_a_stored_summary_is_fresh_and_a_failed_one_keeps_its_earlier_text(url: str) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    plant(url, "fresh", OTHER)  # read as stale
    token = claimed(url, profile)
    with connect(url, "description") as conn:
        assert conn.execute(VIEW).fetchone() == ("generating", "old text")  # readable while it is regenerated
        assert conn.execute(ROW).fetchone()[3] == OTHER  # the profile its text was written under, until the store
        assert token is not None and fail(conn, "c", "concept:1", token, ERROR)
        assert conn.execute(ROW).fetchone() == ("failed", "old text", ERROR, OTHER, None)
    assert claimed(url, profile) is None  # within its cool-down
    token = claimed(url, profile, cooldown=NOW)
    with connect(url, "description") as conn:
        assert token is not None and store(conn, "c", "concept:1", token, made(profile))
        stored = conn.execute(
            "SELECT state, title, text, links, members_sketch, basis, summary_profile, origin, usage, error,"
            " generating_until, generated_at IS NOT NULL FROM description.summaries WHERE node_ref = 'concept:1'"
        ).fetchone()
    summary = made(profile)
    assert stored == (
        "fresh",
        "New",
        "New text.",
        ["concept:2"],
        [1, 2],
        {"epoch": 1},
        profile,
        "on_demand",
        summary.usage,
        None,
        None,
        True,
    )


def test_a_result_for_a_node_closed_meanwhile_is_discarded(url: str) -> None:
    profile = bind(url, summary={"stale_shift": 0.2})["summary"]
    token = claimed(url, profile)
    assert token is not None
    with connect(url, "description") as conn:
        conn.execute(concepts.CLOSE, {"corpus": "c", "node": "concept:1"})  # the concept refresh ends the node
        assert not store(conn, "c", "concept:1", token, made(profile))
        assert not fail(conn, "c", "concept:1", token, ERROR)
        assert conn.execute(VIEW).fetchone() == ("closed", None)
