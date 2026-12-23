"""The passports' check (`tools/compose/passports.py`) on a corpus of both layers with a run: it agrees with what the
refreshes wrote, also where the stored rows are cut, and counts each planted fault under its own rule."""

from typing import Any

import passports
import pytest
from descriptiontest import CONFIG, DEMO, described, detected, grown
from graphtest import schedule
from ig_description import communities
from pgtest import connect, needs_database

pytestmark = needs_database
FAULT = "UPDATE description.passports SET {} WHERE node_ref = (SELECT min(node_ref) FROM description.passports {})"
MORE = "entity_profile = jsonb_set(entity_profile, '{labels,0,entities}', '99')"
FAULTS = {
    "concepts_differing": FAULT.format(MORE, "WHERE node_ref LIKE 'concept:%'"),
    "communities_differing": FAULT.format(MORE, "WHERE node_ref LIKE 'community:%'"),
    "without_a_passport_of_the_bound_profile": FAULT.format("passport_profile = 'passport:other@0'", ""),
    "of_no_live_node": """
        INSERT INTO description.passports SELECT (jsonb_populate_record(p, '{"node_ref": "concept:999"}')).*
        FROM description.passports p LIMIT 1""",
}
BROKEN = dict.fromkeys(FAULTS, 0)


@pytest.mark.parametrize("cap", [5000, 1])
def test_it_agrees_with_the_refreshes_and_counts_each_planted_fault(url: str, growth: str, cap: int) -> None:
    given: dict[str, Any] = {"entities": CONFIG["entities"] | {"kept_per_node": cap}}
    grown(url, 4, analytics=dict(DEMO["config"]), passport=CONFIG | given)
    for step in (described, detected):
        assert step(url)
        schedule(url)
    assert described(url, communities.JOB)
    right = passports.read(url, "c")
    assert right["concepts"] > 2 and right["communities"] > 2 and right["most_entities_of_a_concept"] > 1
    assert right["communities_capped"] == (right["communities"] if cap == 1 else 0)
    assert {rule: right[rule] for rule in FAULTS} == BROKEN
    if cap == 1:  # a cut community's figures are lower bounds, which no rule reads
        return
    for rule, fault in FAULTS.items():
        with connect(url) as admin:
            before = admin.execute("CREATE TEMP TABLE kept AS SELECT * FROM description.passports").rowcount
            admin.execute(fault)
            found = passports.read(url, "c")
            assert {r: found[r] for r in FAULTS} == BROKEN | {rule: 1}, rule
            admin.execute("DELETE FROM description.passports")
            assert admin.execute("INSERT INTO description.passports SELECT * FROM kept").rowcount == before
            admin.execute("DROP TABLE kept")
