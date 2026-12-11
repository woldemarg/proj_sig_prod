"""A service's default profile sets (09 §3.1): its `profiles.json`, and its `live.json` where it has one."""

import json
from importlib.resources import files
from typing import Any

import psycopg
from psycopg.types.json import Jsonb

SETS = ("profiles.json", "live.json")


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
