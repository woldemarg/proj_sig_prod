"""Deployment configuration: `IG_*` environment variables, validated once at start-up (11 §4).

A service declares a frozen dataclass of `str`, `int`, `float` and `bool` fields and calls `load` before it does
anything else. A missing or unreadable variable stops the process and names the variable, never its value.
"""

import dataclasses
import os
import typing
from collections.abc import Callable, Mapping

if typing.TYPE_CHECKING:
    from _typeshed import DataclassInstance


class SettingsError(SystemExit):
    """Every missing or invalid variable at once; as a `SystemExit` it ends the process with status 1."""


def _bool(raw: str) -> bool:
    match raw.strip().lower():
        case "1" | "true" | "yes" | "on":
            return True
        case "0" | "false" | "no" | "off":
            return False
    raise ValueError(raw)


_PARSERS: dict[type, Callable[[str], object]] = {str: str, int: int, float: float, bool: _bool}


def load[T: DataclassInstance](cls: type[T], env: Mapping[str, str] = os.environ) -> T:
    """Build `cls` from `IG_` + the upper-cased field names; a blank variable counts as missing.

    Call it on the main thread: `SettingsError` on another thread ends only that thread.
    """
    hints = typing.get_type_hints(cls)
    values: dict[str, object] = {}
    errors: list[str] = []
    for field in dataclasses.fields(cls):
        name, kind = "IG_" + field.name.upper(), hints[field.name]
        parse = _PARSERS.get(kind)
        if parse is None:  # a declaration error: reported whether the variable is set or not
            errors.append(f"{name} has an unsupported type {kind}")
            continue
        raw = env.get(name, "")
        if not raw.strip():
            if field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING:
                errors.append(f"{name} is missing")
            continue
        try:
            values[field.name] = parse(raw)
        except ValueError:
            errors.append(f"{name} is not a valid {kind.__name__}")
    if errors:
        raise SettingsError("invalid configuration: " + "; ".join(errors))
    return cls(**values)
