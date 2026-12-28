"""The corpus loader (02 §6.5): the records of one source, registered as uploads through the ingestion API under one
submission; once none of those documents is waiting for the worker, the corpus is sealed until nothing is pending.
What the source retires is then deleted, and the corpus sealed again.

    IG_API_TOKEN=<token> python -m ig_ingestion.loader <API URL> <corpus_id> \
        (--jsonl FILE | --directory DIR | --titles FILE)

A source is a function that gives records, a `Document` to register or a `Retirement` of one: `jsonl`, a file of JSON
lines; `directory`, a folder's text files; `articles`, titles fetched as the prototype fetches them. The first two give
the same on every run; the third needs the network, and gives the source's text of that day.

It holds no state: run again on an unchanged source, it registers nothing new (ING-1), and it finishes what a stopped
run left. It calls the API through the edge proxy (11 §6) with the proxy's token of a role that registers and seals,
`operator` or `admin`, and sends no identity header.

Its functions are the load job's too (`ingestion.load_articles`, 02 §7.7: `handler`), which the ingestion process runs
on a worker thread of its own. The job takes its submission's rows that hold no document yet, fetches the article of
each title or finds the document in the source of the demonstration that the load names, registers it through the
service's own API over the loopback with an operator's identity, records on the row its document or why it has none,
waits until no document job of the submission is queued or running, and seals what is left (its documents seal as they
finish, 02 §7.3). What the source retires follows. It completes with `ingestion.load.completed.v1`.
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
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Annotated, Any, Literal, NamedTuple

import httpx
from ig_common.worker import JobFailed, LeaseLost, Released, Task
from pydantic import BaseModel, ConfigDict, Field, ValidationError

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
Sleep = Callable[[float], None]
# The load job's reads and writes of its submission (02 §7.7): the rows that hold no document yet, in order; a row's
# document or why it has none; the documents whose current version's job is still to run (one an operator cancelled
# is finished, for the load); the rows that hold a document and those that do not.
UNFETCHED = (
    "SELECT ordinal, title, external_id FROM ingestion.submission_titles"
    " WHERE submission_id = %s AND document_id IS NULL ORDER BY ordinal"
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


class Document(NamedTuple):
    """A document to register."""

    external_id: str
    title: str
    content: bytes | Path  # a file is read when its document is registered: a source may be larger than the memory
    media_type: str
    metadata: dict[str, Any] | None = None


class Retirement(NamedTuple):
    """A document of the corpus to delete."""

    external_id: str


Record = Document | Retirement
Title = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"^[^\x00]*$")]  # a document's


class _Line(BaseModel):
    """A line of a file of records: a document with its `text`, or with a `path` to its file; or `op: retire`."""

    model_config = ConfigDict(extra="forbid", strict=True)
    external_id: str = Field(min_length=1)
    op: Literal["retire"] | None = None
    title: str | None = Field(None, min_length=1)
    text: str | None = None
    path: str | None = None
    metadata: dict[str, Any] | None = None

    def record(self, root: Path) -> Record:
        """What the line of a file in the folder `root` says; the file it names lies inside that folder, links
        followed."""
        if self.op:
            if self.model_fields_set != {"op", "external_id"}:
                raise ValueError("a retirement names its external_id alone")
            return Retirement(self.external_id)
        if self.title is None or (self.text is None) == (self.path is None):
            raise ValueError("a document has a title, and a `text` or a `path`")
        if self.path is None:
            return Document(self.external_id, self.title, (self.text or "").encode(), "text/plain", self.metadata)
        file = inside(root, self.path)
        if not (media_type := MEDIA_TYPES.get(file.suffix.lower())) or not file.is_file():
            raise ValueError(f"no file of {' or '.join(MEDIA_TYPES)} at its path")
        return Document(self.external_id, self.title, file, media_type, self.metadata)


def inside(folder: Path, name: str) -> Path:
    """The file or folder `name` of `folder`; a `ValueError` when it lies outside, links followed."""
    if not (found := (folder / name).resolve()).is_relative_to(folder.resolve()):
        raise ValueError(f"{name} is outside its folder")
    return found


def told(error: Exception) -> str:
    """What is wrong with a file, without the values it holds or the folder it lies in."""
    if isinstance(error, OSError) and error.filename:
        return f"{Path(error.filename).name}: {error.strerror}"
    if not isinstance(error, ValidationError):
        return str(error)
    said = (
        (".".join(map(str, one["loc"])), one["msg"].replace("at line 1 column", "at column")) for one in error.errors()
    )
    return "; ".join(f"{field}: {message}" if field else message for field, message in said)


def jsonl(path: Path) -> Iterator[Record]:
    """The records of a UTF-8 file of JSON lines, in its order, blank ones skipped; a line that is none, or a second
    document of one external id, is a `ValueError` with its number and without the values it holds."""

    def wrong(number: int, said: str) -> ValueError:
        return ValueError(f"{path.name}, line {number}: {said}")

    def read(numbered: tuple[int, bytes]) -> Record | None:
        number, line = numbered
        line = line.removeprefix(b"\xef\xbb\xbf") if number == 1 else line
        if not line.strip():
            return None
        try:
            return _Line.model_validate_json(line).record(path.parent)
        except ValueError as error:
            raise wrong(number, told(error)) from None

    seen = set[str]()
    # The file is decoded a line at a time, so that a line of another encoding is named too; and several lines at once,
    # since in a folder mounted from the host the look-up of one record's file takes about 10 ms
    with path.open("rb") as file, ThreadPoolExecutor(8) as pool:
        for number, record in enumerate(pool.map(read, enumerate(file, 1), buffersize=32), 1):
            if record is None:
                continue
            if isinstance(record, Document):
                if record.external_id in seen:
                    raise wrong(number, "a second document of its external_id")
                seen.add(record.external_id)
            yield record


def directory(path: Path) -> Iterator[Document]:
    """Its `.txt` and `.md` files, at any depth, in path order: the path below `path` as external id, the file name
    without its suffix as title."""
    for file in sorted(path.rglob("*")):
        if (media_type := MEDIA_TYPES.get(file.suffix.lower())) and file.is_file():
            yield Document(file.relative_to(path).as_posix(), file.stem, file, media_type)


def titles(path: Path) -> list[str]:
    """The article titles of a UTF-8 file, one a line, blank ones skipped."""
    return [line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]


def _asked(response: httpx.Response) -> float:
    """The seconds a 429 asks to wait (`Retry-After`, in seconds), at least `DELAY`, so that the waits of a title stay
    bounded in number too; infinite when it names none."""
    try:
        return max(float(response.headers["Retry-After"]), DELAY)
    except KeyError, ValueError:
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
            return Document(page["title"], page["title"], page["extract"].encode(), "text/plain")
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
    fields = {"external_id": document.external_id, "title": document.title, "submission_id": submission}
    if document.metadata is not None:
        fields["metadata"] = json.dumps(document.metadata, ensure_ascii=False)
    content = document.content.read_bytes() if isinstance(document.content, Path) else document.content
    files = {"file": ("source", content, document.media_type)}
    return _call(api, "POST", f"/v1/corpora/{corpus_id}/documents", data=fields, files=files, headers=chain)


def seal(api: httpx.Client, corpus_id: str, chain: dict[str, str] | None = None) -> list[int]:
    """The corpus sealed until nothing is pending: the numbers of the batches sealed."""
    sealed = []
    while batch := _call(api, "POST", f"/v1/corpora/{corpus_id}/batches:seal", headers=chain):
        sealed.append(batch["batch_seq"])
    return sealed


def listed(api: httpx.Client, corpus_id: str) -> Iterator[dict[str, Any]]:
    """Every document of the corpus, those deleted included, as its list gives them, the newest first."""
    params: dict[str, Any] = {"limit": 500}
    while True:
        page = _call(api, "GET", f"/v1/corpora/{corpus_id}/documents", params=params)
        yield from page["items"]
        if not page["next_cursor"]:
            return
        params["cursor"] = page["next_cursor"]


def retire(api: httpx.Client, corpus_id: str, external_ids: list[str], given: Collection[str]) -> list[str]:
    """The documents of `external_ids` deleted: for one that is already, or that is a duplicate and has no chunk,
    nothing changes. The next seal retires their chunks (02 §7.4). Returns the duplicates that stay, of those `given`
    and in that order, for the caller to register again: the corpus may have held their text only through a deleted one
    (ING-2), and a duplicate names the original it had when it was registered, not the one it has now. A `ValueError`
    before any is deleted: for an id that the corpus never held and is not `given`, which a registration refused is,
    and for a duplicate of one of them that stays and is not `given`, whose text would be lost."""
    held = {one["external_id"]: one for one in listed(api, corpus_id)}
    if unknown := [name for name in external_ids if name not in held and name not in given]:
        raise ValueError(f"the corpus never held {unknown!r}, which the source retires")
    external_ids = [name for name in external_ids if name in held]
    going = {held[name]["document_id"] for name in external_ids}
    copies = [k for k, one in held.items() if one["state"] == "duplicate" and one["document_id"] not in going]
    if lost := [name for name in copies if held[name]["duplicate_of"] in going and name not in given]:
        raise ValueError(f"{lost!r} share the text of a document that the source retires, and the source lacks them")
    for name in external_ids:
        if held[name]["state"] != "duplicate":
            _call(api, "DELETE", f"/v1/corpora/{corpus_id}/documents/{held[name]['document_id']}")
    return [name for name in given if name in copies]


def load(
    api: httpx.Client,
    corpus_id: str,
    label: str,
    records: Iterable[Record],
    sleep: Sleep = time.sleep,
) -> tuple[dict[str, int], list[int]]:
    """Registers the documents of `records` under a new submission labelled `label` and waits until none of them is
    `registered` or `processing`, one an earlier run registered included; then seals the corpus until nothing is
    pending. What the records retire, wherever they stand, is deleted after that, and the corpus sealed again. Returns
    the documents by state, those retired as `deleted`, and the numbers of the batches sealed."""
    corpus = f"/v1/corpora/{corpus_id}"
    submission = _call(api, "POST", f"{corpus}/submissions", json={"label": label})["submission_id"]
    states, copies, retiring = dict[str, str](), dict[str, Document](), list[str]()

    def documents() -> Iterator[Document]:
        for one in records:
            if isinstance(one, Retirement):
                retiring.append(one.external_id)
            else:
                yield one

    def register(given: Iterable[Document]) -> None:
        waiting = dict[str, str]()
        for one in given:
            try:
                answer = _register(api, corpus_id, submission, one)
            except httpx.HTTPStatusError as refused:  # which of them it is, the API does not say
                message = f"document {one.external_id!r}: {refused}"
                raise httpx.HTTPStatusError(message, request=refused.request, response=refused.response) from None
            states[one.external_id] = answer["state"]  # one that is deleted stays so: its content is a repeat
            if answer["state"] in WAITING:
                waiting[one.external_id] = answer["document_id"]
            elif answer["state"] == "duplicate":
                copies[one.external_id] = one
        # ponytail: no bound while a document is not processed (the worker down, its job cancelled); add a deadline
        # when the loader runs unattended
        while waiting:
            print(f"waiting for {len(waiting)} of {len(states)} documents", file=sys.stderr)
            sleep(POLL)
            for name, document in waiting.items():
                states[name] = _call(api, "GET", f"{corpus}/documents/{document}")["state"]
            waiting = {name: document for name, document in waiting.items() if states[name] in WAITING}

    register(documents())
    sealed = seal(api, corpus_id)
    if retiring:
        left = retire(api, corpus_id, retiring, copies)
        states |= dict.fromkeys(retiring, "deleted")
        register(copies[name] for name in left)
        sealed += seal(api, corpus_id)
    return dict(Counter(states.values())), sealed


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
    records: Callable[[str], Iterable[Record]] = lambda _: (),
) -> Callable[[Task], None]:
    """The `ingestion.load_articles` handler (02 §7.7) on the API `api` and the article source at `url`; `ready` is the
    load worker's readiness, which a load that finds the API gone clears; `wait` is its every wait, a 429's included;
    `records` gives those of a demonstration by its name."""

    def load_articles(task: Task) -> None:
        submission, corpus = task.job["input"]["submission_id"], task.job["corpus_id"]
        sleep = functools.partial(wait, task)
        chain = {"X-Correlation-Id": task.job["correlation_id"]}  # its documents and batches are the load's (10 §2)
        if task.job.get("traceparent"):
            chain["traceparent"] = task.job["traceparent"]
        given, retiring = dict[str, Document](), list[str]()

        def settle() -> None:
            # ponytail: no deadline while a document job waits (its route away, say); an operator who wants the corpus
            # free cancels the load (`jobs/{id}:cancel`); a deadline when loads run unattended for long
            while task.conn.execute(UNPROCESSED, (submission,)).fetchall() != [(0,)]:
                sleep(POLL)
            with _own(ready):
                seal(api, corpus, chain)

        if name := task.job["input"].get("demonstration"):
            try:
                for one in records(name):
                    if isinstance(one, Retirement):
                        retiring.append(one.external_id)
                    else:
                        given[one.external_id] = one
            except (OSError, LookupError, ValueError) as error:  # it was sound when the load was asked for
                read = isinstance(error, OSError)  # a disk's own failure may pass
                raise JobFailed("not_found", f"demonstration {name}: {told(error)}", retryable=read) from error
        for number, (ordinal, title, known) in enumerate(task.conn.execute(UNFETCHED, (submission,)).fetchall()):
            task.check()  # before the fetch: a registration is recorded whoever holds the job now
            fetched: Document | Exception
            if known is None:
                fetched = fetch(source, title, sleep, url, first=number == 0)
            else:
                fetched = given.get(known) or LookupError("its source no longer has it")
            document, reason = None, fetched if isinstance(fetched, Exception) else None
            if not isinstance(fetched, Exception):
                try:
                    with _own(ready):
                        document = _register(api, corpus, submission, fetched, chain)["document_id"]
                except httpx.HTTPStatusError as refused:  # a 4xx is the title's own (an empty article); a 5xx retries
                    if not refused.response.is_client_error:
                        raise
                    reason = refused
                except OSError as lost:  # its file, which is read only now
                    reason = LookupError(told(lost))
            task.conn.execute(RECORD, (document, None if reason is None else str(reason), submission, ordinal))
        [(documents, skipped)] = task.conn.execute(COUNTS, (submission,)).fetchall()
        if not documents:  # a machine without a route to the source: a dead job, which an operator retries
            raise JobFailed("not_found", f"no title of submission {submission} holds a document", retryable=False)
        settle()
        if retiring:
            task.check()  # a load that was cancelled meanwhile deletes nothing
            with _own(ready):
                try:
                    left = retire(api, corpus, retiring, given)
                except ValueError as error:
                    raise JobFailed("not_found", str(error), retryable=False) from error
                for copy in left:
                    task.check()
                    _register(api, corpus, submission, given[copy], chain)
            settle()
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
    sources.add_argument("--jsonl", type=Path, help="a UTF-8 file of JSON lines, a document or a retirement each")
    sources.add_argument("--directory", type=Path, help="loads its .txt and .md files")
    sources.add_argument(
        "--titles", type=Path, help=f"a UTF-8 file of article titles, one a line, fetched from {SOURCE}"
    )
    parser.add_argument("--user-agent", default=USER_AGENT, help="sent to the article source; name a contact there")
    parser.add_argument("--source", default=SOURCE, help="the article source's API (default: %(default)s)")
    args = parser.parse_args()
    if args.directory and not args.directory.is_dir():
        parser.error(f"no directory {args.directory}")
    if args.jsonl and not args.jsonl.is_file():  # before the load opens a submission for it
        parser.error(f"no file {args.jsonl}")
    if not (token := os.environ.get("IG_API_TOKEN", "").strip()):
        parser.error("IG_API_TOKEN is not set: the proxy's token of a role that registers and seals")
    given = (args.jsonl or args.directory or args.titles).resolve()
    try:
        with (
            httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=60) as api,
            httpx.Client(headers={"User-Agent": args.user_agent}, timeout=60) as source,
        ):
            records: Iterator[Record]
            if args.jsonl:
                records = jsonl(args.jsonl)
            elif args.directory:
                records = directory(args.directory)
            else:
                records = articles(source, titles(args.titles), url=args.source)
            states, sealed = load(api, args.corpus_id, given.name or given.anchor, records)
    except (httpx.HTTPError, OSError, ValueError) as error:  # the last: a line that is no record, a retirement of none
        sys.exit(str(error))
    print(json.dumps({"corpus_id": args.corpus_id, "documents": states, "sealed_batches": sealed}))


if __name__ == "__main__":
    main()
