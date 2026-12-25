"""Entities by name (07 §7.7; docs/agent/01-toolset-ssd.md §5.4).

The name is read as the registry reads a mention, its leading article and the marks around it dropped, and its words
(`ig_common.forms`) are held against the corpus's forms. The name itself is held against the entities' own names, which
reaches those whose name gave no form that names a chunk: as the registry's key, and as written, since an entity with a
Cyrillic name shows a surface and not its key.
One statement answers with one row, as a facet's does: what matched is put beside the scope's count of its entities,
and what is shown of each is looked up by an index.

ponytail: every search reads the corpus's forms and entities whole, a tenth of a second for 90,000; a word index on the
forms when a registry is too large for that. An entity's own name is met as it is written, not by its lemmas.
"""

import re
from typing import Annotated, Any

from ig_common.forms import canon, words
from ig_common.scope import Label, Scope, Strict, sendable
from pydantic import AfterValidator, Field, StringConstraints

from ig_navigation import facet
from ig_navigation.scope import Compiled


class EntitySearchRequest(Strict):
    name: Annotated[str, StringConstraints(min_length=1, max_length=200), AfterValidator(sendable)]
    labels: Annotated[list[Label] | None, Field(min_length=1, max_length=25)] = None
    scope: Scope | None = None
    limit: Annotated[int | None, Field(ge=1)] = None


# The entities the name meets, each by its best match: 1 `exact`, 2 `words`, 3 `prefix`. A name without a word meets no
# form. A form may begin as an article does ("a b", of a name A/B), so it is equal to the name's words with its article
# too. Both sides are lower case under one collation, whatever the server's.
NAMED = """SELECT entity_id, CASE WHEN form_words IN (%(name_words)s, %(all_words)s) THEN 1
                WHEN string_to_array(form_words, ' ') @> string_to_array(%(name_words)s, ' ') THEN 2 ELSE 3 END AS match
        FROM entity_api.forms_v1
        WHERE corpus_id = %(corpus)s AND %(name_words)s <> '' AND ' ' || form_words LIKE ALL (%(begun)s::text[])
        UNION ALL SELECT entity_id, 1 FROM entity_api.entities_v1 WHERE corpus_id = %(corpus)s
            AND lower(canonical_form COLLATE pg_c_utf8) IN (%(key)s, lower(%(name)s::text COLLATE pg_c_utf8))"""


def statement(
    corpus: str, scope: Compiled | None, name: str, labels: list[str] | None, limit: int
) -> tuple[str, dict[str, Any]]:
    """The statement of the entities that `name` meets, and its parameters: one row of `total`, the `limit` first
    `items` and, with a `scope`, its `scope_size`. With one, an entity that none of its chunks mentions is left out."""
    ctes, size = "", "NULL::jsonb"
    met = f"SELECT entity_id, min(match) AS match, 0 AS chunks FROM ({NAMED}) n GROUP BY entity_id"
    if scope:  # the names and the counts put beside each other, and not joined
        ctes, size = f"{scope.ctes}, ", "(SELECT to_jsonb(z) FROM scope_size z)"
        met = f"""SELECT entity_id, min(match) AS match, sum(chunks) AS chunks FROM (
                SELECT n.*, 0 AS chunks FROM ({NAMED}) n
                UNION ALL SELECT key, NULL, chunks FROM ({facet.items(scope, "entity")}) i
            ) m GROUP BY entity_id HAVING min(match) IS NOT NULL AND sum(chunks) > 0"""
    query = f"""
        WITH {ctes}listed AS (
            SELECT 'entity:' || m.entity_id AS ref, e.canonical_form AS name, e.label, e.status,
                   CASE WHEN e.redirect_to IS NOT NULL THEN ARRAY['entity:' || e.redirect_to] END AS redirect,
                   (ARRAY['exact', 'words', 'prefix'])[m.match] AS match,
                   {"m.chunks" if scope else "coalesce(g.mention_degree, 0)"} AS chunks,
                   coalesce(g.mention_degree, 0) AS mention_degree, coalesce(g.name_degree, 0) AS name_degree,
                   coalesce(g.anchor_status, 'singleton') AS anchor_status,
                   coalesce(g.name_status, 'singleton') AS name_status, g.specificity,
                   row_number() OVER (ORDER BY m.match, coalesce(g.mention_degree, 0) DESC, m.entity_id) AS place
            FROM ({met}) m
            CROSS JOIN LATERAL (
                SELECT * FROM entity_api.entities_v1 WHERE corpus_id = %(corpus)s AND entity_id = m.entity_id
                    AND (%(labels)s::text[] IS NULL OR label = ANY(%(labels)s::text[])) OFFSET 0) e
            LEFT JOIN LATERAL (
                SELECT * FROM graph_api.entity_nodes_v1
                WHERE corpus_id = %(corpus)s AND entity_id = m.entity_id OFFSET 0) g ON true
        )
        SELECT {size} AS scope_size, (SELECT count(*) FROM listed) AS total,
               coalesce((SELECT jsonb_agg(to_jsonb(l) - 'place' ORDER BY place) FROM listed l
                         WHERE place <= %(limit)s), '[]') AS items"""
    key = canon(name)
    asked = words(key)
    return query, (scope.params if scope else {"corpus": corpus}) | {
        "name": name.strip(),
        "key": key,
        "name_words": asked,
        "all_words": words(name),
        "begun": ["% " + re.sub(r"([\\%_])", r"\\\1", word) + "%" for word in asked.split()],
        "labels": labels,
        "links": ["mention"],
        "limit": limit,
    }
