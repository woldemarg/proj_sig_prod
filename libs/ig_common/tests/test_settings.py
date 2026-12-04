import dataclasses
import os
import pathlib
import subprocess
import sys

import pytest
from ig_common.settings import SettingsError, load


@dataclasses.dataclass(frozen=True)
class Example:
    database_url: str
    pool_size: int = 4
    debug: bool = False


def test_reads_prefixed_variables_and_keeps_defaults() -> None:
    assert load(Example, {"IG_DATABASE_URL": "postgresql://db", "IG_DEBUG": "true"}) == Example(
        "postgresql://db", 4, True
    )


def test_reports_every_bad_variable_and_never_its_value() -> None:
    with pytest.raises(SettingsError) as raised:
        load(Example, {"IG_POOL_SIZE": "hunter2", "IG_DEBUG": "maybe"})
    message = str(raised.value)
    assert "IG_DATABASE_URL is missing" in message
    assert "IG_POOL_SIZE is not a valid int" in message
    assert "IG_DEBUG is not a valid bool" in message
    assert "hunter2" not in message


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_a_blank_variable_counts_as_missing(blank: str) -> None:
    with pytest.raises(SettingsError, match="IG_DATABASE_URL is missing"):
        load(Example, {"IG_DATABASE_URL": blank})


def test_an_unsupported_field_type_is_reported_on_the_first_load_even_when_unset() -> None:
    @dataclasses.dataclass(frozen=True)
    class WithPath:
        folder: pathlib.Path = pathlib.Path(".")

    with pytest.raises(SettingsError, match="IG_FOLDER has an unsupported type"):
        load(WithPath, {})


def test_a_process_with_a_missing_variable_exits_naming_it() -> None:
    script = (
        "import dataclasses\n"
        "from ig_common.settings import load\n"
        "@dataclasses.dataclass\n"
        "class S:\n"
        "    database_url: str\n"
        "load(S)\n"
    )
    env = {key: value for key, value in os.environ.items() if not key.startswith("IG_")}
    done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 1
    assert "IG_DATABASE_URL is missing" in done.stderr
