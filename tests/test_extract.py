"""`entity.extract` (03 §7.2, §10; PL-28; plan WP3.4) on generated corpora: the `stub` model, imported mentions, the
failure guard and its floor, portions, repeats and concurrent jobs of one batch; the real model's loading, faked;
a remote server's client against a stand-in (PL-120)."""

import json
import logging
import os
import sys
import threading
import traceback
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from contracts import validate
from entitytest import CONFIGS, STUB, bound, corpus, holding
from graphtest import REQUEUE
from ig_common.worker import Released, Worker
from ig_coordinator import scheduler
from ig_entity import extract, mentions
from ingestiontest import add, seal, supersede
from pgtest import connect, needs_database, role_url, rows
from pipelinetest import Crash, enqueue, reclaim, until
from psycopg.types.json import Jsonb

pytestmark = needs_database

PARITY, MULTILINGUAL = CONFIGS["parity"], CONFIGS["multilingual"]
STATES = "SELECT status, error->>'code', error->>'retryable' FROM pipeline.jobs WHERE job_type = 'entity.extract'"
JOBS = """
SELECT (input->>'batch_seq')::int, status, result, error->>'code', error->>'retryable' FROM pipeline.jobs
WHERE job_type = 'entity.extract' ORDER BY 1, enqueue_seq
"""
SPANS = """
SELECT c.ordinal, m.spans, m.truncated FROM ingestion.chunks c
JOIN entity.mentions m ON (m.text_hash, m.extractor_profile) = (c.text_hash, %s) ORDER BY c.chunk_id
"""


def worker(url: str, models: extract.Models, batch_size: int, lease_seconds: int | None = None) -> Worker:
    """An entity worker that holds `models` and validates its jobs and events."""
    handlers = {extract.JOB: extract.handler(models, batch_size)}
    return Worker(role_url(url, "entity"), "entity", handlers, lease_seconds, validate)


def run(url: str, models: extract.Models = STUB, batch_size: int = 16) -> int:
    """The extraction jobs claimable now, one at a time; how many."""
    with worker(url, models, batch_size) as w:
        count = 0
        while w.run_once():
            count += 1
        return count


def jobs(url: str) -> dict[int, tuple[Any, ...]]:
    """Each batch's extraction job: status, result, error code, retryable."""
    return {row[0]: row[1:] for row in rows(url, JOBS)}


def requeue(url: str) -> None:
    with connect(url) as conn:
        conn.execute(REQUEUE, (extract.JOB,))


def flaky(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
    """The stub, failing on a text that holds "Fail": a whole portion with such a text fails."""
    if any("Fail" in text for text in texts):
        raise RuntimeError("the model cannot read it")
    return extract.stub(texts, labels, threshold)


def test_the_stub_extracts_each_text_of_a_batch_once_with_its_spans_and_a_repeat_extracts_nothing(url: str) -> None:
    texts = ["Ada Ito met Bo Lund in Oslo.", "Ada Ito and Ada Ito.", "Ada Ito met Bo Lund in Oslo.", "no names here."]
    profile = corpus(url, [texts])
    assert run(url) == 1
    status, result, _, _ = jobs(url)[1]
    assert status == "succeeded"
    assert {k: result[k] for k in ("texts_extracted", "texts_cached", "items_failed")} == {
        "texts_extracted": 3,  # one row a distinct text
        "texts_cached": 0,
        "items_failed": 0,
    }
    spans = {ordinal: spans for ordinal, spans, _ in rows(url, SPANS, profile)}
    assert (
        spans[0]
        == spans[2]
        == [
            {"surface": "Ada Ito", "label": "name", "score": 1.0, "start": 0, "end": 7},
            {"surface": "Bo Lund", "label": "name", "score": 1.0, "start": 12, "end": 19},
            {"surface": "Oslo", "label": "name", "score": 1.0, "start": 23, "end": 27},
        ]
    )
    assert spans[1] == [{"surface": "Ada Ito", "label": "name", "score": 1.0, "start": 0, "end": 7}]  # the first kept
    assert spans[3] == []  # a text without spans has its row (03 §7.2 step 5)
    requeue(url)
    assert run(url) == 1
    _, again, _, _ = jobs(url)[1]
    assert (again["texts_extracted"], again["texts_cached"]) == (0, 3)  # criterion 3 of 03 §10


def test_a_batch_s_extraction_reads_the_texts_it_adds_not_those_it_retires(url: str) -> None:
    bound(url, "stub")
    with connect(url, "ingestion") as conn:
        add(conn, "a", [0])
        assert seal(conn, "c") is not None
        supersede(conn, "a", [0], version=2)  # the second batch retires the first one's chunk
        assert seal(conn, "c") is not None
    with connect(url, "coordinator") as conn:
        scheduler.schedule(conn, "c")
    assert run(url) == 2
    status, result, _, _ = jobs(url)[2]
    assert (status, result["texts_extracted"], result["texts_cached"]) == ("succeeded", 1, 0)


@pytest.mark.parametrize("change", [{"batch_seq": 2}, {"batch_id": str(uuid.uuid4())}])
def test_a_job_of_a_batch_that_is_not_sealed_fails_as_not_found(url: str, change: dict[str, Any]) -> None:
    profile = corpus(url, [["Ab Cd."]])
    with connect(url) as conn:
        conn.execute("UPDATE pipeline.jobs SET input = input || %s", (Jsonb(change),))
    assert run(url) == 1
    assert (rows(url, STATES), rows(url, SPANS, profile)) == ([("dead", "not_found", "false")], [])  # 03 §8


def test_a_fault_of_the_device_is_retried_and_charges_no_text(url: str) -> None:
    corpus(url, [["Ab Cd.", "Ef Gh."]])

    class OutOfMemoryError(RuntimeError):
        """What the model library raises when the device's memory runs out."""

    def full(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        raise OutOfMemoryError("device memory")

    assert run(url, holding(full)) == 1
    assert rows(url, STATES) == [("queued", "internal_error", "true")]
    assert rows(url, "SELECT text_hash FROM entity.extraction_failures") == []


def test_every_job_gives_the_allocator_s_cache_back_a_failed_one_too(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    released: list[str] = []
    torch = SimpleNamespace(cuda=SimpleNamespace(empty_cache=lambda: released.append("released")))
    monkeypatch.setitem(sys.modules, "torch", torch)  # a real model's library, loaded
    corpus(url, [["Ab Cd."]])

    class OutOfMemoryError(RuntimeError):
        """What the model library raises when the device's memory runs out."""

    def full(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        raise OutOfMemoryError("device memory")

    assert run(url, holding(full)) == 1 and released == ["released"]  # the job goes back, and the cache with it
    requeue(url)
    assert run(url) == 1 and released == ["released"] * 2
    assert [status for status, _, _ in rows(url, STATES)] == ["succeeded"]


def test_a_worker_s_model_serves_a_profile_with_the_same_models_routing_and_library() -> None:
    encoder = {**PARITY["models"]["default"]["labels_encoder"], "revision": "other"}
    others = [
        {**PARITY, "routing": {"xx": "default"}},
        {**PARITY, "library": {**PARITY["library"], "version": "0.0.1"}},
        {**PARITY, "models": {"default": {**PARITY["models"]["default"], "labels_encoder": encoder}}},
    ]
    backbone = {**MULTILINGUAL["models"]["default"]["encoder"], "revision": "other"}
    others += [
        MULTILINGUAL,
        {**MULTILINGUAL, "models": {"default": {**MULTILINGUAL["models"]["default"], "encoder": backbone}}},
    ]
    assert all(extract.key(other) != extract.key(PARITY) for other in others[:-1])
    assert extract.key(others[-1]) != extract.key(MULTILINGUAL)
    assert extract.key({**PARITY, "threshold": 0.9, "labels": ["x"]}) == extract.key(PARITY)  # read per call


@pytest.mark.parametrize(("config", "part"), [(PARITY, "labels_encoder"), (MULTILINGUAL, "encoder")])
def test_a_real_model_loads_offline_only_at_the_pinned_versions_and_window(
    monkeypatch: pytest.MonkeyPatch, config: dict[str, Any], part: str
) -> None:
    model, encoder = config["models"]["default"], config["models"]["default"][part]  # the label encoder or the backbone
    state: dict[str, Any] = {"versions": [], "revision": "other", "max_len": 512, "free": 4 * 2**30}
    calls: dict[str, Any] = {}

    class Model:
        def __init__(self) -> None:
            self.config = SimpleNamespace(max_len=state["max_len"])

        def inference(self, texts: list[str], labels: list[str], threshold: float, batch_size: int) -> list[Any]:
            calls["inference"] = (texts, labels, threshold, batch_size)
            return [[] for _ in texts]

    def pretrained(name: str, **options: Any) -> Model:
        calls["from_pretrained"] = (name, options)
        return Model()

    def mem_get_info(device: str) -> tuple[int, int]:
        calls["mem_get_info"] = device
        return state["free"], 8 * 2**30

    modules = {
        "torch": SimpleNamespace(cuda=SimpleNamespace(mem_get_info=mem_get_info)),
        "gliner": SimpleNamespace(GLiNER=SimpleNamespace(from_pretrained=pretrained)),
        "huggingface_hub": SimpleNamespace(  # the pinned revision only under the encoder's own name
            snapshot_download=lambda name, local_files_only: f"s/{state['revision'] if name == encoder['name'] else 0}"
        ),
    }
    distributions = SimpleNamespace(distributions=lambda name: [SimpleNamespace(version=v) for v in state["versions"]])
    monkeypatch.setattr(
        extract, "importlib", SimpleNamespace(import_module=modules.__getitem__, metadata=distributions)
    )
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    for versions, revision, max_len, refusal in [
        ([], "other", 512, "installs none"),
        (["0.2.30"], "other", 512, "installs \\['0.2.30'\\]"),
        (["0.2.29"], "other", 512, "not the pinned revision"),
        (["0.2.29"], encoder["revision"], 512, "reads 512 words"),
    ]:
        state.update(versions=versions, revision=revision, max_len=max_len)
        with pytest.raises(RuntimeError, match=refusal):
            extract.load(config, "cuda", 8)
    state["max_len"] = config["max_tokens"]
    for free, said in [(3 * 2**30, 3072), (extract.FREE - 1, 3583)]:  # a byte short still reads as short
        state["free"] = free
        calls.clear()
        with pytest.raises(RuntimeError, match=f"{said} MiB of cuda's memory free, 3584 MiB needed"):
            extract.load(config, "cuda", 8)
        assert calls == {"mem_get_info": "cuda"}  # refused before the model is read (11 §8)
    calls.clear()
    extract.load(config, "cpu", 8)
    assert "mem_get_info" not in calls  # the processor's memory is not the card's
    state["free"] = 4 * 2**30
    predict = extract.load(config, "cuda", 8)
    assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert calls["from_pretrained"] == (
        model["name"],
        {"revision": model["revision"], "local_files_only": True, "map_location": "cuda"},
    )
    assert predict(["a text"], ["person"], 0.5) == [[]] and calls["inference"] == (["a text"], ["person"], 0.5, 8)


ROUTE = "http://extractor.test/gliner"  # a remote GLiNER server's route (gliner.serve)
KEY = "a-key"  # and its key; by name, since a traceback shows the lines that it passes


def server(
    model: str,
    refuse: Callable[[str], int | None] = lambda text: None,
    seen: list[Any] | None = None,
    down: Callable[[], bool] = lambda: False,
    away: int = 503,
) -> httpx.MockTransport:
    """A GLiNER server's stand-in: its readiness names `model`; a text gets the stub's spans, or the status `refuse`
    gives it; while `down`, its proxy answers `away` to everything."""
    seen = [] if seen is None else seen

    def answer(request: httpx.Request) -> httpx.Response:
        if down():
            return httpx.Response(away, text="no healthy upstream")
        if request.method == "GET":
            assert request.url.path == "/gliner/v1/ready"
            return httpx.Response(200, json={"status": "ok", "model": model})
        body = json.loads(request.content)
        seen.append(body)
        if status := refuse(body["text"]):
            return httpx.Response(status, text="refused")
        [spans] = extract.stub([body["text"]], body["labels"], body["threshold"])
        return httpx.Response(200, json={"entities": spans})

    return httpx.MockTransport(answer)


def test_a_remote_extractor_sends_each_text_with_the_profile_s_labels_and_threshold_and_keeps_their_order() -> None:
    seen: list[Any] = []
    predict = extract.Remote(MULTILINGUAL, ROUTE, 4, server(MULTILINGUAL["models"]["default"]["name"], seen=seen))
    texts = [f"Ab Cd and Ef {n}." for n in range(9)] + ["no names here."]
    assert predict(texts, ["person"], 0.7) == extract.stub(texts, ["person"], 0.7)
    assert sorted(body["text"] for body in seen) == sorted(texts)  # one request a text
    assert {(tuple(body["labels"]), body["threshold"]) for body in seen} == {(("person",), 0.7)}


def test_a_label_goes_to_the_model_with_its_description_only_when_the_profile_has_one() -> None:
    assert extract.prompts(PARITY) == PARITY["labels"]
    assert extract.prompts({"labels": ["b", "a"], "descriptions": {}}) == ["b", "a"]
    described = extract.prompts({"labels": ["b", "a"], "descriptions": {"a": "a serial number"}})
    assert list(described.items()) == [("b", "b"), ("a", "a serial number")]  # type: ignore[union-attr]
    assert extract.stub(["Ab"], described, 0.5)[0][0]["label"] == "b"


@pytest.mark.parametrize("masked", [False, True])
def test_quotation_marks_are_read_as_spaces_where_the_profile_says_so_and_the_spans_are_the_text_s(
    url: str, masked: bool
) -> None:
    marked, plain, latin, marks = "Fund «Ab Cd» та „Ef Gh“ і Ij.", "Fund Ab Cd та Kl.", 'Fund "Ab Cd".', "»"
    config = CONFIGS["stub"] | {"max_tokens": 9} | ({"mask_quotes": True} if masked else {})
    profile = corpus(url, [[marked, plain, latin, marks]], config=config)
    read: list[str] = []

    def model(texts: list[str], labels: extract.Labels, threshold: float) -> list[list[extract.Entity]]:
        read.extend(texts)
        return extract.stub(texts, labels, threshold)

    assert run(url, {extract.key(config): model}) == 1
    shown = "Fund  Ab Cd  та  Ef Gh  і Ij." if masked else marked  # `latin` has no Cyrillic letter
    assert sorted(read) == sorted([shown, plain, latin, marks])  # none blank: a server refuses the batch that has one
    found = {ordinal: (spans, truncated) for ordinal, spans, truncated in rows(url, SPANS, profile)}
    names = ["Fund «Ab Cd»", "Ef Gh", "Ij"] if masked else ["Fund", "Ab Cd", "Ef Gh", "Ij"]  # with its closing mark
    assert [span["surface"] for span in found[0][0]] == names
    assert all(marked[span["start"] : span["end"]] == span["surface"] for span in found[0][0])
    assert found[0][1] is not masked  # 13 words with the marks, 9 without
    others = [[span["surface"] for span in found[n][0]] for n in (1, 2, 3)]
    assert others == [["Fund Ab Cd", "Kl"], ["Fund", "Ab Cd"], []]


@pytest.mark.parametrize(
    ("text", "surface"),
    [
        ("Fund «Ab «Cd»» та", "Fund «Ab «Cd»»"),
        ("Fund «Ab «Cd» та", "Fund «Ab «Cd»"),  # closed once, as the text has it
        ("Fund «Ab „Cd“» та", "Fund «Ab „Cd“»"),
        ('Fund «Ab "Cd"» та', 'Fund «Ab "Cd"»'),
        ('Fund "Ab "Cd"" та', 'Fund "Ab "Cd""'),
        ("Fund “Ab Cd” та", "Fund “Ab Cd”"),
        ('Fund "«Ab» Cd" та', 'Fund "«Ab» Cd"'),
        ("та «Fund» Ab", "«Fund» Ab"),
        ('та "Fund" Ab', '"Fund" Ab'),
        ("та „Fund“ Ab", "„Fund“ Ab"),
        ("«Fund» Ab «Cd» та", "«Fund» Ab «Cd»"),
        ("та ««Ab» Fund» Cd", "««Ab» Fund» Cd"),
        ("та Fund» Ab", "Fund» Ab"),  # what has no pair beside the span stays so
        ("«Fund «Ab» Cd» та", "Fund «Ab» Cd"),  # and a pair around the span is not of it
        ("«Fund «Ab»» та", "Fund «Ab»"),
        ("та ««Fund» Ab»", "«Fund» Ab"),
    ],
)
def test_a_span_has_the_marks_beside_it_that_make_pairs_with_those_inside(text: str, surface: str) -> None:
    [first, *_], *_ = extract.entities(extract.stub, [text], CONFIGS["stub"] | {"mask_quotes": True})
    assert (first["text"], text[first["start"] : first["end"]]) == (surface, surface)


def test_a_span_of_a_text_that_is_read_as_it_is_stays_the_model_s() -> None:
    given = {"text": 'Fund "Ab', "label": "x", "score": 1.0, "start": 0, "end": 8}
    config = CONFIGS["stub"] | {"mask_quotes": True}
    assert extract.entities(lambda *_: [[given]], ['Fund "Ab" met Cd.'], config) == [[given]]  # no Cyrillic letter


def test_a_profile_s_descriptions_reach_the_model_and_its_mentions_keep_the_labels(url: str) -> None:
    seen: list[Any] = []
    config = CONFIGS["stub"] | {"labels": ["code", "place"], "descriptions": {"code": "a serial number"}}
    custom = corpus(url, [["Ab Cd."]], config=config)
    remote = extract.Remote(config, ROUTE, 4, server("stub", seen=seen))
    assert run(url, {extract.key(config): remote}) == 1
    assert [body["labels"] for body in seen] == [{"code": "a serial number", "place": "place"}]
    [(_, [span], _)] = rows(url, SPANS, custom)
    assert (span["surface"], span["label"]) == ("Ab Cd", "code")


def test_a_remote_extractor_refuses_a_server_of_another_model() -> None:
    with pytest.raises(RuntimeError, match="serves org/other-model; the profile names urchade/gliner_multi-v2.1"):
        extract.Remote(MULTILINGUAL, ROUTE, 4, server("org/other-model"))


def test_a_remote_extractor_s_route_and_key_reach_no_log_and_no_error(caplog: pytest.LogCaptureFixture) -> None:
    def mismatch(request: httpx.Request) -> httpx.Response:  # the TLS check's words name the host it asked for
        raise httpx.ConnectError("certificate is not valid for 'extractor.test'", request=request)

    with caplog.at_level(logging.INFO):  # the route is the server's key: it checks no caller
        predict = extract.Remote(CONFIGS["stub"], ROUTE, 4, server("stub", lambda text: 404), KEY)
        with pytest.raises(httpx.HTTPStatusError) as refused:
            predict(["Ab Cd."], ["person"], 0.5)
        with pytest.raises(Released) as away:  # at start-up, logged with its traceback
            extract.Remote(CONFIGS["stub"], ROUTE, 4, httpx.MockTransport(mismatch), KEY)
        with pytest.raises(Released) as barred:
            extract.Remote(CONFIGS["stub"], ROUTE, 4, server("stub", down=lambda: True, away=401), KEY)
    errors = (refused.value, away.value, barred.value)
    shown = "".join(line for error in errors for line in traceback.format_exception(error)) + caplog.text
    assert "HTTP 401" in shown and "extractor.test" not in shown and KEY not in shown


@pytest.mark.parametrize("away", [503, 401, 403, 429])  # down, the key replaced, the key barred, the rate passed
def test_a_remote_server_away_gives_the_job_back_unspent_until_it_answers_and_a_text_it_refuses_fails_alone(
    url: str, away: int, caplog: pytest.LogCaptureFixture
) -> None:
    corpus(url, [["Ab Cd.", "Ef Gh."]])
    down = [False]
    refuse = server("stub", lambda text: 500 if "Ef" in text else None, down=lambda: down[0], away=away)
    predict = extract.Remote(CONFIGS["stub"], ROUTE, 4, refuse, key=KEY)
    down[0] = True  # its proxy answers for it while it restarts
    for _ in range(4):  # more than the job's attempts
        with worker(url, holding(predict), 16) as w:
            assert w.run_once()
        assert not predict.ready()  # the worker claims nothing meanwhile (02 §7.2)
    attempts = "SELECT status, attempt FROM pipeline.jobs WHERE job_type = 'entity.extract'"
    assert rows(url, attempts) == [("queued", 0)]  # given back unspent each time
    assert rows(url, "SELECT text_hash FROM entity.extraction_failures") == []
    assert f"HTTP {away}" in caplog.text and "extractor.test" not in caplog.text and KEY not in caplog.text
    down[0] = False
    assert predict.ready()
    assert run(url, holding(predict)) == 1
    assert [status for status, _, _ in rows(url, STATES)] == ["succeeded"]  # one of two texts failed: under the floor
    assert rows(url, "SELECT error->>'message' FROM entity.extraction_failures") == [("HTTPStatusError",)]


def test_the_best_span_of_each_canonical_form_is_kept_in_order_of_first_appearance() -> None:
    found = [
        {"text": "The Ada", "label": "person", "score": 0.61234, "start": 0, "end": 7},
        {"text": "Bo", "label": "person", "score": 0.7, "start": 8, "end": 10},
        {"text": "ada", "label": "organization", "score": 0.9, "start": 11, "end": 14},  # `canon` drops the article
        {"text": "”", "label": "person", "score": 0.99, "start": 15, "end": 16},  # no canonical form
    ]
    assert extract.best_spans(found) == [
        {"surface": "ada", "label": "organization", "score": 0.9, "start": 11, "end": 14},
        {"surface": "Bo", "label": "person", "score": 0.7, "start": 8, "end": 10},
    ]
    assert extract.best_spans(found[:1])[0]["score"] == 0.6123  # four places, as the prototype's cache


def test_a_batch_of_imported_texts_completes_without_the_model_and_one_with_a_missing_text_fails_there(
    url: str,
) -> None:
    batches = [["Ada Ito met Bo Lund.", "Cy Dee left."], ["Cy Dee left.", "Eve Fay came."]]
    profile = corpus(url, batches, extractor="parity")
    header = {
        "config": {"model": PARITY["models"]["default"]["name"], "labels": PARITY["labels"], "threshold": 0.5},
        "gliner": "0.2.29",
    }
    with connect(url, "entity") as conn:
        mentions.load(conn, header, {text: [["Ada Ito", "person", 0.9]] for text in batches[0]})
    assert run(url) == 2  # a worker that holds the `stub` model only
    (done, result, _, _), (dead, _, code, retryable) = jobs(url)[1], jobs(url)[2]
    assert (done, result["texts_extracted"], result["texts_cached"]) == ("succeeded", 0, 2)
    assert (dead, code, retryable) == ("dead", "profile_mismatch", "false")
    assert len(rows(url, SPANS, profile)) == 3  # nothing was written for the second batch


def test_a_failing_text_is_recorded_and_the_job_fails_only_past_the_ratio_or_below_the_floor_when_all_fail(
    url: str,
) -> None:
    named = [f"Name{n} Here." for n in range(19)]
    batches = [
        [*named, "Fail One."],  # 1 of 20: within the ratio 0.1
        ["Ab Cd.", "Ef Gh.", "Fail Two."],  # 1 of 3, below the floor
        ["Fail Three.", "Fail Four."],  # every text of a small batch
        [*(f"Other{n} Here." for n in range(17)), "Fail Five.", "Fail Six.", "Fail Seven."],  # 3 of 20
        [*(f"More{n} Here." for n in range(18)), "Fail Eight.", "Fail Nine."],  # 2 of 20: at the ratio, not past it
    ]
    profile = corpus(url, batches)
    assert run(url, holding(flaky), batch_size=4) == 5
    done = jobs(url)
    assert [done[seq][0] for seq in (1, 2, 5)] == ["succeeded"] * 3
    assert [done[seq][1]["items_failed"] for seq in (1, 2, 5)] == [1, 1, 2]
    assert [done[seq][:3] for seq in (3, 4)] == [("dead", None, "content_rejected")] * 2
    assert done[1][1]["texts_extracted"] == 19  # the failing portion was tried text by text
    failures = rows(url, "SELECT error, attempts FROM entity.extraction_failures WHERE extractor_profile = %s", profile)
    assert len(failures) == 9
    assert {(error["code"], error["message"], attempts) for error, attempts in failures} == {
        ("content_rejected", "RuntimeError", 1)  # the error's class, never the text
    }


def test_a_failed_text_is_not_tried_again_but_still_counts(url: str) -> None:
    corpus(url, [["Ab Cd.", "Fail One."], ["Fail One.", "Ef Gh."]])
    tried: list[str] = []

    def counting(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        tried.extend(texts)
        return flaky(texts, labels, threshold)

    assert run(url, holding(counting)) == 2
    assert sorted(set(tried)) == ["Ab Cd.", "Ef Gh.", "Fail One."]
    assert tried.count("Fail One.") == 2  # in a portion, then alone, by one batch only: a failure is final (PL-28)
    requeue(url)
    tried.clear()
    assert run(url, holding(counting)) == 2
    assert tried == []  # a repeat finds every text failed or stored
    assert rows(url, "SELECT attempts FROM entity.extraction_failures") == [(1,)]
    assert [jobs(url)[seq][1]["items_failed"] for seq in (1, 2)] == [1, 1]


def test_portions_are_stored_as_they_are_extracted_and_a_rerun_extracts_only_the_missing(url: str) -> None:
    profile = corpus(url, [["Ab Cd.", "Ef Gh.", "Ij Kl.", "Mn Op."]])
    calls: list[int] = []

    def dying(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        calls.append(len(texts))
        if len(calls) == 2:
            raise Crash  # the process dies during the second portion
        return extract.stub(texts, labels, threshold)

    with pytest.raises(Crash):
        run(url, holding(dying), batch_size=2)
    assert len(rows(url, SPANS, profile)) == 2  # the first portion is kept
    with connect(url) as conn:
        [(job_id,)] = conn.execute("SELECT job_id FROM pipeline.jobs WHERE job_type = %s", (extract.JOB,)).fetchall()
        reclaim(conn, str(job_id))
        conn.execute("UPDATE pipeline.jobs SET available_at = now()")  # past the reclaim's backoff
    assert run(url, batch_size=2) == 1
    status, result, _, _ = jobs(url)[1]
    assert (status, result["texts_extracted"], result["texts_cached"]) == ("succeeded", 2, 2)


def test_a_job_that_lost_its_lease_writes_no_portion_after_the_loss(url: str) -> None:
    profile = corpus(url, [["Ab Cd.", "Ef Gh.", "Ij Kl.", "Mn Op."]])
    calls: list[list[str]] = []

    def taken(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        calls.append(texts)
        with connect(url) as admin, admin.transaction():  # reclaimed and claimed elsewhere while the model reads
            [(job_id,)] = admin.execute("SELECT job_id FROM pipeline.jobs").fetchall()
            reclaim(admin, str(job_id))
            admin.execute("UPDATE pipeline.jobs SET available_at = now()")
            admin.execute("SELECT pipeline.claim_job(%s, 'other', 60)", ([extract.JOB],))
        if not until(lambda: all(t.name != "heartbeat" for t in threading.enumerate())):  # the heartbeat saw it
            raise Crash  # past the handler's own `except`
        return extract.stub(texts, labels, threshold)

    with worker(url, holding(taken), 2, lease_seconds=1) as w:
        assert w.run_once()
    assert (len(calls), rows(url, SPANS, profile)) == (1, [])


def test_two_concurrent_jobs_of_one_batch_leave_one_row_a_text(url: str) -> None:
    texts = ["Ab Cd.", "Ef Gh.", "Ij Kl."]
    profile = corpus(url, [texts])
    [(job,)] = rows(url, "SELECT to_jsonb(j) FROM pipeline.jobs j WHERE job_type = %s", extract.JOB)
    twin = {k: job[k] for k in ("job_type", "corpus_id", "scope", "profile_id", "input", "correlation_id")}
    twin |= {"causation_id": job["correlation_id"], "campaign_id": str(uuid.uuid4())}
    twin["idempotency_key"] = job["idempotency_key"] + "|" + twin["campaign_id"]
    with connect(url, "coordinator") as conn:
        enqueue(conn, twin)
    both = threading.Barrier(2)

    def together(texts: list[str], labels: list[str], threshold: float) -> list[list[extract.Entity]]:
        both.wait(10)  # each job has read the batch and found every text missing
        return extract.stub(texts, labels, threshold)

    def one(_: int) -> bool:  # one claim a worker: each takes one of the two jobs
        with worker(url, holding(together), 16) as w:
            return w.run_once()

    with ThreadPoolExecutor(2) as pool:
        assert all(pool.map(one, range(2)))
    results = [result for _, status, result, _, _ in rows(url, JOBS) if status == "succeeded"]
    assert len(results) == 2 and sum(r["texts_extracted"] for r in results) == 3
    assert len(rows(url, SPANS, profile)) == 3


def test_a_text_longer_than_the_profile_s_window_is_marked_truncated(url: str) -> None:
    window = PARITY["max_tokens"]
    long, short = " ".join(["word"] * (window - 1) + ["end."]), " ".join(["word"] * window)  # "end." is two words
    profile = corpus(url, [[long, short]], extractor="parity")

    def silent(texts: list[str], labels: list[str], threshold: float) -> list[list[Any]]:
        return [[] for _ in texts]

    assert run(url, {extract.key(PARITY): silent}) == 1
    assert [truncated for _, _, truncated in rows(url, SPANS, profile)] == [True, False]
