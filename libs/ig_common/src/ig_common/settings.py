"""Deployment configuration: `IG_*` environment variables, validated once at start-up (11 §4).

A service declares a `Settings` subclass, whose fields carry their types and bounds, and calls `load` before it does
anything else. A missing or invalid variable stops the process and names the variable and the rule it breaks, never
its value. What a process loaded is its effective configuration, which its diagnostics report; a field declared
`Secret` is left out of it.
"""

import os
from collections.abc import Mapping
from typing import Annotated, Any

import pydantic

Seconds = Annotated[float, pydantic.Field(gt=0, allow_inf_nan=False)]  # a wait: `Event.wait` refuses infinity
Port = Annotated[int, pydantic.Field(ge=0, le=65535)]  # 0: any free port
Secret = Annotated[str, pydantic.Field(exclude=True, repr=False)]  # a credential, or a URL that carries one (11 §4)
EFFECTIVE: dict[str, Any] = {}  # every setting this process loaded, but its secrets


class SettingsError(SystemExit):
    """Every missing or invalid variable at once; as a `SystemExit` it ends the process with status 1."""


class Settings(pydantic.BaseModel):
    """Each field is read from `IG_` + its upper-cased name."""

    model_config = pydantic.ConfigDict(frozen=True)


def load[T: Settings](cls: type[T], env: Mapping[str, str] = os.environ) -> T:
    """`cls` from its variables; a blank variable counts as missing.

    Call it on the main thread: `SettingsError` on another thread ends only that thread.
    """
    values = {name: raw for name in cls.model_fields if (raw := env.get(_variable(name), "")).strip()}
    try:
        loaded = cls.model_validate(values)
    except pydantic.ValidationError as invalid:  # its messages name the rule, never the input
        errors = [
            f"{_variable(str(e['loc'][0]))} " + ("is missing" if e["type"] == "missing" else f"is invalid: {e['msg']}")
            for e in invalid.errors()
        ]
        raise SettingsError("invalid configuration: " + "; ".join(errors)) from None
    EFFECTIVE.update(loaded.model_dump(mode="json"))
    return loaded


def _variable(field: str) -> str:
    return "IG_" + field.upper()
