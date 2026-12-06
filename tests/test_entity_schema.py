"""The rules of the entity schema (03 §5, §6; plan WP3.3) that its migration states."""

import uuid

import psycopg
import pytest
from pgtest import connect, needs_database

pytestmark = needs_database

ENTITY = (
    "INSERT INTO entity.entities (corpus_id, canonical_key, canonical_form, label, resolution_profile,"
    " created_change_seq) VALUES ('c', %s, %s, 'person', 'r', 1) RETURNING entity_id"
)
CHANGE = (
    "INSERT INTO entity.link_changes (corpus_id, change_seq, batch_seq, op, chunk_id, entity_id, link_type,"
    " resolution_profile, from_entity_id, to_entity_id) VALUES ('c', %s, 1, %s, %s, %s, %s, 'r', %s, %s)"
)
APPLIED = (
    "INSERT INTO entity.applied (idempotency_key, corpus_id, stage, batch_seq, campaign_id, through_change_seq)"
    " VALUES (%s, 'c', 'resolve', %s, %s, 0)"
)


def test_forms_v1_publishes_the_projectable_forms_only(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        [(one,)] = conn.execute(ENTITY, ("ada", "ada")).fetchall()
        [(two,)] = conn.execute(ENTITY, ("ada.", "ada.")).fetchall()  # another key, the same word form (PL-25)
        conn.execute(
            "INSERT INTO entity.forms (corpus_id, form_words, entity_id, origin, projectable, resolution_profile)"
            " VALUES ('c', 'ada', %s, 'canonical', true, 'r'), ('c', 'ada', %s, 'canonical', false, 'r')",
            (one, two),
        )
    with connect(db_url, "navigation") as conn:
        assert conn.execute("SELECT form_words, entity_id FROM entity_api.forms_v1").fetchall() == [("ada", one)]


def test_a_change_names_its_link_or_for_a_merge_both_entities(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        conn.execute(CHANGE, (1, "add", 7, 1, "mention", None, None))
        conn.execute(CHANGE, (2, "merge", None, None, None, 1, 2))
        for seq, op, chunk, entity, link_type, lo, hi in [
            (3, "add", None, 1, "mention", None, None),
            (3, "remove", 7, 1, None, None, None),
            (3, "merge", None, None, None, 1, None),
        ]:
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(CHANGE, (seq, op, chunk, entity, link_type, lo, hi))


def test_a_batch_is_resolved_once(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        conn.execute(APPLIED, ("k1", 1, None))
        conn.execute(APPLIED, ("k2", None, uuid.uuid4()))  # a `reresolve` row has no batch
        conn.execute(APPLIED, ("k3", None, uuid.uuid4()))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(APPLIED, ("k4", 1, None))
