"""The multilingual set's build against a fake MediaWiki source of two editions."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from corpus import build

EDITIONS = {"en": "https://en.test/api", "uk": "https://uk.test/api"}
CATEGORIES = {  # (edition, category) → (articles, subcategories)
    ("en", "Category:T"): (["A1", "A2", "A3", "A4"], ["Category:Sub", "Category:Place"]),
    ("en", "Category:Sub"): (["A5"], []),
    ("en", "Category:Place"): (["A6"], []),
    ("uk", "Категорія:T"): (["Б1", "Б2", "Б3", "Б4", "Б5", "Б6"], []),
}
LINKS = {("A1", "uk"): "Б1", ("A2", "uk"): "Б2", ("A3", "uk"): "Б3", ("A6", "uk"): "Б6"}
SHORT, AMBIGUOUS = {"A2", "Б4"}, {"A5"}


def source(requests: list[dict[str, str]]) -> httpx.Client:
    """The fake source: category members in two parts (a continuation), language links, articles."""

    def answer(request: httpx.Request) -> httpx.Response:
        edition = request.url.host.split(".")[0]
        params = dict(request.url.params)
        requests.append(params)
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
        page: dict[str, Any] = {"title": title, "extract": f"{title} " * (2 if title in SHORT else 9)}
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
