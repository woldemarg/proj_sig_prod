"""A service's default profile set (09 §3.1)."""

import json
from importlib.resources import files
from typing import Any

import psycopg
from psycopg.types.json import Jsonb


def register(conn: psycopg.Connection[Any], package: str) -> list[str]:
    """The default profile set of `package` (its `profiles.json`) registered, as the service's role (09 §3.1;
    idempotent: a profile is its content's hash); their ids."""
    profiles = json.loads(files(package).joinpath("profiles.json").read_text(encoding="utf-8"))
    query = "SELECT pipeline.register_profile(%s, %s, %s)"
    return [conn.execute(query, (p["kind"], p["name"], Jsonb(p["config"]))).fetchall()[0][0] for p in profiles]
