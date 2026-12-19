"""The multilingual set's build against a fake MediaWiki source of two editions."""

import json
from importlib.resources import files
from pathlib import Path
from typing import Any

import corpus
import httpx
import pytest
from corpus import build
from ig_ingestion import splitter

EDITIONS = {"en": "https://en.test/api", "uk": "https://uk.test/api"}
CATEGORIES = {  # (edition, category) → (articles, subcategories)
    ("en", "Category:T"): (["A1", "A2", "A3", "A4"], ["Category:Sub", "Category:Place"]),
    ("en", "Category:Sub"): (["A5"], []),
    ("en", "Category:Place"): (["A6"], []),
    ("uk", "Категорія:T"): (["Б1", "Б2", "Б3", "Б4", "Б5", "Б6"], []),
}
LINKS = {("A1", "uk"): "Б1", ("A2", "uk"): "Б2", ("A3", "uk"): "Б3", ("A6", "uk"): "Б6"}
SHORT, AMBIGUOUS, LONG = {"A2", "Б4"}, {"A5"}, {"Б6"}


def body(title: str) -> str:
    return f"{title} " * (2 if title in SHORT else 900 if title in LONG else 9)


def rendered(title: str) -> str:
    """A page as the source renders it: a header, a notice, the work with a note's mark, a licence."""
    return (
        f'<div class="mw-parser-output"><style>.a {{}}</style><table class="headertemplate ws-noexport"><tr><td>'
        f'<b>{title}</b> {"header " * 10}<br>{"header " * 10}</td></tr></table><table class="metadata ambox"><tr><td>'
        f"{'notice ' * 20}</td></tr></table><p>{title} \n{body(title)}"
        f'<sup class="reference"><a href="#n">[1]</a></sup></p>{title}<br>again<div class="licenseContainer">'
        f'<img src="x"/>{"licence " * 20}</div></div>'
    )


def source(requests: list[dict[str, str]]) -> httpx.Client:
    """The fake source: category members in two parts (a continuation), language links, articles; a rendered page's
    first request fails, and a disambiguation page says so among its properties when they are asked for."""

    def answer(request: httpx.Request) -> httpx.Response:
        edition = request.url.host.split(".")[0]
        params = dict(request.url.params)
        requests.append(params)
        if params.get("action") == "parse":
            if sum(r.get("page") == params["page"] for r in requests) == 1:
                return httpx.Response(503)
            title, asked = params["page"], params["prop"].split("|")
            parsed: dict[str, Any] = {"title": title, "text": rendered(title)}
            if "properties" in asked:
                parsed["properties"] = {"disambiguation": ""} if title in AMBIGUOUS else {}
            return httpx.Response(200, json={"parse": parsed})
        if params.get("list") == "categorymembers":
            if len(requests) == 1:  # the source's first answer asks to wait
                return httpx.Response(429, headers={"Retry-After": "7"})
            pages, subcategories = CATEGORIES[edition, params["cmtitle"]]
            members = [{"ns": 0, "title": t} for t in pages] + [{"ns": 14, "title": t} for t in subcategories]
            if "cmcontinue" in params:
                return httpx.Response(200, json={"query": {"categorymembers": members[2:]}})
            return httpx.Response(
                200, json={"query": {"categorymembers": members[:2]}, "continue": {"cmcontinue": "2"}}
            )
        titles = params["titles"].split("|")
        if params.get("prop") == "langlinks":
            linked = [
                {"title": t} | ({"langlinks": [{"lang": "uk", "title": LINKS[t, "uk"]}]} if (t, "uk") in LINKS else {})
                for t in titles
            ]
            return httpx.Response(200, json={"query": {"pages": linked}})
        [title] = titles
        page: dict[str, Any] = {"title": title, "extract": body(title)}
        return httpx.Response(
            200, json={"query": {"pages": [page | ({"pageprops": {}} if title in AMBIGUOUS else {})]}}
        )

    return httpx.Client(transport=httpx.MockTransport(answer))


def spec(**counts: int) -> dict[str, Any]:
    topic = {"en": "Category:T", "uk": "Категорія:T", "exclude": ["Category:Place"]}
    return (
        {"seed": 42, "linked": 1, "independent": 2, "min_length": 12}
        | counts
        | {"editions": EDITIONS, "topics": {"t01": topic}}
    )


def test_build_writes_linked_then_independent_articles(tmp_path: Path) -> None:
    requests: list[dict[str, str]] = []
    waits: list[float] = []
    manifest = build(spec(), tmp_path, source(requests), sleep=waits.append)
    assert waits[:2] == [1.5, 7.0] and requests[0] == requests[1]  # the 429 waited, then the same request again
    names = sorted(p.name for p in tmp_path.glob("*.txt"))
    assert names == [f"0{n}-t01-{e}.txt" for n in (1, 2, 3) for e in ("en", "uk")]
    assert json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8")) == manifest
    by = {(m["edition"], m["file"][:2]): m for m in manifest}
    linked = by["en", "01"]["title"], by["uk", "01"]["title"]
    assert linked in {("A1", "Б1"), ("A3", "Б3")}
    assert [m["kind"] for m in manifest] == ["linked"] * 2 + ["independent"] * 4
    titles = {m["title"] for m in manifest}
    assert not titles & (SHORT | AMBIGUOUS | {"A6"})  # short, a disambiguation page, an excluded subcategory's
    assert linked[1] not in {by["uk", n]["title"] for n in ("02", "03")}
    assert (tmp_path / "01-t01-en.txt").read_bytes().decode().startswith(linked[0])
    assert any("cmcontinue" in r for r in requests)
    assert build(spec(), tmp_path / "again", source([]), sleep=lambda _: None) == manifest


def test_build_stops_on_a_short_topic(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="t01: too few articles in en"):
        build(spec(independent=4), tmp_path, source([]), sleep=lambda _: None)


def test_a_topic_without_subcategories_reads_its_categories_own_articles_and_draws_alone(tmp_path: Path) -> None:
    requests: list[dict[str, str]] = []
    direct = spec()
    direct["topics"]["t01"] |= {"subcategories": False}
    manifest = build(direct, tmp_path, source(requests), sleep=lambda _: None)
    assert not any(r.get("cmtitle") == "Category:Sub" for r in requests)
    again = spec()
    again["topics"] = {"t00": again["topics"]["t01"], "t01": direct["topics"]["t01"]}
    both = build(again, tmp_path / "two", source([]), sleep=lambda _: None)
    assert [m for m in both if m["topic"] == "t01"] == manifest  # t00 drawn first changes nothing of t01


def chunks(text: bytes) -> int:
    """A text's rows as the stack's `multilingual` chunking profile splits it."""
    [profile] = [
        p["config"]
        for p in json.loads(files("ig_ingestion").joinpath("live.json").read_text(encoding="utf-8"))
        if p["kind"] == "chunking" and p["name"] == "multilingual"
    ]
    return len(splitter.split(text.decode(), profile["chunk_size"], profile["chunk_overlap"], profile["separators"]))


def test_rows_take_each_editions_articles_until_their_chunks_reach_its_count_and_link_nothing(tmp_path: Path) -> None:
    requests: list[dict[str, str]] = []
    counted = spec(linked=0) | {"rows": {"en": 2, "uk": 5}}
    manifest = build(counted, tmp_path, source(requests), sleep=lambda _: None)
    assert not any(r.get("prop") == "langlinks" for r in requests)  # nothing linked: no link is asked for
    assert {m["kind"] for m in manifest} == {"independent"}
    for edition, need in counted["rows"].items():
        held = [chunks((tmp_path / m["file"]).read_bytes()) for m in manifest if m["edition"] == edition]
        assert sum(held) >= need > sum(held[:-1])  # every article was needed, the last one reached the count
    assert any(chunks((tmp_path / m["file"]).read_bytes()) > 1 for m in manifest)  # a long article counts its rows
    assert sorted(p.name for p in tmp_path.glob("*.txt"))[:2] == ["001-t01-en.txt", "001-t01-uk.txt"]


def test_a_topics_rows_override_the_specs_and_a_topic_short_of_rows_stops_the_build(tmp_path: Path) -> None:
    counted: dict[str, Any] = spec(linked=0) | {"rows": {"en": 1, "uk": 1}}
    counted["topics"]["t01"]["rows"] = {"uk": 3}
    manifest = build(counted, tmp_path, source([]), sleep=lambda _: None)
    held = [chunks((tmp_path / m["file"]).read_bytes()) for m in manifest if m["edition"] == "uk"]
    assert sum(held) >= 3 > sum(held[:-1]) and sum(m["edition"] == "en" for m in manifest) == 1
    with pytest.raises(SystemExit, match="t01: too few rows in en"):
        build(spec(linked=0) | {"rows": {"en": 4, "uk": 1}}, tmp_path / "short", source([]), sleep=lambda _: None)


def test_a_rendered_spec_reads_each_pages_work_without_its_header_licence_and_notes(tmp_path: Path) -> None:
    """For a source whose plain extract leaves its works out: the rendered page, its furniture left out before the
    length is counted, so a short work with a long header is passed over."""
    requests: list[dict[str, str]] = []
    counted = spec(linked=0, min_length=30) | {"rows": {"en": 2, "uk": 5}, "rendered": True}
    manifest = build(counted, tmp_path, source(requests), sleep=lambda _: None)
    assert any(r.get("action") == "parse" for r in requests) and not any("explaintext" in r for r in requests)
    assert manifest and not {m["title"] for m in manifest} & SHORT
    for m in manifest:
        text = (tmp_path / m["file"]).read_text(encoding="utf-8")
        assert text == f"{m['title']} {body(m['title']).strip()}\n\n{m['title']}\n\nagain", m["title"]
    waits: list[float] = []
    page = corpus.rendered(source([]), "A1", waits.append, EDITIONS["en"])
    assert not isinstance(page, Exception) and waits == [1.5, 3.0]  # a failed request tried again, the pause doubled
    passed = corpus.rendered(source([]), next(iter(AMBIGUOUS)), lambda _: None, EDITIONS["en"])
    assert isinstance(passed, LookupError)  # a disambiguation page, by its properties
