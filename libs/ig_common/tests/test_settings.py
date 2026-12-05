import dataclasses
import pathlib

import pytest
from ig_common.settings import SettingsError, load


@dataclasses.dataclass(frozen=True)
class Example:
    database_url: str
    pool_size: int = 4
    ratio: float = 0.5


def test_reads_prefixed_variables_and_keeps_defaults() -> None:
    assert load(Example, {"IG_DATABASE_URL": "postgresql://db", "IG_RATIO": "2"}) == Example("postgresql://db", 4, 2.0)


def test_reports_every_bad_variable_and_never_its_value() -> None:
    with pytest.raises(SettingsError) as raised:
        load(Example, {"IG_POOL_SIZE": "hunter2", "IG_RATIO": "half"})
    message = str(raised.value)
    assert "IG_DATABASE_URL is missing" in message
    assert "IG_POOL_SIZE is not a valid int" in message
    assert "IG_RATIO is not a valid float" in message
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
