"""The lifelong demonstration (`tools/compose/lifelong.py`, `docs/plans/lifelong-demo.md`): the set built from saved
pools, its waves, its retirement, the recorder on a stand-in API and the tables; the labels' query on a database."""

import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import httpx
import lifelong
import pytest
from ig_ingestion import demonstrations, loader, splitter
from navigationtest import BATCH, EPOCH, planted, written
from pgtest import connect, needs_database
from test_compose_waves import Stack

# the `multilingual` chunking profile's, as ig_ingestion/live.json registers it
CHUNKING = (960, 128, ["\n\n", "\n", " ", ""])
FINISHED = "2026-12-20T10:00:42Z"  # each stand-in run's end
RETIRE = {"act": 5, "part": "V", "genre": "g1", "every": 2, "shows": "forgetting"}


def text(paragraphs: int, seed: str) -> str:
    """Paragraphs of about 500 characters: the splitter makes each a chunk, more than the length alone tells."""
    return "\n\n".join(f"{seed} {n} " + "word " * 100 for n in range(paragraphs))


def pools(root: Path, more: dict[str, str] | None = None) -> None:
    """Two pools: `p0` flat, two topics in two languages, three texts each; `p1` by topic folder, one topic in one
    language, whose third text repeats the first's bytes; `more` adds files to `p0` by name. Saved with Windows line
    breaks."""
    files = {
        f"p0/{n:02d}-t0{t}-{lang}.txt": text(6 * n, f"p0 t{t} {lang} {n}")
        for n in (1, 2, 3)
        for t in (1, 2)
        for lang in ("en", "uk")
    }
    files |= {f"p1/t09/00{n}-t09-en.txt": text(6, f"p1 {n}") for n in (1, 2)}
    files["p1/t09/003-t09-en.txt"] = files["p1/t09/001-t09-en.txt"]
    files |= {f"p0/{name}": body for name, body in (more or {}).items()}
    for name, body in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(body.replace("\n", "\r\n").encode())


def titles(root: Path) -> None:
    """A manifest that names three texts by their saved bytes' hash, as the pools' manifests do, a second that names
    one of them otherwise, and JSON files that are no manifest."""
    named = {"p0/01-t01-en.txt": "Alpha", "p1/t09/001-t09-en.txt": "Alpha", "p1/t09/002-t09-en.txt": "Alpha"}
    rows = [
        {"file": n, "title": t, "sha256": hashlib.sha256((root / n).read_bytes()).hexdigest()} for n, t in named.items()
    ]
    (root / "meta").mkdir()
    (root / "meta" / "manifest.json").write_text(json.dumps(rows), encoding="utf-8")
    (root / "meta" / "second.json").write_text(json.dumps([rows[0] | {"title": "Beta"}]), encoding="utf-8")
    (root / "meta" / "other.json").write_text(json.dumps({"not": "rows"}), encoding="utf-8")
    (root / "meta" / "rows.json").write_text(json.dumps([{"title": "no hash"}, 3]), encoding="utf-8")


def acts(*more: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {"act": 1, "part": "I", "genre": "g0", "topics": ["t01"], "languages": ["en"], "shows": "one"},
        {"act": 2, "part": "I", "genre": "g0", "topics": ["t02", "t01"], "languages": ["uk"], "order": "mixed",
         "shows": "mixed"},
        {"act": 3, "part": "I", "genre": "g0", "topics": ["t02"], "languages": ["en"], "shows": "back"},
        {"act": 4, "part": "II", "genre": "g1", "topics": ["t09"], "languages": ["en"], "shows": "other"},
        *more,
    ]  # fmt: skip


def built(tmp_path: Path, name: str = "set", more: list[dict[str, Any]] | None = None, cap: int = 900) -> Path:
    if not (tmp_path / "p0").exists():
        pools(tmp_path)
    if not (tmp_path / "meta").exists():
        titles(tmp_path)
    scenario = tmp_path / f"{name}.json"
    scenario.write_text(json.dumps({"cap": cap, "acts": acts(*(more or []))}), encoding="utf-8")
    lifelong.build(scenario, {"g0": tmp_path / "p0", "g1": tmp_path / "p1"}, [tmp_path / "meta"], tmp_path / name)
    return tmp_path / name


def manifest(folder: Path) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    return found


def test_the_set_holds_each_act_s_texts_in_its_order_once_each_with_the_product_s_chunks(tmp_path: Path) -> None:
    rows = manifest(built(tmp_path))["documents"]
    assert [(r["act"], r["topic"], r["language"]) for r in rows] == [
        *[(1, "g0-t01", "en")] * 3,
        *[(2, "g0-t02", "uk"), (2, "g0-t01", "uk")] * 3,  # mixed: round robin over the act's groups, in its order
        *[(3, "g0-t02", "en")] * 3,
        *[(4, "g1-t09", "en")] * 2,  # the third repeats the first's bytes: dropped
    ]
    assert [r["id"] for r in rows[:5]] == ["0001-g0-t01-en", "0002-g0-t01-en", "0003-g0-t01-en", "0004-g0-t02-uk",
                                          "0005-g0-t01-uk"]  # fmt: skip
    first = (tmp_path / "set" / "texts" / "01" / "0001-g0-t01-en.txt").read_bytes()
    assert b"\r" not in first  # saved as the ingestion worker reads it: UTF-8, `\n` line breaks
    assert rows[0]["characters"] == len(first.decode())
    assert rows[0]["chunks"] == len(splitter.split(first.decode(), *CHUNKING))
    assert rows[2]["chunks"] == len(splitter.split(text(18, "p0 t1 en 3"), *CHUNKING)) > rows[0]["chunks"]
    assert rows[0]["sha256"] == hashlib.sha256(first).hexdigest()


def test_the_set_s_titles_come_from_the_manifests_by_hash_and_are_unique_over_the_set(tmp_path: Path) -> None:
    rows = manifest(built(tmp_path))["documents"]
    named = {r["id"]: r["title"] for r in rows}
    assert named["0001-g0-t01-en"] == "Alpha (en, g0-t01)"  # three "Alpha"s, all English: genre and topic added
    # (a hash two manifests name otherwise takes the first title in sorted order: "Alpha", not "Beta")
    assert named["0013-g1-t09-en"] == "Alpha (en, g1-t09, 0013-g1-t09-en)"  # two in one topic: the id too
    assert named["0014-g1-t09-en"] == "Alpha (en, g1-t09, 0014-g1-t09-en)"
    assert named["0002-g0-t01-en"] == "02-t01-en"  # no manifest names it: its file's stem
    assert len(set(named.values())) == len(rows)


def test_a_repeated_title_gets_only_what_tells_it_apart() -> None:
    given = [("g0", "en", "A"), ("g0", "uk", "A"), ("g1", "en", "B"), ("g2", "en", "B"), ("g0", "en", "C")]
    rows = [
        lifelong.Row(id=f"{n}", act=1, wave=1, genre=g, topic=f"{g}-t", language=lang, title=t, sha256="",
                     characters=1, chunks=1)
        for n, (g, lang, t) in enumerate(given)
    ]  # fmt: skip
    lifelong.unique(rows)
    assert [r["title"] for r in rows] == ["A (en)", "A (uk)", "B (en, g1-t)", "B (en, g2-t)", "C"]
    clash = [
        lifelong.Row(id=i, act=1, wave=1, genre="g0", topic="g0-t", language="en", title=t, sha256="", characters=1,
                     chunks=1)
        for i, t in [("0", "X (en, g0-t, 1)"), ("1", "X"), ("2", "X")]
    ]  # fmt: skip
    with pytest.raises(SystemExit, match="still repeated"):  # a title that spells another's last form
        lifelong.unique(clash)


def test_an_act_s_order_is_topic_by_topic_or_one_of_each_group_in_turn() -> None:
    texts = [lifelong.Text("g0", t, lang, n, Path(f"{n}-{t}-{lang}"), f"{n}-{t}-{lang}")
             for n in (1, 2) for t in ("t01", "t02") for lang in ("en", "uk")]  # fmt: skip
    act = lifelong.Act(1, "I", "x", "g0", ("t02", "t01"), ("uk", "en"))
    found = [(x.topic, x.number, x.language) for x in lifelong.ordered(texts, act)]
    assert found == [("t02", 1, "uk"), ("t02", 1, "en"), ("t02", 2, "uk"), ("t02", 2, "en"),
                     ("t01", 1, "uk"), ("t01", 1, "en"), ("t01", 2, "uk"), ("t01", 2, "en")]  # fmt: skip
    mixed = lifelong.ordered(texts, lifelong.Act(1, "I", "x", "g0", ("t02", "t01"), ("uk",), "mixed"))
    assert [(x.topic, x.number) for x in mixed] == [("t02", 1), ("t01", 1), ("t02", 2), ("t01", 2)]


def test_two_builds_of_the_same_pools_give_the_same_bytes(tmp_path: Path) -> None:
    one, two = built(tmp_path, "one"), built(tmp_path, "two")
    files = sorted(p.relative_to(one) for p in one.rglob("*") if p.is_file())
    assert files == sorted(p.relative_to(two) for p in two.rglob("*") if p.is_file()) and len(files) == 14 + 2
    assert all((one / f).read_bytes() == (two / f).read_bytes() for f in files)


def test_a_build_does_not_write_over_a_set(tmp_path: Path) -> None:
    built(tmp_path)
    with pytest.raises(SystemExit, match="already"):
        built(tmp_path)


@pytest.mark.parametrize(
    ("more", "files", "refusal"),
    [
        ([], {"07-t03-en.txt": "x " * 600}, "no act selects: g0 07-t03-en.txt"),
        ([], {"notes.txt": "x " * 600}, "not a saved text's name: g0 notes.txt"),
        ([{"act": 5, "part": "III", "genre": "g0", "topics": ["t01"], "languages": ["en"], "shows": "again"}], {},
         "two acts select: g0 01-t01-en.txt"),
    ],
)  # fmt: skip
def test_every_saved_text_is_in_exactly_one_act_or_the_build_stops(
    tmp_path: Path, more: list[dict[str, Any]], files: dict[str, str], refusal: str
) -> None:
    pools(tmp_path, files)
    with pytest.raises(SystemExit, match=refusal):
        built(tmp_path, more=more)
    assert not (tmp_path / "set").exists()


def test_waves_hold_at_most_the_cap_never_cross_an_act_and_a_larger_document_is_one_alone() -> None:
    sized = [(1, 300), (1, 300), (1, 300), (1, 200), (2, 100), (2, 1200), (2, 50), (3, 900), (3, 1)]
    assert lifelong.cut(sized, 900) == [1, 1, 1, 2, 3, 4, 5, 6, 7]
    assert lifelong.cut([(1, 900), (1, 1)], 900) == [1, 2]  # the cap itself fits; one chunk more does not
    assert lifelong.cut([], 900) == []


def test_the_set_s_waves_are_written_in_the_manifest(tmp_path: Path) -> None:
    found = manifest(built(tmp_path, cap=3))
    by_wave: dict[int, list[dict[str, Any]]] = {}
    for row in found["documents"]:
        by_wave.setdefault(row["wave"], []).append(row)
    assert sorted(by_wave) == list(range(1, len(by_wave) + 1)) and len(by_wave) > 4
    assert all(len({r["act"] for r in wave}) == 1 for wave in by_wave.values())
    assert all(sum(r["chunks"] for r in wave) <= 3 or len(wave) == 1 for wave in by_wave.values())
    assert found["cap"] == 3


def test_a_retirement_act_retires_every_n_th_document_of_its_genre_by_topic_and_language(tmp_path: Path) -> None:
    found = manifest(built(tmp_path, more=[RETIRE | {"genre": "g0"}]))
    ids = {r["id"]: r for r in found["documents"]}
    groups: dict[tuple[str, str], list[str]] = {}
    for row in found["documents"]:
        if row["genre"] == "g0":
            groups.setdefault((row["topic"], row["language"]), []).append(row["id"])
    assert found["retire"] == {"act": 5, "ids": [i for g in groups.values() for i in g[1::2]]}
    assert len(found["retire"]["ids"]) == 4  # one of three in each of the four groups
    assert {(ids[i]["topic"], ids[i]["language"]) for i in found["retire"]["ids"]} == set(groups)
    assert [a["act"] for a in found["acts"]] == [1, 2, 3, 4, 5]


@pytest.mark.parametrize(
    ("more", "refusal"),
    [
        ([RETIRE, {"act": 6, "part": "VI", "genre": "g0", "topics": ["t09"], "languages": ["en"], "shows": "none"}],
         "a retirement is the last act"),
        ([RETIRE, RETIRE | {"act": 6}], "a retirement is the last act, and the only one"),
        ([{"act": 5, "part": "V", "genre": "g0", "order": "by topic", "shows": "?"}], "an order is"),
        ([{"act": 5, "part": "V", "genre": "g0", "langs": ["en"], "shows": "?"}], "the scenario's cap and acts"),
        ([RETIRE | {"act": 4}], "numbered 1, 2"),
        ([RETIRE | {"act": 6}], "numbered 1, 2"),
        ([RETIRE | {"every": -1}], "at least 1"),
    ],
)  # fmt: skip
def test_a_scenario_s_acts_are_checked_before_anything_is_read(
    tmp_path: Path, more: list[dict[str, Any]], refusal: str
) -> None:
    with pytest.raises(SystemExit, match=refusal):
        built(tmp_path, more=more)


def test_a_scenario_without_its_cap_is_refused_as_one_without_its_acts() -> None:
    for data in ({"acts": acts()}, {"cap": 900}, {"cap": "many", "acts": acts()}):
        with pytest.raises(SystemExit, match="the scenario's cap and acts"):
            lifelong.scenario(data)


class Stand(Stack):
    """`Stack` with the corpus's creation, each epoch's batch, a map's top level and a health report."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "PUT" and request.url.path == "/v1/corpora/c":
            self.asked.append("PUT /")
            return httpx.Response(200, json={"corpus_id": "c"})
        if request.method == "GET" and request.url.path == "/v1/corpora/c":
            return httpx.Response(200, json={"corpus_id": "c", "profiles": {"embedding": "a-model"}})
        answer, path = super().__call__(request), request.url.path
        if path.endswith("/status/epochs"):
            body = answer.json()
            for item in body["items"]:
                item["batch"] = {"batch_seq": item["through_batch_seq"], "sealed_at": "2026-12-20T10:00:00Z"}
                item["run"] |= {"finished_at": FINISHED}
            return httpx.Response(200, json=body)
        if path.endswith("/map"):
            node = {"node_ref": "community:1", "level": 2, "x": 0.1 * self.sealed, "y": 0.0, "r": 0.5}
            return httpx.Response(200, json={"nodes": [node]})
        if path.endswith("/health-report"):
            markers = [("supergraph", "communities_l2", 2.0), ("latent", "centring_shift_count", 1.0)]
            body = {"run_id": "r", "markers": [{"layer": la, "marker": m, "value": v} for la, m, v in markers]}
            return httpx.Response(200, json=body)
        return answer


class Live:
    """The recorder's live reads, stood in: the database answers by statement, the gateway's counter grows by 100 a
    read, and a frame is written unless `fails` names its epoch."""

    def __init__(self, fails: int | None = None) -> None:
        self.fails, self.counted, self.frames = fails, 0.0, list[int]()

    def query(self, sql: str, params: dict[str, Any]) -> list[tuple[Any, ...]]:
        if sql == lifelong.COUNTS:
            return [({"concepts": 3, "related_to_edges": 2, "memberships": 9},)]
        if sql == lifelong.SHAPE:
            return [(1, 3, 6, 9)]
        if sql == lifelong.METRICS:
            return [({"changed": 0.25, "lineage": {"birth": 2}, "seconds": {"detect": 0.1}},)]
        assert sql == lifelong.LABELS and set(params) == {"corpus", "run"}
        return [("0001-g0-t01-en", 7, 70, 2), ("0002-g0-t01-en", None, None, 1)]

    def tokens(self) -> float:
        self.counted += 100
        return self.counted

    def frame(self, epoch: int, path: Path) -> None:
        if epoch == self.fails:
            raise SystemExit(f"the frame of epoch {epoch}: not ready")
        self.frames.append(epoch)
        path.write_bytes(b"png")


def recorded(folder: Path, live: Live, stack: Stand | None = None, corpus: str = "c") -> Stand:
    stack = stack or Stand()
    with httpx.Client(base_url="http://stack", transport=httpx.MockTransport(stack)) as api:
        reads = lifelong.Reads(live.query, live.tokens, live.frame)
        lifelong.run(api, corpus, folder, ran(folder), reads, lambda _: None)
    return stack


@pytest.fixture(autouse=True)
def chatless(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("IG_CHAT_PROVIDER", "")  # a run's record says it


def ran(folder: Path) -> Path:
    """The run's folder, beside the set: a service sees the set alone."""
    return folder.parent / "runs" / "r1"


def test_the_recorder_writes_each_epoch_s_statistics_and_frame_then_the_retirement_s(tmp_path: Path) -> None:
    folder, live = built(tmp_path, more=[RETIRE], cap=3), Live()
    found = manifest(folder)
    rows, count = found["documents"], max(r["wave"] for r in found["documents"])
    stack = recorded(folder, live)
    assert stack.asked[0] == "PUT /"
    out = ran(folder)
    steps = [json.loads((out / f"wave-{n}.json").read_text(encoding="utf-8")) for n in range(1, count + 1)]
    last = json.loads((out / "retirement.json").read_text(encoding="utf-8"))
    assert live.frames == list(range(1, count + 2)) and (out / "frame-001.png").read_bytes() == b"png"
    first, wave = steps[0]["statistics"], [r for r in rows if r["wave"] == 1]
    arrived = [(r["id"], hashlib.sha256(body).hexdigest()) for r, (_, body) in zip(rows, stack.given, strict=True)]
    assert [known for known, _ in stack.given] == [r["id"] for r in rows]  # each wave's own, in the scenario's order
    assert arrived == [(r["id"], r["sha256"]) for r in rows]
    assert [step["documents"] for step in steps] == [
        {"processed": sum(r["wave"] == n for r in rows)} for n in range(1, count + 1)
    ]
    assert first["act"] == 1 and first["epoch"] == 1 and first["frame"] == "frame-001.png"
    assert first["arrived.documents"] == len(wave) and first["arrived.chunks"] == sum(r["chunks"] for r in wave)
    assert first["corpus.documents"] == first["corpus.documents.g0"] == first["corpus.documents.en"] == len(wave)
    assert steps[0]["arrived"]["topic"]["g0-t01"]["documents"] == len(wave)
    assert json.loads((out / "set.json").read_text(encoding="utf-8"))["tokens"] == 100  # the counter as it began
    assert first["tokens"] == 200 and first["counts.concepts"] == 3 and first["counts.related_to_edges"] == 2
    assert first["shape.single"] == pytest.approx(1 / 3) and first["shape.top10"] == pytest.approx(6 / 9)
    assert first["run.changed"] == 0.25 and first["run.lineage.birth"] == 2 and first["run.seconds.detect"] == 0.1
    assert first["supergraph.communities_l2"] == 2.0 and first["latent.centring_shift_count"] == 1.0
    assert first["labels.chunks"] == 2 and first["labels.left_out"] == 1  # by chunk, not by document
    assert first["labels.documents"] == 2  # the documents of the current chunks, the database's, a left-out one too
    assert first["seal_to_run_seconds"] == 42.0  # the epoch's own clock: the same when a step is retaken
    assert steps[-1]["statistics"]["corpus.documents"] == len(rows) and steps[-1]["statistics"]["act"] == 4
    retired = found["retire"]["ids"]
    assert last["documents"] == {"deleted": len(retired)} == {"deleted": 1}
    assert last["statistics"]["act"] == 5 and last["statistics"]["arrived.documents"] == -1
    assert last["statistics"]["corpus.documents"] == len(rows) - 1 and last["statistics"]["corpus.documents.g1"] == 1
    [deleted] = [ask.split("/")[-1] for ask in stack.asked if ask.startswith("DELETE")]
    assert stack.titles[deleted].decode() == {r["id"]: r["title"] for r in rows}[retired[0]]


def test_a_step_whose_frame_fails_has_no_file_and_is_taken_again_the_steps_before_it_are_not(tmp_path: Path) -> None:
    folder = built(tmp_path, cap=3)
    rows = manifest(folder)["documents"]
    stack = Stand()
    with pytest.raises(SystemExit, match="epoch 2"):
        recorded(folder, Live(fails=2), stack)
    out = ran(folder)
    assert (out / "wave-1.json").exists() and not (out / "wave-2.json").exists()
    registered, live, count = len(stack.titles), Live(), max(r["wave"] for r in rows)
    live.counted = 5000.0  # a gateway that has read since
    recorded(folder, live, stack)
    assert (out / "wave-2.json").exists() and len(live.frames) == count - 1  # wave 2 on, wave 1 not again
    assert len(stack.titles) - registered == sum(r["wave"] >= 2 for r in rows)
    assert json.loads((out / "set.json").read_text(encoding="utf-8"))["tokens"] == 100  # kept from the run's start
    # (the stand-in seals wave 2's documents again; the API registers nothing new for them, ING-1, and seals nothing)


def test_the_set_s_records_are_the_manifest_s_documents_in_their_order_then_its_retirements(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = built(tmp_path, more=[RETIRE])
    found = manifest(folder)
    records = list(loader.jsonl(folder / "documents.jsonl"))  # what the demonstration's button loads
    documents = [one for one in records if isinstance(one, loader.Document)]
    assert [(one.external_id, one.title) for one in documents] == [(r["id"], r["title"]) for r in found["documents"]]
    for one, row in zip(documents, found["documents"], strict=True):
        assert isinstance(one.content, Path) and hashlib.sha256(one.content.read_bytes()).hexdigest() == row["sha256"]
    assert records[len(documents) :] == [loader.Retirement(one) for one in found["retire"]["ids"]] != []
    # a set that was built before there were records: one command writes the same file from its manifest
    written = (folder / "documents.jsonl").read_bytes()
    (folder / "documents.jsonl").unlink()
    with pytest.raises(SystemExit, match=r"lifelong\.py list"):  # and the run says so
        recorded(folder, Live())
    monkeypatch.setattr("sys.argv", ["lifelong.py", "list", str(folder)])
    lifelong.main()
    assert (folder / "documents.jsonl").read_bytes() == written


@pytest.mark.parametrize("change", ["a title", "a document", "a text", "a retirement", "the order"])
def test_records_of_another_manifest_load_nothing(tmp_path: Path, change: str) -> None:
    folder = built(tmp_path, more=[RETIRE])
    lines = (folder / "documents.jsonl").read_text(encoding="utf-8").splitlines(keepends=True)
    changed = {
        "a title": [json.dumps(json.loads(lines[0]) | {"title": "Another"}) + "\n", *lines[1:]],
        "a document": lines[1:],
        "a text": [json.dumps(json.loads(lines[0]) | {"path": json.loads(lines[1])["path"]}) + "\n", *lines[1:]],
        "a retirement": lines[:-1],
        "the order": [lines[1], lines[0], *lines[2:]],
    }[change]
    (folder / "documents.jsonl").write_text("".join(changed), encoding="utf-8")
    stack = Stand()
    with pytest.raises(SystemExit, match="not this manifest's"):
        recorded(folder, Live(), stack)
    assert stack.asked == [] and not ran(folder).exists()


def test_a_run_leaves_its_record_and_the_table_writes_the_acts_into_it(tmp_path: Path) -> None:
    folder = built(tmp_path, cap=3)
    recorded(folder, Live())
    path = ran(folder) / "run.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    digest = hashlib.sha256((folder / "manifest.json").read_bytes()).hexdigest()
    assert record["suite"] == "lifelong" and record["dataset"] == {
        "name": "lifelong",
        "version": None,
        "sha256": digest,
    }
    assert record["profiles"] == {"embedding": "a-model"} and record["metrics"] is record["seconds"] is None
    path.write_text(json.dumps(record | {"started": "2026-12-20T09:00:00+00:00"}), encoding="utf-8")
    last = max(ran(folder).glob("wave-*.json"), key=lambda one: int(one.stem.split("-")[1]))
    step = json.loads(last.read_text(encoding="utf-8"))
    step["epoch"]["run"]["finished_at"] = "2026-12-20T10:30:00+00:00"
    last.write_text(json.dumps(step), encoding="utf-8")
    lifelong.table(folder, ran(folder))
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record["seconds"] == 5400  # to the last step's run, whenever the table is made
    acts = record["metrics"]["acts"]
    assert [act["act"] for act in acts] == [1, 2, 3, 4] and acts[0]["tokens_read"] > 0
    assert acts[-1]["supergraph.communities_l2"] == 2.0 and acts[-1]["shape.single"] == pytest.approx(1 / 3)
    path.unlink()  # a run from before there was a record keeps its tables and gains none
    lifelong.table(folder, ran(folder))
    assert not path.exists()
    recorded(folder, Live())  # nor when it goes on
    assert not path.exists()


@pytest.mark.parametrize("fault", ["no provider named", "the corpus refused", "no counter"])
def test_a_run_whose_first_start_fails_is_begun_again_with_its_record(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    def broken() -> float:
        raise SystemExit("no gateway")

    folder, live = built(tmp_path, cap=3), Live()
    with monkeypatch.context() as once:
        if fault == "no provider named":
            once.delenv("IG_CHAT_PROVIDER")
        elif fault == "the corpus refused":
            once.setattr(Stand, "__call__", lambda _, request: httpx.Response(403, request=request))
        else:
            once.setattr(live, "tokens", broken)
        with pytest.raises((SystemExit, httpx.HTTPStatusError)):
            recorded(folder, live)
    assert not list(ran(folder).glob("wave-*.json"))
    monkeypatch.setenv("IG_CHAT_PROVIDER", "anthropic")
    recorded(folder, live)
    record = json.loads((ran(folder) / "run.json").read_text(encoding="utf-8"))
    assert record["suite"] == "lifelong" and record["provider"] == "anthropic"  # of the start that ran
    assert json.loads((ran(folder) / "set.json").read_text(encoding="utf-8"))["tokens"] <= 200  # before any step


def test_the_repository_s_scenario_and_its_card_name_one_set() -> None:
    home = lifelong.SCENARIO.parent
    _, acts = lifelong.scenario(json.loads(lifelong.SCENARIO.read_text(encoding="utf-8")))
    [one] = [one for one in demonstrations.listed(home.parent) if one.name == home.name]
    assert one.card is not None and one.card.source == "jsonl" and acts[-1].every == 2
    assert one.unavailable is None or "set/documents.jsonl" in one.unavailable  # where no one has built the set


def test_a_run_folder_belongs_to_one_set(tmp_path: Path) -> None:
    folder = built(tmp_path)
    recorded(folder, Live())
    with pytest.raises(SystemExit, match="another set or corpus"):
        recorded(folder, Live(), corpus="c2")
    found = manifest(folder) | {"cap": 1}
    (folder / "manifest.json").write_text(json.dumps(found), encoding="utf-8")
    with pytest.raises(SystemExit, match="another set"):
        recorded(folder, Live())


def test_a_frame_is_taken_only_with_a_browser_and_one_not_written_fails_the_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script, path = tmp_path / "frame.mjs", tmp_path / "frame-003.png"
    monkeypatch.setattr(lifelong, "FRAME", script)
    frame = lifelong.framer("http://page", "c")
    monkeypatch.delenv("IG_BROWSER", raising=False)
    frame(3, path)  # no browser: statistics only
    assert not path.exists()
    monkeypatch.setenv("IG_BROWSER", "a browser")
    script.write_text(
        "import { writeFileSync } from 'node:fs'; writeFileSync(process.argv[5], 'png');", encoding="utf-8"
    )
    frame(3, path)
    assert path.read_bytes() == b"png"
    script.write_text("", encoding="utf-8")  # exits 0 and writes nothing: the earlier file does not stand in
    with pytest.raises(SystemExit, match="epoch 3: none written"):
        frame(3, path)
    script.write_text("console.error('not ready'); process.exit(1);", encoding="utf-8")
    with pytest.raises(SystemExit, match="epoch 3: not ready"):
        frame(3, path)


def test_agreement_is_counted_by_chunk_against_each_label_and_none_for_a_label_with_one_value() -> None:
    rows = {
        "a": {"topic": "x", "genre": "g0", "language": "en"},
        "b": {"topic": "x", "genre": "g0", "language": "uk"},
        "c": {"topic": "y", "genre": "g0", "language": "en"},
        "d": {"topic": "y", "genre": "g0", "language": "uk"},
        "e": {"topic": "z", "genre": "g0", "language": "en"},
    }
    groups = [("a", 1, 10, 50), ("b", 1, 10, 50), ("c", 2, 20, 50), ("d", 2, 20, 50)]
    found = lifelong.agreements([*groups, ("e", None, None, 4)], rows)
    assert found["chunks"] == 200 and found["left_out"] == 4 and found["documents"] == 5
    assert found["l1.topic.ami"] == 1.0 and found["l1.topic.purity"] == 1.0  # groups split by topic, so by topic
    assert found["l1.language.ami"] == pytest.approx(0.0, abs=0.02) and found["l1.language.purity"] == 0.5
    assert found["l1.genre.ami"] is None and found["l1.genre.purity"] is None  # one genre: no number
    assert found["l2.topic.ami"] == 1.0 and found["l2.language.purity"] == 0.5
    one_domain = lifelong.agreements([(i, n, 10, 50) for i, n in [("a", 1), ("b", 1), ("c", 2), ("d", 2)]], rows)
    assert one_domain["l1.topic.purity"] == 1.0 and one_domain["l2.topic.purity"] == 0.5  # level 2: the parents
    assert found["language_split"] == pytest.approx(0.0, abs=0.02)
    # `z`, held in English only, in a group of its own: level 1 now reads a little of language, the split does not
    with_z = lifelong.agreements([*groups, ("e", 3, 30, 50)], rows)
    assert with_z["l1.language.ami"] > 0.1 and with_z["language_split"] == pytest.approx(0.0, abs=0.02)
    split = lifelong.agreements([("a", 1, 10, 50), ("b", 2, 10, 50), ("e", 3, 10, 50)], rows)
    assert split["language_split"] == 1.0  # one topic's two languages in two groups
    assert lifelong.agreements([("a", 1, 10, 50), ("e", 3, 10, 50)], rows)["language_split"] is None
    assert lifelong.agreements([("a", 1, 10, 3), ("a", 2, 20, 2), ("b", None, None, 1)], rows)["documents"] == 2
    nothing = lifelong.agreements([("e", None, None, 3)], rows)
    assert nothing["chunks"] == 0 and nothing["l1.topic.ami"] is None and nothing["language_split"] is None


def test_the_language_split_runs_from_0_to_1_inside_each_topic_whatever_the_topics_language_mixes() -> None:
    rows = {
        "a": {"topic": "x", "genre": "g0", "language": "en"},
        "b": {"topic": "x", "genre": "g0", "language": "uk"},
        "c": {"topic": "y", "genre": "g0", "language": "en"},
        "d": {"topic": "y", "genre": "g0", "language": "uk"},
    }
    sizes = {"a": 80, "b": 20, "c": 60, "d": 240}  # x mostly in one language, y mostly in the other, and larger

    def split(groups: dict[str, int]) -> Any:
        return lifelong.agreements([(i, g, 0, sizes[i]) for i, g in groups.items()], rows)["language_split"]

    assert split({"a": 1, "b": 1, "c": 2, "d": 2}) == pytest.approx(0.0, abs=1e-9)  # a group a topic: no split
    assert split({"a": 1, "b": 2, "c": 3, "d": 4}) == 1.0  # a group a topic and language: a complete split
    # x split, y not: the topics' mean, by their chunks
    assert split({"a": 1, "b": 2, "c": 3, "d": 3}) == pytest.approx(100 / 400)


@needs_database
def test_the_labels_read_current_chunks_through_their_strongest_concept_in_the_served_run(url: str) -> None:
    g = written(url)
    with connect(url) as admin:
        admin.execute(BATCH, (1,))
        admin.execute(EPOCH, (1, 1, g.run))
        admin.cursor().executemany(  # a1 now held most by k2; a2 ties k1 and k2: the lower id, k1; a0 least by k3
            "INSERT INTO graph.chunk_concepts (corpus_id, chunk_id, concept_id, activation, weight, assigned_batch_seq)"
            " VALUES ('c', %s, %s, 0.5, %s, 1)",
            [(g.a1, g.k2, 0.95), (g.a2, g.k2, 0.5), (g.a0, g.k3, 0.1)],
        )
    run_id, ids = planted(url, 1, {"t1": {"m1": [g.k1]}, "t2": {"m2": [g.k2]}})
    with connect(url) as admin:
        admin.execute(BATCH, (2,))
        admin.execute(EPOCH, (2, 2, g.run))
    other, more = planted(url, 2, {"t1": {"m1": [g.k1]}})  # a run that holds k2 in no community
    with connect(url) as admin:

        def query(sql: str, params: dict[str, Any]) -> list[tuple[Any, ...]]:
            return admin.execute(sql, params).fetchall()

        # a: a0 and a2 in m1, a1 in m2, so a document in two groups is two rows; b0 holds no concept, left out; b1 is
        # retired, u's chunk unsealed and o's of another corpus: none counted
        assert query(lifelong.LABELS, {"corpus": "c", "run": run_id}) == [
            ("a", ids["m1"], ids["t1"], 2),
            ("a", ids["m2"], ids["t2"], 1),
            ("b", None, None, 1),
        ]
        assert query(lifelong.LABELS, {"corpus": "c", "run": other}) == [
            ("a", more["m1"], more["t1"], 2),
            ("a", None, None, 1),
            ("b", None, None, 1),
        ]
        # the recorder's other reads, on the same tables: k1 (3 memberships) and k2 (1) active, k3 dormant
        assert query(lifelong.SHAPE, {"corpus": "c"}) == [(1, 2, 4, 4)]
        json.dumps(query(lifelong.SHAPE, {"corpus": "c"}))  # numbers a step file can hold: no `Decimal` from a sum
        assert query(lifelong.COUNTS, {"corpus": "c", "epoch": 1}) == [({},)]
        assert query(lifelong.METRICS, {"run": run_id}) == [({},)]


def step(n: int, act: int, tokens: float, nodes: list[tuple[str, float]], emptied: int = 0) -> dict[str, Any]:
    statistics = {
        "act": act,
        "epoch": n,
        "tokens": tokens,
        "corpus.documents": 10 * n,
        "labels.documents": 10 * n - 1,  # one of each step's failed
        "counts.concepts": n,  # the epoch's: the concepts a retirement emptied among them, and their pairs
        "counts.related_to_edges": 2 * n,
        "latent.concepts": float(n - emptied),
        "latent.related_edges": float(2 * n - 3 * emptied),
        "supergraph.communities_l2": 2.0,
        "supergraph.communities_l1": 5.0,
        "supergraph.share_max_l2": 0.4,
        "shape.single": 0.25,
        "labels.l1.topic.purity": 0.9,
        "labels.language_split": None if n <= 2 else 0.02,
        "latent.centring_shift_count": float(n),
    }
    top = [{"node_ref": ref, "level": 2, "x": x, "y": 0.0, "r": 0.3} for ref, x in nodes]
    return {"statistics": statistics, "map": {"nodes": top}}


def test_the_tables_take_each_act_s_last_epoch_add_up_the_tokens_and_measure_the_moves(tmp_path: Path) -> None:
    folder = built(tmp_path, more=[RETIRE])
    out = ran(folder)
    out.mkdir(parents=True)
    (out / "set.json").write_text(json.dumps({"tokens": 0.4e6}), encoding="utf-8")  # read before the run
    steps = [
        step(1, 1, 1e6, [("community:1", 0.0)]),
        step(2, 1, 3e6, [("community:1", 0.2), ("community:2", 0.5)]),
        step(3, 2, 0.5e6, [("community:1", 0.2), ("community:2", 0.5), ("community:4", 0.0)]),  # the gateway restarted
        step(4, 3, 1.5e6, [("community:3", 0.0)]),  # nothing in common with epoch 3
        step(5, 4, 1.5e6, [("community:3", 0.0)]),
    ]
    for n, found in enumerate(steps, 1):
        (out / f"wave-{n}.json").write_text(json.dumps(found), encoding="utf-8")
    retired = step(6, 5, 1.5e6, [("community:3", 0.4)], emptied=1)
    (out / "retirement.json").write_text(json.dumps(retired), encoding="utf-8")
    acts_md, epochs_csv = lifelong.table(folder, out)
    with epochs_csv.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert [r["epoch"] for r in rows] == ["1", "2", "3", "4", "5", "6"]
    assert [float(r["tokens_read"]) for r in rows] == [0.6e6, 2.6e6, 3.1e6, 4.1e6, 4.1e6, 4.1e6]
    assert [r["moved"] for r in rows] == ["", "0.1", "0.0", "", "0.0", "0.2"]  # the median move, as the diameter's
    assert rows[0]["labels.language_split"] == "" and rows[2]["labels.language_split"] == "0.02"
    lines = acts_md.read_text(encoding="utf-8").splitlines()
    table = [line for line in lines if line.startswith("| ") and line[2].isdigit()]
    assert [line.split(" ")[1] for line in table] == ["1", "2", "3", "4", "5"]  # each act's last epoch
    assert table[0].endswith("| 19 · 2.60 | 2 · 4 | 2 · 5 | 40 | 25 | 90 | – · 2 |")  # no language split yet: a dash
    assert table[1].endswith("| 29 · 3.10 | 3 · 6 | 2 · 5 | 40 | 25 | 90 | 2.0 · 3 |")
    assert "g0: t02, t01; uk — mixed" in table[1] and "g1: 1 in 2 retired — forgetting" in table[4]
    assert "| 59 · 4.10 | 5 · 9 |" in table[4]  # the active concepts and their pairs, not the epoch's 6 · 12
    assert any(line.startswith("**Tokens read**") for line in lines)  # the columns' definitions under the table


def test_a_run_is_refused_before_any_call_without_the_stack_s_project_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ran: list[str] = []
    monkeypatch.setattr(lifelong, "run", lambda api, corpus, *_, **__: ran.append(corpus))
    monkeypatch.setattr("sys.argv", ["lifelong.py", "run", "http://stack", "c", str(tmp_path), str(tmp_path / "r1")])
    monkeypatch.setenv("IG_API_TOKEN", "token")
    monkeypatch.setenv("IG_ADMIN_DATABASE_URL", "postgresql://stand-in")
    monkeypatch.delenv("COMPOSE_PROJECT_NAME", raising=False)
    with pytest.raises(SystemExit):
        lifelong.main()  # the gateway's counter would be another stack's
    assert ran == [] and "COMPOSE_PROJECT_NAME" in capsys.readouterr().err
    monkeypatch.setenv("COMPOSE_PROJECT_NAME", "stand-in")
    lifelong.main()
    assert ran == ["c"]
