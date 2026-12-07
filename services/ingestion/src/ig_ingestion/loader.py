"""The corpus loader (02 §6.5): a directory of text files, or a list of article titles fetched as the prototype fetches
them, registered as uploads through the ingestion API under one submission; once none of those documents is waiting
for the worker, the corpus is sealed until nothing is pending.

    IG_API_TOKEN=<token> python -m ig_ingestion.loader <API URL> <corpus_id> (--directory DIR | --titles FILE)

It holds no state: run again on an unchanged source, it registers nothing new (ING-1), and it finishes what a stopped
run left. It calls the API through the edge proxy (11 §6) with the proxy's token of a role that registers and seals,
`operator` or `admin`, and sends no identity header.
"""

import argparse
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

import httpx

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
POLL, WAITING = 2.0, {"registered", "processing"}  # seconds between two reads of the documents still waiting
MEDIA_TYPES = {".txt": "text/plain", ".md": "text/markdown"}
Document = tuple[str, str, bytes, str]  # external id, title, content, media type


def directory(path: Path) -> Iterator[Document]:
    """Its `.txt` and `.md` files, at any depth, in path order: the path below `path` as external id, the file name
    without its suffix as title."""
    for file in sorted(path.rglob("*")):
        if (media_type := MEDIA_TYPES.get(file.suffix.lower())) and file.is_file():
            yield file.relative_to(path).as_posix(), file.stem, file.read_bytes(), media_type


def articles(
    source: httpx.Client, titles: Iterable[str], sleep: Callable[[float], None] = time.sleep
) -> Iterator[Document]:
    """Each title's article as plain text, under the title the source gives it (after redirects); `source` sends the
    user agent. Every request but the first waits `DELAY` seconds, doubled at each retry. A title whose `RETRIES` tries
    all fail (an error, no article under the title, a disambiguation page) is reported with its last failure and
    skipped."""
    first = True
    for title in titles:
        for attempt in range(RETRIES):
            if not first:
                sleep(DELAY * 2**attempt)
            first = False
            try:
                response = source.get(SOURCE, params=QUERY | {"titles": title})
                [page] = response.raise_for_status().json()["query"]["pages"]
                if "extract" not in page or "pageprops" in page:
                    raise LookupError("a disambiguation page" if "pageprops" in page else "no article under this title")
            except (httpx.HTTPError, ValueError, LookupError) as error:
                failure = error
            else:
                yield page["title"], page["title"], page["extract"].encode(), "text/plain"
                break
        else:
            print(f"skipped {title!r}: {failure!r}", file=sys.stderr)


def _call(api: httpx.Client, method: str, path: str, **request: Any) -> Any:
    """The ingestion API's JSON answer, or None for 204; an error answer raises `httpx.HTTPStatusError` with it."""
    response = api.request(method, path, **request)
    if response.is_error:
        message = f"{method} {path}: {response.status_code} {response.text}"
        raise httpx.HTTPStatusError(message, request=response.request, response=response)
    return response.json() if response.content else None


def load(
    api: httpx.Client,
    corpus_id: str,
    label: str,
    documents: Iterable[Document],
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[dict[str, int], list[int]]:
    """Registers `documents` under a new submission labelled `label` and waits until none of them is `registered` or
    `processing`, one an earlier run registered included; then seals the corpus until nothing is pending. Returns the
    documents by state and the numbers of the batches sealed."""
    corpus = f"/v1/corpora/{corpus_id}"
    submission = _call(api, "POST", f"{corpus}/submissions", json={"label": label})["submission_id"]
    states = {}
    for external_id, title, content, media_type in documents:
        fields = {"external_id": external_id, "title": title, "submission_id": submission}
        answer = _call(api, "POST", f"{corpus}/documents", data=fields, files={"file": ("source", content, media_type)})
        states[answer["document_id"]] = answer["state"]
    # ponytail: no bound while a document is not processed (the worker down, its job cancelled); add a deadline when
    # the loader runs unattended
    while waiting := [document for document, state in states.items() if state in WAITING]:
        print(f"waiting for {len(waiting)} of {len(states)} documents", file=sys.stderr)
        sleep(POLL)
        for document in waiting:
            states[document] = _call(api, "GET", f"{corpus}/documents/{document}")["state"]
    sealed = []
    while batch := _call(api, "POST", f"{corpus}/batches:seal"):
        sealed.append(batch["batch_seq"])
    return dict(Counter(states.values())), sealed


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
                documents = articles(source, [line.strip() for line in lines if line.strip()])
            states, sealed = load(api, args.corpus_id, given.name or given.anchor, documents)
    except (httpx.HTTPError, OSError) as error:
        sys.exit(str(error))
    print(json.dumps({"corpus_id": args.corpus_id, "documents": states, "sealed_batches": sealed}))


if __name__ == "__main__":
    main()
