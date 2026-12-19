"""A corpus loaded in waves on the Compose project, run on the host (S1.5b, `docs/plans/scale-mechanisms.md`):

    IG_API_TOKEN=<operator's token> uv run python tools/compose/waves.py <API URL> <corpus_id> <directory> <out> \
        [--waves 4]

The directory's text files, in path order, are cut into `--waves` contiguous parts. Each part is loaded as
`ig_ingestion.loader` loads a directory (one submission, then sealed until nothing is pending). The load then waits
until the corpus's newest epoch covers its newest sealed batch and the run on that epoch is served. Only then does
the next part start, so the coalescing of runs (PL-106) skips no wave's epoch. After each wave it reads, as an
operator, the corpus's status, the served run's health report and the map's top level, and writes them to
`<out>/wave-<n>.json`. A run not served within the deadline stops the load; a re-run resumes at the first wave
without its file.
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


def load(
    api: httpx.Client,
    corpus: str,
    documents: list[loader.Document],
    waves: int,
    out: Path,
    sleep: loader.Sleep = time.sleep,
    polls: int = POLLS,
) -> None:
    """Each wave loaded, then waited for until its run is served (`served`), then read into `<out>/wave-<n>.json`; a
    wave whose file exists was read before a stop and is not loaded again."""
    for n, part in enumerate(parts(documents, waves), 1):
        if (path := out / f"wave-{n}.json").exists():
            continue
        states, sealed = loader.load(api, corpus, f"wave {n} of {waves}", part, sleep)
        for _ in range(polls):
            if epoch := served(api, corpus):
                break
            sleep(POLL)
        else:
            raise SystemExit(f"wave {n}: no served run on the newest sealed batch after {polls} reads")
        found = {"wave": n, "documents": states, "sealed": sealed, "epoch": epoch}
        found |= {"status": read(api, f"/v1/corpora/{corpus}/status")}
        found |= {"health": read(api, f"/v1/corpora/{corpus}/health-report", run_id=epoch["run"]["run_id"])}
        found |= {"map": read(api, f"/v1/corpora/{corpus}/map")}
        path.write_text(json.dumps(found, indent=1), encoding="utf-8")
        print(f"wave {n}: {sum(states.values())} documents, epoch {epoch['epoch']} served", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("api", help="the API's base URL: the edge proxy's")
    parser.add_argument("corpus_id")
    parser.add_argument("directory", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--waves", type=int, default=4)
    args = parser.parse_args()
    if not (token := os.environ.get("IG_API_TOKEN", "").strip()):
        parser.error("IG_API_TOKEN is not set: the proxy's token of an operator")
    args.out.mkdir(parents=True, exist_ok=True)
    documents = list(loader.directory(args.directory))
    with httpx.Client(base_url=args.api, headers={"Authorization": f"Bearer {token}"}, timeout=60) as api:
        load(api, args.corpus_id, documents, args.waves, args.out)


if __name__ == "__main__":
    main()
