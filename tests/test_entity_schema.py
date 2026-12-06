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


def test_a_change_names_its_link_or_for_a_merge_both_entities_and_only_registered_ones(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        [(eve,)] = conn.execute(ENTITY, ("eve", "eve")).fetchall()
        [(fay,)] = conn.execute(ENTITY, ("fay", "fay")).fetchall()
        conn.execute(CHANGE, (1, "add", 7, eve, "mention", None, None))
        conn.execute(CHANGE, (2, "merge", None, None, None, eve, fay))
        for refused, cases in [
            (
                psycopg.errors.CheckViolation,
                [
                    (3, "add", None, eve, "mention", None, None),
                    (3, "remove", 7, eve, None, None, None),
                    (3, "merge", None, None, None, eve, None),
                ],
            ),
            (  # an entity id is an identity value, never 0
                psycopg.errors.ForeignKeyViolation,
                [
                    (3, "add", 7, 0, "mention", None, None),
                    (3, "merge", None, None, None, 0, fay),
                    (3, "merge", None, None, None, eve, 0),
                ],
            ),
        ]:
            for seq, op, chunk, entity, link_type, lo, hi in cases:
                with pytest.raises(refused):
                    conn.execute(CHANGE, (seq, op, chunk, entity, link_type, lo, hi))


def test_a_batch_is_resolved_once(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        conn.execute(APPLIED, ("k1", 1, None))
        conn.execute(APPLIED, ("k2", None, uuid.uuid4()))  # a `reresolve` row has no batch
        conn.execute(APPLIED, ("k3", None, uuid.uuid4()))
        with pytest.raises(psycopg.errors.UniqueViolation):
            conn.execute(APPLIED, ("k4", 1, None))


def test_an_entity_is_one_key_of_its_corpus_and_redirects_exactly_when_merged(db_url: str) -> None:
    with connect(db_url, "entity") as conn:
        [(bo,)] = conn.execute(ENTITY, ("bo", "bo")).fetchall()
        with pytest.raises(psycopg.errors.UniqueViolation):  # the natural key a resolver looks up (03 §7.3 step 1)
            conn.execute(ENTITY, ("bo", "Bo"))
        conn.execute(ENTITY.replace("'c'", "'d'"), ("bo", "bo"))  # another corpus has its own
        [(cy,)] = conn.execute(ENTITY, ("cy", "cy")).fetchall()
        conn.execute("UPDATE entity.entities SET status = 'merged', redirect_to = %s WHERE entity_id = %s", (bo, cy))
        for status, redirect in [("merged", None), ("active", bo), ("dormant", bo)]:
            with pytest.raises(psycopg.errors.CheckViolation):
                conn.execute(
                    "UPDATE entity.entities SET status = %s, redirect_to = %s WHERE entity_id = %s",
                    (status, redirect, bo),
                )
