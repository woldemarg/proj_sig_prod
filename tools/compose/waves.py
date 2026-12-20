"""A corpus loaded in waves on the Compose project, run on the host (S1.5b, `docs/plans/scale-mechanisms.md`; S2.3,
`docs/plans/adaptive-centring.md`):

    IG_API_TOKEN=<operator's token> uv run python tools/compose/waves.py <API URL> <corpus_id> <directory>... <out> \
        [--waves 4] [--retire <titles.json> --after <n>]

One directory's text files, in path order, are cut into `--waves` contiguous parts; several directories are one wave
each, in the order given. Each wave is loaded as `ig_ingestion.loader` loads a directory (one submission, then sealed
until nothing is pending). The load then waits until the corpus's newest epoch covers its newest sealed batch and the
run on that epoch is served. Only then does the next wave start, so the coalescing of runs (PL-106) skips no wave's
epoch. After each wave it reads, as an operator, the corpus's status, the served run's health report and the map's
top level, and writes them to `<out>/wave-<n>.json`. With `--retire`, a JSON list of document titles, the documents
of those titles are deleted after wave `--after` and sealed as a batch of retirements only, which is waited for and
read in the same way into `<out>/retirement.json`. A run not served within the deadline stops the load; a re-run
resumes at the first step without its file.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from ig_ingestion import loader

POLL, POLLS = 10.0, 360  # seconds between two reads of the epochs; the reads a wave waits at most (an hour)


def parts(documents: list[Any], waves: int) -> list[list[Any]]:
    """`documents` cut into `waves` contiguous parts, as even as they divide."""
    return [documents[len(documents) * n // waves : len(documents) * (n + 1) // waves] for n in range(waves)]


def waves_of(directories: list[Path], count: int) -> list[list[loader.Document]]:
    """One directory cut into `count` waves, or several directories a wave each."""
    if len(directories) == 1:
        return parts(list(loader.directory(directories[0])), count)
    return [list(loader.directory(directory)) for directory in directories]


def read(api: httpx.Client, path: str, **params: Any) -> Any:
    return api.get(path, params=params).raise_for_status().json()


def served(api: httpx.Client, corpus: str) -> dict[str, Any] | None:
    """The newest epoch, once it covers the newest sealed batch and its run has succeeded and is served."""
    newest = read(api, f"/v1/corpora/{corpus}/status")["newest_batch_seq"]
    items = read(api, f"/v1/corpora/{corpus}/status/epochs", limit=1)["items"]
    epoch: dict[str, Any] | None = items[0] if items else None
    if epoch is None or epoch["through_batch_seq"] != newest or not (run := epoch["run"]):
        return None
    return epoch if run["status"] == "succeeded" and run["served"] else None


def titled(api: httpx.Client, corpus: str, titles: list[str]) -> list[str]:
    """The ids of the documents of `titles`, in their order, read from the corpus's list; a title held by no document
    or by several stops before anything is deleted."""
    held: dict[str, list[str]] = {}
    params: dict[str, Any] = {"limit": 500}
    while True:
        page = read(api, f"/v1/corpora/{corpus}/documents", **params)
        for item in page["items"]:
            held.setdefault(item["title"], []).append(item["document_id"])
        if not (cursor := page["next_cursor"]):
            break
        params["cursor"] = cursor
    if wrong := [title for title in titles if len(held.get(title, [])) != 1]:
        raise SystemExit(f"no single document for the titles {wrong!r}")
    return [held[title][0] for title in titles]


def retired(api: httpx.Client, corpus: str, titles: list[str]) -> tuple[dict[str, int], list[int]]:
    """The documents of `titles` deleted, then the corpus sealed: their chunks retire as one batch (02 §7.4)."""
    for document in titled(api, corpus, titles):
        api.delete(f"/v1/corpora/{corpus}/documents/{document}").raise_for_status()
    return {"deleted": len(titles)}, loader.seal(api, corpus)


def settled(api: httpx.Client, corpus: str, path: Path, found: dict[str, Any], sleep: loader.Sleep, polls: int) -> None:
    """A step's run waited for until it is served (`served`), then read with the step's `found` into `path`."""
    step = path.stem.replace("-", " ")
    for _ in range(polls):
        if epoch := served(api, corpus):
            break
        sleep(POLL)
    else:
        raise SystemExit(f"{step}: no served run on the newest sealed batch after {polls} reads")
    found |= {"epoch": epoch, "status": read(api, f"/v1/corpora/{corpus}/status")}
    found |= {"health": read(api, f"/v1/corpora/{corpus}/health-report", run_id=epoch["run"]["run_id"])}
    found |= {"map": read(api, f"/v1/corpora/{corpus}/map")}
    path.write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(f"{step}: {sum(found['documents'].values())} documents, epoch {epoch['epoch']} served", file=sys.stderr)


def load(
    api: httpx.Client,
    corpus: str,
    waves: list[list[loader.Document]],
    out: Path,
    sleep: loader.Sleep = time.sleep,
    polls: int = POLLS,
    retire: tuple[int, list[str]] | None = None,
) -> None:
    """Each wave loaded and settled (`settled`) into `<out>/wave-<n>.json`; with `retire`, `(n, titles)`, the
    documents of `titles` retired after wave `n` and settled into `<out>/retirement.json`. A step whose file exists was
    read before a stop and is not taken again."""
    for n, part in enumerate(waves, 1):
        if not (path := out / f"wave-{n}.json").exists():
            states, sealed = loader.load(api, corpus, f"wave {n} of {len(waves)}", part, sleep)
            settled(api, corpus, path, {"wave": n, "documents": states, "sealed": sealed}, sleep, polls)
        if retire and retire[0] == n and not (path := out / "retirement.json").exists():
            states, sealed = retired(api, corpus, retire[1])
            settled(api, corpus, path, {"after": n, "documents": states, "sealed": sealed}, sleep, polls)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("api", help="the API's base URL: the edge proxy's")
    parser.add_argument("corpus_id")
    parser.add_argument("directory", type=Path, nargs="+", help="one directory cut into waves, or a directory a wave")
    parser.add_argument("out", type=Path)
    parser.add_argument("--waves", type=int, default=4, help="one directory's waves")
    parser.add_argument("--retire", type=Path, help="a JSON list of the titles of the documents to retire")
    parser.add_argument("--after", type=int, help="the wave after which they retire")
    args = parser.parse_args()
    if (args.retire is None) != (args.after is None):
        parser.error("--retire and --after go together")
    if not (token := os.environ.get("IG_API_TOKEN", "").strip()):
        parser.error("IG_API_TOKEN is not set: the proxy's token of an operator")
    args.out.mkdir(parents=True, exist_ok=True)
    waves = waves_of(args.directory, args.waves)
    if args.after is not None and not 1 <= args.after <= len(waves):
        parser.error(f"--after names no wave of the {len(waves)}")
    retire = None if args.retire is None else (args.after, json.loads(args.retire.read_text(encoding="utf-8")))
    with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=60) as api:
        load(api, args.corpus_id, waves, args.out, retire=retire)


if __name__ == "__main__":
    main()
