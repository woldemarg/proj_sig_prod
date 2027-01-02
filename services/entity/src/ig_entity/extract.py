"""`entity.extract` (03 §7.2, PL-28): the mentions of a sealed batch's texts, extracted once per text and profile.

1. The batch's distinct added texts that have neither a mention row nor a failure row under the job's extractor
   profile. A failure is final: a failed text counts as failed in every later batch and is not tried again, so its
   rows never change once a batch that holds it is extracted, whenever the batch is resolved (PL-28).
2. The profile's one model (`models.default`; routing arrives with a second model), texts in order of length, in
   portions of the worker's batch size.
3. Per text, the best-scored span per canonical form, with its offsets (the prototype's `extract`). A profile may have
   the model read a Cyrillic text with a space for each quotation mark (`mask_quotes`); the offsets are the text's own.
4. Each portion's rows are inserted `ON CONFLICT DO NOTHING` in a statement of their own, after a check of the lease:
   a repeated or concurrent job of the batch stores each text once and extracts only what is missing.
5. A portion that makes the model fail is tried text by text; a text that still fails gets a failure row, and the job
   goes on. The job fails with `content_rejected` when the failed texts exceed `failure_ratio` of a batch of at least
   `FLOOR` distinct texts, those extracted before included, or, in a smaller batch, when every text failed. A text
   without spans gets a row with none. A fault of the device is no text's failure: the job is retried; a remote
   server away gives it back unspent.

A worker holds the one model its settings name, loaded at start-up once the device has the extractor's share free;
it loads no other, and gives the allocator's cache back after every job (03 §9). A batch whose texts all have
rows completes on any worker; one with a text to extract fails with `profile_mismatch` on a worker whose model does
not match the profile's models, routing and library. A batch that is missing or not sealed fails with `not_found`
(03 §8). The `stub` model marks every run of capitalised words, with the profile's first label and a fixed score. A
real model is read from the local cache, offline, with the `model` extra installed, or served by a remote GLiNER
server (`Remote`, PL-120), which needs neither the extra nor the files.
"""

import contextlib
import importlib
import importlib.metadata
import json
import logging
import os
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import psycopg
from ig_common.forms import CYRILLIC, QUOTES, canon
from ig_common.worker import JobFailed, Released, Task
from psycopg.types.json import Jsonb

JOB, EXTRACTED = "entity.extract", "entity.batch.extracted.v1"
FLOOR = 20  # the guard's floor: a smaller batch fails only when every text failed
FREE = 7 * 2**29  # 3.5 GiB: the extractor's share of one 8 GB card beside the embeddings server (11 §8)
DEVICE = {"MemoryError", "OutOfMemoryError", "AcceleratorError", "Released"}  # no text's fault: a retry, or unspent
# ponytail: device faults known by class name; any other fault fails the texts it met for good
# A remote server's refusals that say nothing about a text: its proxy's while it is down or starting, a key replaced or
# revoked (PL-210), a rate passed. Not 403: a filter before the server gives it to one text while the readiness answers,
# and that text's job would go back and be claimed again without end
UNAVAILABLE = {401, 429, 502, 503, 504}
log = logging.getLogger(__name__)
Entity = dict[str, Any]  # a model's span: text, label, score, start, end
Labels = list[str] | dict[str, str]  # the labels, or each with the text the model reads for it (03 §3.1)
Predict = Callable[[list[str], Labels, float], list[list[Entity]]]  # texts, labels, threshold -> spans per text
Models = dict[str, Predict]  # by the `key` of the profile configuration they serve
CAPITALISED = re.compile(r"\b[A-Z]\w*(?:[ \t]+[A-Z]\w*)*")
OPENS = re.compile(r'[«„]|["“](?=[«»„“”"]*\w)')  # " and “ close as well: they open where a word begins right after
TOKEN = re.compile(r"\w+(?:[-_]\w+)*|\S")  # the model library's word splitter: what `max_tokens` counts

CONFIG = "SELECT config FROM pipeline_api.profiles_v1 WHERE profile_id = %s"
SEALED = """
SELECT batch_id FROM ingestion_api.batches_v1 WHERE (corpus_id, batch_seq, state) = (%(corpus)s, %(seq)s, 'sealed')
"""
TEXTS = """
SELECT t.text_hash, CASE WHEN m.text_hash IS NULL THEN t.text END, m.text_hash IS NOT NULL, f.text_hash IS NOT NULL
FROM (SELECT DISTINCT c.text_hash, c.text FROM ingestion_api.batch_chunks_v1 b
      JOIN ingestion_api.chunks_v1 c USING (corpus_id, chunk_id)
      WHERE b.corpus_id = %(corpus)s AND b.batch_seq = %(seq)s AND b.op = 'add') t
LEFT JOIN entity.mentions m ON (m.text_hash, m.extractor_profile) = (t.text_hash, %(profile)s)
LEFT JOIN entity.extraction_failures f ON (f.text_hash, f.extractor_profile) = (t.text_hash, %(profile)s)
"""
INSERT = """
INSERT INTO entity.mentions (text_hash, extractor_profile, spans, truncated)
SELECT text_hash, %(profile)s, spans, truncated
FROM unnest(%(hashes)s::text[], %(spans)s::jsonb[], %(truncated)s::boolean[]) AS u (text_hash, spans, truncated)
ON CONFLICT DO NOTHING
"""
FAILED = """
INSERT INTO entity.extraction_failures (text_hash, extractor_profile, error)
SELECT text_hash, %(profile)s, jsonb_build_object('code', 'content_rejected', 'message', message)
FROM unnest(%(hashes)s::text[], %(messages)s::text[]) AS u (text_hash, message)
ON CONFLICT DO NOTHING
"""


def stub(texts: list[str], labels: Labels, threshold: float) -> list[list[Entity]]:
    """The built-in model of `dev` and `ci` (PL-28): every run of capitalised words, one label, a fixed score."""
    first = next(iter(labels))
    return [
        [{"text": m.group(), "label": first, "score": 1.0, "start": m.start(), "end": m.end()} for m in found]
        for found in (CAPITALISED.finditer(text) for text in texts)
    ]


def key(config: dict[str, Any]) -> str:
    """What a worker's model must match in an extractor profile's configuration: its models, routing and library."""
    return json.dumps([config["models"], config["routing"], config.get("library")], sort_keys=True)


def prompts(config: dict[str, Any]) -> Labels:
    """The profile's labels as the model takes them: as they are, or mapped to their descriptions when it has any."""
    given = config.get("descriptions")
    return {label: given.get(label, label) for label in config["labels"]} if given else config["labels"]


def shown(text: str, config: dict[str, Any]) -> str:
    """The text as the profile has the model read it: under `mask_quotes`, one with a Cyrillic letter has a space for
    each quotation mark, so that every offset stays."""
    return QUOTES.sub(" ", text) if config.get("mask_quotes") and CYRILLIC.search(text) else text


def entities(predict: Predict, texts: list[str], config: dict[str, Any]) -> list[list[Entity]]:
    """The model's spans of each text under the profile, each as the text itself has it, however it was `shown`."""
    read = [shown(text, config) for text in texts]
    found = predict(read, prompts(config), config["threshold"])
    return [
        spans if seen == text else [_written(text, entity) for entity in spans]
        for text, seen, spans in zip(texts, read, found, strict=True)
    ]


def _written(text: str, entity: Entity) -> Entity:
    """A span found in the text as `shown`, as the text has it: with the marks right beside it that make pairs with
    those inside, since a model that reads a space there leaves them out."""
    start, end = entity["start"], entity["end"]
    before = after = 0  # the marks inside whose pair is before the span, and after it
    for mark in QUOTES.finditer(text, start, end):
        if OPENS.match(text, mark.start()):
            after += 1
        elif after:
            after -= 1
        else:
            before += 1
    while before and QUOTES.match(text[start - 1 : start]):
        start, before = start - 1, before - 1
    while after and QUOTES.match(text, end):
        end, after = end + 1, after - 1
    return entity | {"text": text[start:end], "start": start, "end": end}


def load(config: dict[str, Any], device: str, batch_size: int) -> Predict:
    """The model an extractor profile's `models.default` names, from the local cache only: `stub`, or a model of the
    library the profile pins, at the pinned revisions of the model and of the encoder the library reads beside it (a
    label encoder, `labels_encoder`, or the model's own, `encoder`), with the profile's window, read only when a card
    has the extractor's share free."""
    model, library = config["models"]["default"], config.get("library")
    if model["name"] == "stub":
        return stub
    versions = [d.version for d in importlib.metadata.distributions(name=library["name"])] if library else []
    if library is None or library["version"] not in versions:
        raise RuntimeError(f"the profile pins {library}; the model extra installs {versions or 'none'}")
    os.environ["HF_HUB_OFFLINE"] = "1"  # never a download (03 §7.2)
    for part in ("labels_encoder", "encoder"):  # the library reads it at the cache's `main`, never at a revision
        if encoder := model.get(part):
            hub = importlib.import_module("huggingface_hub")
            if Path(hub.snapshot_download(encoder["name"], local_files_only=True)).name != encoder["revision"]:
                raise RuntimeError(f"the cache's `main` of {encoder['name']}, the {part}, is not the pinned revision")
    if device.startswith("cuda") and (free := importlib.import_module("torch").cuda.mem_get_info(device)[0]) < FREE:
        raise RuntimeError(f"{free // 2**20} MiB of {device}'s memory free, {FREE // 2**20} MiB needed (11 §8)")
    gliner = importlib.import_module(library["name"]).GLiNER.from_pretrained(
        model["name"], revision=model["revision"], local_files_only=True, map_location=device
    )
    if gliner.config.max_len != config.get("max_tokens"):  # what `truncated` counts against
        raise RuntimeError(
            f"the model reads {gliner.config.max_len} words; the profile says {config.get('max_tokens')}"
        )

    def predict(texts: list[str], labels: Labels, threshold: float) -> list[list[Entity]]:
        found: list[list[Entity]] = gliner.inference(texts, labels, threshold=threshold, batch_size=batch_size)
        return found

    return predict


class Remote:
    """The model an extractor profile's `models.default` names, served by the GLiNER server (`gliner.serve`) whose route
    is `url`: the server's readiness must name that model, at the revision the profile pins, which no answer of the
    server shows. A text is a request, `{text, labels, threshold}` to `{entities}`, `in_flight` at a time, which the
    server batches with the library's defaults, as `load`'s model reads them. It is also the extract worker's readiness
    (`ready`), as the embeddings route is ingestion's (02 §7.2): a job that finds the server out of reach (no answer,
    or a status of `UNAVAILABLE`, a refused key's among them) goes back to the queue unspent (`Released`), and no job is
    claimed until the server answers again; any other refusal is the text's. Every request carries `key`, when there
    is one, as its bearer token; a server that checks no caller has its route for a key: neither reaches a log or an
    error."""

    def __init__(
        self,
        config: dict[str, Any],
        url: str,
        in_flight: int,
        transport: httpx.BaseTransport | None = None,
        key: str = "",
    ) -> None:
        for name in ("httpx", "httpcore"):  # their request and connection logs name the route
            logging.getLogger(name).setLevel(logging.WARNING)
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        self.client = httpx.Client(timeout=httpx.Timeout(60.0, connect=10.0), transport=transport, headers=headers)
        self.url, self.in_flight, self.model, self.up = url, in_flight, config["models"]["default"]["name"], True
        if (served := self._served()) != self.model:
            raise RuntimeError(f"the remote extractor serves {served}; the profile names {self.model}")

    def __call__(self, texts: list[str], labels: Labels, threshold: float) -> list[list[Entity]]:
        with ThreadPoolExecutor(self.in_flight) as pool:
            return list(pool.map(lambda text: self._one(text, labels, threshold), texts))

    def ready(self) -> bool:
        """Whether the worker may claim: once a job found the server away, until its readiness names the model."""
        if not self.up:
            with contextlib.suppress(Released, httpx.HTTPError, ValueError):
                self.up = self._served() == self.model
        # ponytail: a text whose request outlasts the read time-out gives its job back each time, as a document's
        # does (02 §7.2); a cap on a job's releases once that is seen
        return self.up

    def _served(self) -> Any:
        return self._send("GET", f"{self.url}/v1/ready").json().get("model")

    def _one(self, text: str, labels: Labels, threshold: float) -> list[Entity]:
        answer = self._send("POST", self.url, json={"text": text, "labels": labels, "threshold": threshold})
        found: list[Entity] = answer.json()["entities"]
        return found

    def _send(self, method: str, url: str, **request: Any) -> httpx.Response:
        """The server's answer; `Released` when there is none, and an error without the route for any other refusal
        (`raise_for_status` and httpx's own messages name it, so no error is chained)."""
        try:
            answer = self.client.request(method, url, **request)
        except httpx.TransportError as error:
            self.up = False
            raise Released(type(error).__name__) from None
        if answer.status_code in UNAVAILABLE:
            if self.up:  # once, not for each request in flight or each look at the readiness
                log.warning("the remote extractor answers HTTP %s; no claim until it is ready", answer.status_code)
            self.up = False
            raise Released(f"HTTP {answer.status_code}")
        if answer.is_error:
            raise httpx.HTTPStatusError(f"HTTP {answer.status_code}", request=answer.request, response=answer)
        return answer


def release() -> None:
    """The allocator's cache given back to the device, where a real model's library is loaded: so that the embeddings
    server never meets a card held by this process's idle cache (11 §8)."""
    if (torch := sys.modules.get("torch")) is not None:
        torch.cuda.empty_cache()


def best_spans(entities: list[Entity]) -> list[dict[str, Any]]:
    """The best-scored span per canonical form, in order of first appearance (the prototype's `extract`)."""
    best: dict[str, dict[str, Any]] = {}
    for e in entities:
        form = canon(e["text"])
        if form and (form not in best or e["score"] > best[form]["score"]):
            best[form] = {
                "surface": e["text"],
                "label": e["label"],
                "score": round(float(e["score"]), 4),
                "start": e["start"],
                "end": e["end"],
            }
    return list(best.values())


def handler(models: Models, batch_size: int) -> Callable[[Task], None]:
    """The `entity.extract` handler of a worker that holds `models`, `batch_size` texts a portion."""

    def extract(task: Task) -> None:
        job, conn = task.job, task.conn
        params = {"corpus": job["corpus_id"], "seq": job["input"]["batch_seq"], "profile": job["profile_id"]}
        if [str(b) for (b,) in conn.execute(SEALED, params)] != [job["input"]["batch_id"]]:
            raise JobFailed("not_found", f"batch {params['seq']} of corpus {params['corpus']} is not sealed", False)
        [(config,)] = conn.execute(CONFIG, (job["profile_id"],)).fetchall()
        texts = conn.execute(TEXTS, params).fetchall()
        todo = sorted(((len(text), h, text) for h, text, cached, gone in texts if not (cached or gone)))
        given_up = sum(gone and not cached for _, _, cached, gone in texts)
        stored = failed = 0
        if todo:
            predict = models.get(key(config))
            if predict is None:
                name = config["models"]["default"]["name"]
                raise JobFailed("profile_mismatch", f"this worker's model does not serve the profile of {name}", False)
            for start in range(0, len(todo), batch_size):
                portion = todo[start : start + batch_size]
                done, errors = _predict(predict, [text for _, _, text in portion], config)
                task.check()
                stored += _store(conn, params, config, portion, done)
                bad = [(h, error) for (_, h, _), error in zip(portion, errors, strict=True) if error]
                if bad:
                    conn.execute(FAILED, params | {"hashes": [h for h, _ in bad], "messages": [e for _, e in bad]})
                failed += len(bad)
        rejected, n = failed + given_up, len(texts)
        if rejected and (rejected == n if n < FLOOR else rejected > config["failure_ratio"] * n):
            raise JobFailed("content_rejected", f"{rejected} of the batch's {n} texts failed extraction", False)
        result = {
            "batch_id": job["input"]["batch_id"],
            "batch_seq": params["seq"],
            "texts_extracted": stored,
            "texts_cached": sum(cached for _, _, cached, _ in texts),
            "items_failed": rejected,
            "extractor_profile": job["profile_id"],
        }
        with task.finish([(EXTRACTED, f"batch:{params['seq']}", result)]):
            pass

    def released(task: Task) -> None:
        try:
            extract(task)
        finally:
            release()  # after every job, a failed one too (03 §9)

    return released


def _predict(predict: Predict, texts: list[str], config: dict[str, Any]) -> tuple[list[list[Entity] | None], list[str]]:
    """The spans of each text, or None and the error's class name for a text that makes the model fail; a failing
    portion is tried again text by text."""
    try:
        return list(entities(predict, texts, config)), [""] * len(texts)
    except Exception as error:  # noqa: BLE001 - which text fails is found below; the error names its class, never the text
        if type(error).__name__ in DEVICE:
            raise
        if len(texts) == 1:
            return [None], [type(error).__name__]
    singles = [_predict(predict, [text], config) for text in texts]
    return [d for done, _ in singles for d in done], [e for _, errors in singles for e in errors]


def _store(
    conn: psycopg.Connection,
    params: dict[str, Any],
    config: dict[str, Any],
    portion: list[tuple[int, str, str]],
    done: list[list[Entity] | None],
) -> int:
    """The mention rows of a portion's extracted texts; how many were new."""
    window = config.get("max_tokens")
    rows = [(h, text, spans) for (_, h, text), spans in zip(portion, done, strict=True) if spans is not None]
    columns = {
        "hashes": [h for h, _, _ in rows],
        "spans": [Jsonb(best_spans(spans)) for _, _, spans in rows],
        "truncated": [window is not None and len(TOKEN.findall(shown(text, config))) > window for _, text, _ in rows],
    }
    return conn.execute(INSERT, params | columns).rowcount
