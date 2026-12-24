"""A service's default profile sets (09 §3.1): its `profiles.json`, and its `live.json` where it has one."""

import functools
import json
import sys
import unicodedata
from importlib.resources import files
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

SETS = ("profiles.json", "live.json")
LANGUAGE = ("tag", "name", "script")
VERSIONS = (1, 2, 3)  # of a summary profile's prompt, as this release generates them (06 §3.2)
OPTIONS = {"part_selection": ("largest", "diverse"), "missing_parts": ("passport", "generate")}  # version 3's


@functools.cache
def scripts() -> frozenset[str]:
    """The scripts a text's letters can be read in: the first words of their Unicode names."""
    letters = filter(str.isalpha, map(chr, range(sys.maxunicode + 1)))
    return frozenset(unicodedata.name(letter, "?").split()[0] for letter in letters)


def refused(kind: str, config: dict[str, Any]) -> str | None:
    """Why a profile is not registered, or None (09 §3.2, PL-138): a `summary` profile's prompt is of a version this
    release knows, and one of version 3 names the one language of its texts, a `language` object with a `tag`, a `name`
    and a `script` that some letter has, and gives an option of its `context` a value it has (06 §3.2)."""
    if kind != "summary" or "prompt" not in config:
        return None
    prompt, language = config["prompt"], config.get("language")
    version = prompt.get("version") if isinstance(prompt, dict) else None
    if type(version) is not int or version not in VERSIONS:  # neither 3.0 nor true
        return f"a summary profile's `prompt.version` is one of {VERSIONS}, not {version!r}"
    if version < 3:
        return None
    if not isinstance(language, dict) or not all(isinstance(language.get(k), str) and language[k] for k in LANGUAGE):
        return f"a summary profile of version {version} needs a `language` with a `tag`, a `name` and a `script`"
    if language["script"].upper() not in scripts():  # no answer could pass: each node would cost two calls for nothing
        return (
            f"`language.script` is the first word of its letters' Unicode names (`LATIN`), not {language['script']!r}"
        )
    context = config.get("context")
    for option, values in OPTIONS.items():  # any other value would be read as the first one, and nothing would say so
        if isinstance(context, dict) and (given := context.get(option, values[0])) not in values:
            return f"a summary profile's `context.{option}` is one of {values}, not {given!r}"
    return None


def profile_set(package: str, file: str = "profiles.json") -> list[dict[str, Any]]:
    """The profile set of `package` in its `file`: each profile's kind, name and configuration."""
    profiles: list[dict[str, Any]] = json.loads(files(package).joinpath(file).read_text(encoding="utf-8"))
    return profiles


def register(conn: psycopg.Connection[Any], package: str) -> list[str]:
    """Every default profile set of `package` registered, as the service's role (09 §3.1; idempotent: a profile is its
    content's hash); their ids, in the sets' order."""
    query = "SELECT pipeline.register_profile(%s, %s, %s)"
    return [
        conn.execute(query, (p["kind"], p["name"], Jsonb(p["config"]))).fetchall()[0][0]
        for file in SETS
        if file == "profiles.json" or files(package).joinpath(file).is_file()  # live.json where it has one
        for p in profile_set(package, file)
    ]
