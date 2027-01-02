"""A corpus's documents as `navigation` and `description` read them alike.

`RANKED` is a node's documents, ranked (07 §6.1, PL-108; 06 §7.5, PL-138): the list navigation answers and the one a
topic's description takes its sources from, by one statement, so that a description's sources are documents of the list
its reader opens. It reads the contracts' views only. Each document has its share of the membership weight of the
node's current chunks (a community: its concepts in run `run`), its heaviest chunk, the node's part of the document by
weight, and the document's current chunks, of which `chunks` are the node's. Listed are those before which less than
`cover` of the weight is reached, `limit` rows.

`extract` joins some of a document's chunks into one text: a source of a description, and what navigation reads."""

import itertools
from collections.abc import Sequence
from typing import Any

RANKED = """
WITH topics AS (
    SELECT %(id)s::bigint AS concept_id WHERE %(type)s = 'concept'
    UNION ALL
    SELECT m.concept_id FROM analytics_api.community_members_v1 m
    WHERE %(type)s = 'community' AND m.corpus_id = %(corpus)s AND m.run_id = %(run)s AND m.community_id IN (
        SELECT %(id)s::bigint
        UNION ALL
        SELECT c.community_id FROM analytics_api.communities_v1 c
        WHERE c.corpus_id = %(corpus)s AND c.run_id = %(run)s AND c.parent_id = %(id)s)
), weighed AS (
    SELECT c.document_id, c.chunk_id, sum(m.weight) AS weight
    FROM graph_api.chunk_concepts_v1 m JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
    WHERE m.corpus_id = %(corpus)s AND m.concept_id IN (SELECT concept_id FROM topics)
        AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
    GROUP BY c.document_id, c.chunk_id
), ranked AS (
    SELECT document_id, count(*) AS chunks, sum(weight) AS weight,
           (array_agg(chunk_id ORDER BY weight DESC, chunk_id))[1] AS chunk_id,
           sum(weight) / sum(sum(weight)) OVER () AS share,
           coalesce(sum(sum(weight)) OVER (ORDER BY sum(weight) DESC, document_id
                                           ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING), 0)
               / sum(sum(weight)) OVER () AS before,
           count(*) OVER () AS total,
           row_number() OVER (ORDER BY sum(weight) DESC, document_id) AS rank
    FROM weighed GROUP BY document_id HAVING sum(weight) > 0
), listed AS (
    SELECT * FROM ranked WHERE before < %(cover)s AND rank <= %(limit)s
), own AS MATERIALIZED (
    SELECT c.document_id, c.chunk_id FROM ingestion_api.chunks_v1 c
    WHERE c.corpus_id = %(corpus)s AND c.document_id IN (SELECT document_id FROM listed)
        AND c.batch_seq IS NOT NULL AND c.retired_batch_seq IS NULL
), whole AS (
    SELECT o.document_id, sum(m.weight) AS weight
    FROM own o JOIN graph_api.chunk_concepts_v1 m ON m.corpus_id = %(corpus)s AND m.chunk_id = o.chunk_id
    GROUP BY o.document_id
), counted AS (
    SELECT document_id, count(*) AS current_chunks FROM own GROUP BY document_id
)
SELECT r.document_id, d.external_id, d.title, d.source_uri, r.chunks, r.share, r.chunk_id, r.total,
       least(r.weight / w.weight, 1) AS document_share,  -- two sums of the same weights may differ in the last bit
       n.current_chunks
FROM listed r LEFT JOIN whole w USING (document_id) JOIN counted n USING (document_id)  -- LEFT: not computed unread
JOIN ingestion_api.documents_v1 d USING (document_id)
ORDER BY r.rank
"""

GAP = "\n[…]\n"  # between two chunks of a document, others that were not chosen


def extract(chunks: Sequence[dict[str, Any]]) -> list[str]:
    """A document's `chunks`, in their order in it, as the pieces of one text."""
    pieces = [chunk["text"] for chunk in chunks[:1]]
    for before, chunk in itertools.pairwise(chunks):
        repeated = before["char_end"] - chunk["char_start"]
        if chunk["section_id"] == before["section_id"] and repeated >= 0:
            pieces.append(chunk["text"][repeated:])
        else:  # the splitter drops the white space between two chunks that follow each other
            pieces.append(("\n" if chunk["ordinal"] == before["ordinal"] + 1 else GAP) + chunk["text"])
    return pieces
