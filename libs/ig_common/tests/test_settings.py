import pydantic
import pytest
from ig_common.settings import Settings, SettingsError, load


class Example(Settings):
    database_url: str
    pool_size: int = 4
    poll_seconds: pydantic.PositiveFloat = 0.5


def test_reads_prefixed_variables_and_keeps_defaults() -> None:
    loaded = load(Example, {"IG_DATABASE_URL": "postgresql://db", "IG_POLL_SECONDS": "2", "OTHER": "x"})
    assert loaded == Example(database_url="postgresql://db", pool_size=4, poll_seconds=2.0)


def test_reports_every_bad_variable_and_never_its_value() -> None:
    with pytest.raises(SettingsError) as raised:
        load(Example, {"IG_POOL_SIZE": "hunter2", "IG_POLL_SECONDS": "half"})
    message = str(raised.value)
    assert "IG_DATABASE_URL is missing" in message
    assert "IG_POOL_SIZE is invalid: Input should be a valid integer" in message
    assert "IG_POLL_SECONDS is invalid: Input should be a valid number" in message
    assert "hunter2" not in message and "half" not in message


@pytest.mark.parametrize("value", ["0", "-1"])
def test_a_value_outside_its_bounds_stops_the_process(value: str) -> None:
    # a poll interval of zero would spin a loop against the database
    with pytest.raises(SettingsError, match="IG_POLL_SECONDS is invalid: Input should be greater than 0"):
        load(Example, {"IG_DATABASE_URL": "postgresql://db", "IG_POLL_SECONDS": value})


@pytest.mark.parametrize("blank", ["", " ", "\t"])
def test_a_blank_variable_counts_as_missing(blank: str) -> None:
    with pytest.raises(SettingsError, match="IG_DATABASE_URL is missing"):
        load(Example, {"IG_DATABASE_URL": blank})
