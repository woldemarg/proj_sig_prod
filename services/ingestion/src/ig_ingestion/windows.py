"""The windows of a corpus's passages (02 §7.8): `python -m ig_ingestion.windows <corpus_id>` brings them to its current
chunks under the `windows` profile it binds, and prints what it did. The rows of retired chunks and of another profile
are removed; each chunk without a row is cut (`ig_common.windows`) and its windows embedded as passages are. A run that
is stopped keeps the pages it wrote, and the next goes on from there. A second run of a corpus waits for the first.

`IG_DATABASE_URL` connects as role `ingestion`; `IG_LLM_GATEWAY_URL` and `IG_SERVICE_TOKEN` reach the gateway.
ponytail: a command that an operator runs after a load; a job after each seal once a deployment binds the kind by
default.
"""

import argparse
import functools
import itertools
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import psycopg
from ig_common import gateway, settings
from ig_common.windows import windows
from ig_common.worker import JobFailed
from pydantic import BaseModel, NonNegativeInt, PositiveInt, ValidationError, model_validator

PAGE = 256  # chunks cut, embedded and committed together
AT_ONCE = 4  # requests: half of what the gateway's embeddings route takes, so that searches go on beside them
DEADLINE = 120.0  # seconds that a request which failed is sent again in
LOCK = "SELECT pg_advisory_lock(hashtext('ingestion.windows'), hashtext(%s))"  # a run's, till its connection closes
PROFILES = """
SELECT b.kind, b.profile_id, p.config FROM pipeline_api.corpus_profiles_v1 b JOIN pipeline_api.profiles_v1 p
    USING (profile_id)
WHERE b.corpus_id = %s AND b.kind IN ('embedding', 'windows')
"""
STALE = """
DELETE FROM ingestion.chunk_windows w
WHERE w.corpus_id = %(corpus)s AND (w.windows_profile <> %(profile)s OR EXISTS (
    SELECT FROM ingestion.chunks c
    WHERE (c.corpus_id, c.chunk_id) = (w.corpus_id, w.chunk_id) AND c.retired_batch_seq IS NOT NULL))
"""
MISSING = """
SELECT chunk_id, text FROM ingestion.chunks c
WHERE corpus_id = %(corpus)s AND batch_seq IS NOT NULL AND retired_batch_seq IS NULL AND chunk_id > %(after)s
    AND NOT EXISTS (SELECT FROM ingestion.chunk_windows w
                    WHERE (w.corpus_id, w.windows_profile, w.chunk_id) = (c.corpus_id, %(profile)s, c.chunk_id))
ORDER BY chunk_id LIMIT %(page)s
"""
STORE = """
INSERT INTO ingestion.chunk_windows (corpus_id, windows_profile, chunk_id, ordinal, char_start, char_end, vector)
VALUES (%s, %s, %s, %s, %s, %s, public.l2_normalize(%s::public.halfvec)) ON CONFLICT DO NOTHING
"""


class NoWindows(ValueError):
    """The corpus's profiles are none that windows are written under."""


class Windows(BaseModel, extra="forbid"):
    """A `windows` profile (02 §3.3)."""

    sentences: PositiveInt
    step: PositiveInt
    least: NonNegativeInt
    most: PositiveInt

    @model_validator(mode="after")
    def whole(self) -> Windows:
        if self.step > self.sentences:
            raise ValueError("a step wider than a window leaves sentences out")
        return self


def write(conn: psycopg.Connection[Any], client: httpx.Client, corpus: str) -> dict[str, int]:
    """Brings the corpus's windows to its current chunks: how many chunks were cut, windows stored and refused, and
    rows removed. `conn` is an autocommit connection of role `ingestion`."""
    conn.execute(LOCK, (corpus,))
    bound = {kind: (profile, config) for kind, profile, config in conn.execute(PROFILES, (corpus,)).fetchall()}
    if "windows" not in bound or "embedding" not in bound:
        raise NoWindows(f"corpus {corpus} binds no profile of the kind `windows` beside its embedding profile")
    profile, config = bound["windows"]
    try:
        cut, embedding = Windows.model_validate(config), gateway.Embedding.model_validate(bound["embedding"][1])
    except ValidationError:
        raise NoWindows(f"profile {profile} is not one that this release applies") from None
    if not embedding.embeddable:
        raise NoWindows(f"the embedding profile of corpus {corpus} centres its vectors, or is not in full precision")

    def call(method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return gateway.request(client, method, path, body, deadline=time.monotonic() + DEADLINE)

    most = gateway.check_route(call, embedding).get("max_batch") or 64
    embed = functools.partial(gateway.vectors_or_none, call, embedding)
    named = {"corpus": corpus, "profile": profile, "page": PAGE}
    done = {"chunks": 0, "windows": 0, "refused": 0, "removed": conn.execute(STALE, named).rowcount}
    after = 0
    with ThreadPoolExecutor(AT_ONCE) as pool:
        while page := conn.execute(MISSING, named | {"after": after}).fetchall():
            found = [
                (chunk, ordinal, start, end, text[start:end])
                for chunk, text in page
                for ordinal, (start, end) in enumerate(windows(text, cut.sentences, cut.step, cut.least, cut.most))
            ]
            asked = [[text for *_, text in some] for some in itertools.batched(found, most, strict=False)]
            vectors = itertools.chain.from_iterable(pool.map(embed, asked))
            rows = [
                (corpus, profile, *at, str(vector)) for (*at, _), vector in zip(found, vectors, strict=True) if vector
            ]
            with conn.transaction(), conn.cursor() as cur:
                cur.executemany(STORE, rows)
            done["chunks"] += len(page)
            done["windows"] += len(rows)
            done["refused"] += len(found) - len(rows)
            after = page[-1][0]
    conn.execute("ANALYZE ingestion.chunk_windows")
    return done


class Settings(settings.Settings):
    database_url: settings.Secret
    llm_gateway_url: str
    service_token: settings.Secret


def main() -> None:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition(":")[0])
    parser.add_argument("corpus_id")
    corpus = parser.parse_args().corpus_id
    config = settings.load(Settings)
    client = gateway.client(config.llm_gateway_url, config.service_token, "ingestion")
    try:
        with psycopg.connect(config.database_url, autocommit=True) as conn:
            done = write(conn, client, corpus)
    except (NoWindows, JobFailed) as failure:
        sys.exit(str(failure))
    print(json.dumps({"corpus_id": corpus} | done))


if __name__ == "__main__":
    main()
