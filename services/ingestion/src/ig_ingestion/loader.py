"""The corpus loader (02 §6.5): a directory of text files, or a list of article titles fetched as the prototype fetches
them, registered as uploads through the ingestion API under one submission; once none of those documents is waiting
for the worker, the corpus is sealed until nothing is pending.

    IG_API_TOKEN=<token> python -m ig_ingestion.loader <API URL> <corpus_id> (--directory DIR | --titles FILE)

It holds no state: run again on an unchanged source, it registers nothing new (ING-1), and it finishes what a stopped
run left. It calls the API through the edge proxy (11 §6) with the proxy's token of a role that registers and seals,
`operator` or `admin`, and sends no identity header.

Its functions are the load job's too (`ingestion.load_articles`, 02 §7.7: `handler`), which the ingestion process runs
on a worker thread of its own. The job fetches its submission's titles that hold no document yet, registers each
through the service's own API over the loopback with an operator's identity, records on the title's row its document
or why it has none, waits until no document job of the submission is queued or running, and seals what is left (its
documents seal as they finish, 02 §7.3); it completes with `ingestion.load.completed.v1`.
"""

import argparse
import contextlib
import functools
import json
import math
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import httpx
from ig_common.worker import JobFailed, LeaseLost, Released, Task

SOURCE = "https://en.wikipedia.org/w/api.php"  # the prototype's article source, a MediaWiki API
QUERY = {
    "action": "query",
    "format": "json",
    "formatversion": "2",
    "prop": "extracts|pageprops",
    "ppprop": "disambiguation",
    "explaintext": "1",
    "redirects": "1",
}
USER_AGENT = "corpus-loader/1.0"
DELAY, RETRIES = 1.5, 3  # the prototype's fetch: the pause before a request, doubled at each retry; tries a title
WAIT = 300.0  # seconds a title may wait in all on the source's 429s; a 429 beyond them spends a try
POLL, WAITING = 2.0, {"registered", "processing"}  # seconds between two reads of the documents still waiting
MEDIA_TYPES = {".txt": "text/plain", ".md": "text/markdown"}
JOB, LOADED = "ingestion.load_articles", "ingestion.load.completed.v1"
IDENTITY = {"X-User-Id": JOB, "X-User-Roles": "operator"}  # the load job's, which the proxy would otherwise set
Document = tuple[str, str, bytes, str]  # external id, title, content, media type
Sleep = Callable[[float], None]
# The load job's reads and writes of its submission (02 §7.7): the titles that hold no document yet, in order; a title's
# document or why it has none; the documents whose current version's job is still to run (one an operator cancelled
# is finished, for the load); the titles that hold a document and those that do not.
UNFETCHED = (
    "SELECT ordinal, title FROM ingestion.submission_titles WHERE submission_id = %s AND document_id IS NULL"
    " ORDER BY ordinal"
)
RECORD = (
    "UPDATE ingestion.submission_titles SET document_id = %s, skipped = %s WHERE submission_id = %s AND ordinal = %s"
)
UNPROCESSED = """
SELECT count(*) FROM ingestion.submission_titles t
JOIN ingestion.documents d USING (document_id)
JOIN pipeline_api.jobs_v1 j
    ON j.job_type = 'ingestion.process_document' AND j.scope->>'id' = d.document_id || ':' || d.current_version
WHERE t.submission_id = %s AND j.status IN ('queued', 'running')"""
COUNTS = (
    "SELECT count(document_id), count(*) - count(document_id) FROM ingestion.submission_titles WHERE submission_id = %s"
)
# The batches the load sealed, an attempt's before a restart included: their events carry its correlation id (10 §2)
SEALED = (
    "SELECT (payload->>'batch_seq')::int FROM pipeline_api.events_v1 WHERE corpus_id = %s"
    " AND event_type = 'ingestion.batch.sealed.v1' AND correlation_id = %s::uuid ORDER BY event_seq"
)


def directory(path: Path) -> Iterator[Document]:
    """Its `.txt` and `.md` files, at any depth, in path order: the path below `path` as external id, the file name
    without its suffix as title."""
    for file in sorted(path.rglob("*")):
        if (media_type := MEDIA_TYPES.get(file.suffix.lower())) and file.is_file():
            yield file.relative_to(path).as_posix(), file.stem, file.read_bytes(), media_type


def _asked(response: httpx.Response) -> float:
    """The seconds a 429 asks to wait (`Retry-After`, in seconds), at least `DELAY`, so that the waits of a title stay
    bounded in number too; infinite when it names none."""
    try:
        return max(float(response.headers["Retry-After"]), DELAY)
    except (KeyError, ValueError):
        return math.inf


def fetch(
    source: httpx.Client, title: str, sleep: Sleep, url: str = SOURCE, first: bool = False
) -> Document | Exception:
    """The article of `title` as plain text, under the title the source at `url` gives it (after redirects), or the
    last failure of its `RETRIES` tries (an error, no article under the title, a disambiguation page); `source` sends
    the user agent. Every try but a first request waits `DELAY` seconds, doubled at each retry. A 429 is waited as long
    as the source asks, at least `DELAY`, without spending a try, while the title's waits stay within `WAIT` seconds."""
    waited, failure = 0.0, Exception("no try")
    for attempt in range(RETRIES):
        if attempt or not first:
            sleep(DELAY * 2**attempt)
        try:
            response = source.get(url, params=QUERY | {"titles": title})
            while response.status_code == 429 and waited + (asked := _asked(response)) <= WAIT:
                sleep(asked)
                waited += asked
                response = source.get(url, params=QUERY | {"titles": title})
            [page] = response.raise_for_status().json()["query"]["pages"]
            if "extract" not in page or "pageprops" in page:
                raise LookupError("a disambiguation page" if "pageprops" in page else "no article under this title")
        except (httpx.HTTPError, ValueError, LookupError) as error:
            failure = error
        else:
            return page["title"], page["title"], page["extract"].encode(), "text/plain"
    return failure


def articles(
    source: httpx.Client, titles: Iterable[str], sleep: Sleep = time.sleep, url: str = SOURCE
) -> Iterator[Document]:
    """Each title's article (`fetch`); a title whose tries all fail is reported with its last failure and skipped."""
    for number, title in enumerate(titles):
        if isinstance(fetched := fetch(source, title, sleep, url, first=number == 0), Exception):
            print(f"skipped {title!r}: {fetched!r}", file=sys.stderr)
        else:
            yield fetched


def _call(api: httpx.Client, method: str, path: str, **request: Any) -> Any:
    """The ingestion API's JSON answer, or None for 204; an error answer raises `httpx.HTTPStatusError` with it."""
    response = api.request(method, path, **request)
    if response.is_error:
        message = f"{method} {path}: {response.status_code} {response.text}"
        raise httpx.HTTPStatusError(message, request=response.request, response=response)
    return response.json() if response.content else None


def _register(
    api: httpx.Client, corpus_id: str, submission: str, document: Document, chain: dict[str, str] | None = None
) -> Any:
    """The registration's answer for `document` under `submission`; `chain`, the headers of a causal chain."""
    external_id, title, content, media_type = document
    fields = {"external_id": external_id, "title": title, "submission_id": submission}
    files = {"file": ("source", content, media_type)}
    return _call(api, "POST", f"/v1/corpora/{corpus_id}/documents", data=fields, files=files, headers=chain)


def seal(api: httpx.Client, corpus_id: str, chain: dict[str, str] | None = None) -> list[int]:
    """The corpus sealed until nothing is pending: the numbers of the batches sealed."""
    sealed = []
    while batch := _call(api, "POST", f"/v1/corpora/{corpus_id}/batches:seal", headers=chain):
        sealed.append(batch["batch_seq"])
    return sealed


def load(
    api: httpx.Client,
    corpus_id: str,
    label: str,
    documents: Iterable[Document],
    sleep: Sleep = time.sleep,
) -> tuple[dict[str, int], list[int]]:
    """Registers `documents` under a new submission labelled `label` and waits until none of them is `registered` or
    `processing`, one an earlier run registered included; then seals the corpus until nothing is pending. Returns the
    documents by state and the numbers of the batches sealed."""
    corpus = f"/v1/corpora/{corpus_id}"
    submission = _call(api, "POST", f"{corpus}/submissions", json={"label": label})["submission_id"]
    states = {}
    for given in documents:
        answer = _register(api, corpus_id, submission, given)
        states[answer["document_id"]] = answer["state"]
    # ponytail: no bound while a document is not processed (the worker down, its job cancelled); add a deadline when
    # the loader runs unattended
    while waiting := [document for document, state in states.items() if state in WAITING]:
        print(f"waiting for {len(waiting)} of {len(states)} documents", file=sys.stderr)
        sleep(POLL)
        for document in waiting:
            states[document] = _call(api, "GET", f"{corpus}/documents/{document}")["state"]
    return dict(Counter(states.values())), seal(api, corpus_id)


def pause(task: Task, seconds: float) -> None:
    """A wait of the load job: `seconds`, or `LeaseLost` as soon as the heartbeat finds the lease gone (02 §7.7)."""
    if task.lost.wait(seconds):
        raise LeaseLost(task.job["job_id"])


class Listening:
    """The load worker's readiness: the API `api` has answered `/health`, so that a load a restart gave back is not
    claimed before the listener is up. Once it has answered it is not asked again, until a load finds it gone."""

    def __init__(self, api: httpx.Client) -> None:
        self.api, self.up = api, False

    def __call__(self) -> bool:
        if not self.up:
            with contextlib.suppress(httpx.TransportError):
                self.up = self.api.get("/health").is_success
        return self.up


@contextlib.contextmanager
def _own(ready: Listening) -> Iterator[None]:
    """A call of the service's own API. One that finds its listener gone, as at shutdown, which closes it before the
    job is given back, gives the job back unspent, and the load worker claims again once the API answers (02 §7.7)."""
    try:
        yield
    except (httpx.ConnectError, httpx.RemoteProtocolError) as gone:
        ready.up = False
        # ponytail: unbounded, as a document job's give-back is (02 §7.2): an API whose health answers while its
        # calls fail at the connection gives the load back each time; a cap on a job's releases once that is seen
        raise Released(str(gone)) from gone


def handler(
    api: httpx.Client,
    source: httpx.Client,
    url: str,
    ready: Listening,
    wait: Callable[[Task, float], None] = pause,
) -> Callable[[Task], None]:
    """The `ingestion.load_articles` handler (02 §7.7) on the API `api` and the article source at `url`; `ready` is the
    load worker's readiness, which a load that finds the API gone clears; `wait` is its every wait, a 429's included."""

    def load_articles(task: Task) -> None:
        submission, corpus = task.job["input"]["submission_id"], task.job["corpus_id"]
        sleep = functools.partial(wait, task)
        chain = {"X-Correlation-Id": task.job["correlation_id"]}  # its documents and batches are the load's (10 §2)
        if task.job.get("traceparent"):
            chain["traceparent"] = task.job["traceparent"]
        for number, (ordinal, title) in enumerate(task.conn.execute(UNFETCHED, (submission,)).fetchall()):
            task.check()  # before the fetch: a registration is recorded whoever holds the job now
            fetched = fetch(source, title, sleep, url, first=number == 0)
            document, reason = None, fetched if isinstance(fetched, Exception) else None
            if not isinstance(fetched, Exception):
                try:
                    with _own(ready):
                        document = _register(api, corpus, submission, fetched, chain)["document_id"]
                except httpx.HTTPStatusError as refused:  # a 4xx is the title's own (an empty article); a 5xx retries
                    if not refused.response.is_client_error:
                        raise
                    reason = refused
            task.conn.execute(RECORD, (document, None if reason is None else str(reason), submission, ordinal))
        [(documents, skipped)] = task.conn.execute(COUNTS, (submission,)).fetchall()
        if not documents:  # a machine without a route to the source: a dead job, which an operator retries
            raise JobFailed("not_found", f"no title of submission {submission} holds a document", retryable=False)
        # ponytail: no deadline while a document job waits (its route away, say); an operator who wants the corpus
        # free cancels the load (`jobs/{id}:cancel`); a deadline when loads run unattended for long
        while task.conn.execute(UNPROCESSED, (submission,)).fetchall() != [(0,)]:
            sleep(POLL)
        with _own(ready):
            seal(api, corpus, chain)
        sealed = task.conn.execute(SEALED, (corpus, task.job["correlation_id"])).fetchall()
        result = {"documents": documents, "skipped": skipped, "batches": [seq for (seq,) in sealed]}
        with task.finish([(LOADED, f"job:{task.job['job_id']}", result)]):  # [Proposed, PL-107] the load's end
            pass

    return load_articles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("api", help="the API's base URL: the edge proxy's")
    parser.add_argument("corpus_id")
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--directory", type=Path, help="loads its .txt and .md files")
    sources.add_argument(
        "--titles", type=Path, help=f"a UTF-8 file of article titles, one a line, fetched from {SOURCE}"
    )
    parser.add_argument("--user-agent", default=USER_AGENT, help="sent to the article source; name a contact there")
    parser.add_argument("--source", default=SOURCE, help="the article source's API (default: %(default)s)")
    args = parser.parse_args()
    if args.directory and not args.directory.is_dir():
        parser.error(f"no directory {args.directory}")
    if not (token := os.environ.get("IG_API_TOKEN", "").strip()):
        parser.error("IG_API_TOKEN is not set: the proxy's token of a role that registers and seals")
    given = (args.directory or args.titles).resolve()
    try:
        with (
            httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=60) as api,
            httpx.Client(headers={"User-Agent": args.user_agent}, timeout=60) as source,
        ):
            if args.directory:
                documents = directory(args.directory)
            else:
                lines = args.titles.read_text(encoding="utf-8-sig").splitlines()
                documents = articles(source, [line.strip() for line in lines if line.strip()], url=args.source)
            states, sealed = load(api, args.corpus_id, given.name or given.anchor, documents)
    except (httpx.HTTPError, OSError) as error:
        sys.exit(str(error))
    print(json.dumps({"corpus_id": args.corpus_id, "documents": states, "sealed_batches": sealed}))


if __name__ == "__main__":
    main()
