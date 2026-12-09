# Stage 7 gate: passports and reconciliation (WP7.5)

Question ([12 Stage 7](../ssd/12-implementation-roadmap.md)): does every active concept and every community of the
current run get a passport without a language model, kept current as epochs and runs follow one another? Do the
summaries' states follow the graph's changes, a planted merge and split included? Does it all recover from a stopped
process?

## Verdict

**Stage 7 passes its gate.**
- Criteria 1, 2 and 5 of
  [06 §10](../ssd/services/06-description-reconciliation-ssd.md#10-testing-and-acceptance-criteria) and the
  stage's test rows have tests. Criteria 3 and 4 and the rows that need the summary endpoint, the gateway or
  pre-warming belong to Stage 8.
- CI runs those tests on generated texts. The parity workflow also runs the reference corpus through the Compose
  project to the passports of its run on the eighth epoch (`tools/compose/demo.py`), from the text-free fixture.
- On the stack, with the reference corpus's texts and the LLM gateway's container stopped: each of the 387 active
  concepts and each of the 29 communities of the current run on the eighth epoch has a passport, no other node has one,
  and each stream's newest passports event is on that epoch and run. A second run on the same stack imports nothing and
  checks again. Those are the gate's numbers, before the owner's decisions; under the decided profile the run has 31
  communities, each with its passport ([below](#after-the-owners-decisions)).

**The owner's decisions** (2026-12-08, PL-77; [below](#after-the-owners-decisions)):
- **The default analytics profile**, open since the [Stage 6 gate](stage6-communities.md#the-grid-for-the-default):
  level-2 resolution 0.5, the rest as started.
- **Short terms in the passport profile** ([below](#what-the-sample-shows)): to be improved. A gram that holds a word
  of fewer than `terms.min_letters` letters (2 in the default) is no longer counted, and a markup command is no word.
- **Pre-warming after a run that is no longer current** (WP8.6). A community job whose run a later run has
  superseded still emits its passports event, and Stage 8 enqueues a paid pre-warm after every such event: the
  pre-warm job generates nothing for a run that `runs_v1` does not hold as current.

**Whether the passports read well:** well enough for now, the owner answered at the Stage 9 gate (2026-12-09,
[Stage 9 report](stage9-mind-map.md#verdict)). A passport holds the corpus's own words: its top terms, entity
forms and the beginnings of its representative chunks. A sample of them cannot be committed, since the repository's
documents carry no topic words (AGENTS). `demo.py` writes it where `IG_PASSPORT_SAMPLE` names a file, outside the
repository; this report gives only counts.

## Acceptance criteria

| Criterion | Where it is proven |
|---|---|
| 06 §10.1 every active concept and community has a passport, and each stream's newest passports event is on the epoch or run, or a later one (PL-58) | `tests/test_description_concepts.py::test_every_active_concept_gets_the_passport_of_its_member_chunks`; `tests/test_description_communities.py::test_the_join_waits_for_the_concept_passports_and_every_community_gets_its_passport`; `tests/test_dual_pipeline.py`, first test; `tools/compose/demo.py` on the stack |
| 06 §10.2 the same with no `summary` profile bound and no gateway | the tests bind no `summary` profile and start no gateway; `demo.py` binds none and stops the gateway's container |
| 06 §10.5 one planted merge and one planted split produce exactly the transitions of 06 §7.3 | `tests/test_description_communities.py::test_a_planted_merge_and_a_planted_split_make_the_lineage_and_the_summaries_06_names`, through the real analytics and description jobs under the demo profile (below); every row of 06 §7.3's table on planted runs: `::test_each_lineage_event_does_to_the_summaries_what_06_says` |
| Unit rows: the term weight, medoid selection, the sketch's estimate | `services/description/tests/test_passport.py` |
| Unit rows: the tables of 06 §7.2 and §7.3, a case per row | `tests/test_description_concepts.py::test_each_change_of_the_table_and_a_node_no_epoch_touched_keeps_its_passport`; `tests/test_description_communities.py::test_each_lineage_event_does_to_the_summaries_what_06_says` |
| Integration rows (PL-58) | `tests/test_description_concepts.py` (a merged concept, `term_totals` after every test, a concept of an unpublished batch); `tests/test_description_communities.py` (a community a run without its own job retired, a level's totals after two runs and after a replacement of every community) |
| Contract rows: the event and the two read contracts | `tests/test_description_contracts.py`, `tests/test_database.py`; every job test's worker validates its event against its schema |
| Resilience row (PL-53) | `tests/test_dual_pipeline.py`, first test (below) |
| End-to-end row, Stage 7's half: epoch → concept passports, run → community passports | `tests/test_dual_pipeline.py`; `tools/compose/demo.py`. Pre-warmed summaries and the summary request follow in Stage 8 |

## The planted merge and split

Texts without names give the supergraph no entity term, so its edges are the planted related pairs alone. The first
epoch plants three related pairs and a clique of six concepts; the next one joins the pairs into one clique of six and
cuts the six into three pairs. Under the demo profile the real analytics jobs then find, at each level, one merge of
the three pairs and one split of the six: each predecessor and successor share a third of their union (below `theta`
0.5), and the smaller lies wholly within the larger (`containment` 0.5). Every other community continues. The real
community refresh closes the summaries of the eight ended communities, four at each level, keeps the continued ones
`fresh` but one whose summary was made over a member it never had, which turns `stale`, removes the ended passports
and gives each community of the second run the passport its members' parts sum to.

## The resilience run

`tests/test_dual_pipeline.py` grows three batches through the real handlers of both graph branches, the entity
service, analytics and the description service, with three description workers. Beside the stops of Stages 3 and 6,
the concept refresh of the first epoch stops after its first node and a community refresh after its first level; each
lease runs out and another worker resumes the job. The run ends with a passport for every active concept and every
community of the current run and every job `succeeded` (PL-53: how many refresh jobs run depends on timing).

## The reference corpus through the stack

`tools/compose/demo.py` on a fresh Compose project, with `IG_REFERENCE_JOURNAL`: corpus `demo` bound to the parity
profiles, the analytics `demo` profile and the default passport profile, no `summary` profile, and the LLM gateway's
container stopped before the import.

| Level | Active nodes | With a passport |
|---:|---:|---:|
| 0 (concepts) | 387 | 387 |
| 1 | 18 | 18 |
| 2 | 11 | 11 |

Passports of other nodes: none. A second run of `demo.py` on the same stack imports nothing and finds the same. The
import sealed the eight batches together, and one run, on the eighth epoch, covered them: 29 births. How many runs
cover a load depends on timing (PL-53). On an earlier stack run of this branch two runs did, the last recording 5
births, 3 deaths, 4 expansions and 20 continuations against the first. Only the last got a community job there: the
join enqueues the newest run, and the close of decision 14 takes care of what the earlier one retired (PL-58).

The refresh jobs' time per node they updated:

| Job | Jobs | Nodes updated | Per node |
|---|---:|---:|---:|
| `description.refresh_concepts` | 2 | 561 | 28.0 ms |
| `description.refresh_communities` | 1 | 29 | 121.2 ms |

The first concept job brought the passports to the sixth epoch (358 nodes), and the second to the eighth (203 nodes,
those the two later epochs changed), so the nodes updated outnumber the active concepts.

## What the sample shows

The sample in `IG_PASSPORT_SAMPLE` holds the five largest nodes of each level. Levels 1 and 2 read as their
subjects: content words and names, and representative chunks that open on the subject. The largest concepts are
another matter: they gather chunks that are mostly formulas, and their top terms are single letters, digits and a
markup word. Over every passport, as counts:

| Nodes | Passports | Top terms | Single characters or digits | Passports led by one | Passports with half or more |
|---|---:|---:|---:|---:|---:|
| concepts | 387 | 3,096 | 64 (2.1 %) | 10 | 4 |
| communities | 29 | 232 | 22 (9.5 %) | 3 | 2 |

A minimum term length and a rule against terms of digits only would remove them. That is a change of the passport
profile, which a corpus cannot rebind once it holds a passports event (decision 3), so it is the owner's call
before a corpus is built for the map: no gate of this milestone measures it.

## After the owner's decisions

PL-77 (WP7.5a): the demo analytics profile's level-2 resolution is 0.5, and the default passport profile's
`terms.min_letters` is 2. A word of digits only has no letters, so the one bound covers both rules the owner asked
for, and a letter with an underscore as well. Beyond the proposal, a markup command (a backslash and ASCII
letters) is no word: the formula-heavy nodes' terms were led by such command names as much as by single letters.
`demo.py` on a fresh Compose project, run twice, both exit 0:

| Level | Active nodes | With a passport | Largest, concepts |
|---:|---:|---:|---:|
| 0 (concepts) | 387 | 387 | — |
| 1 | 18 | 18 | 80 |
| 2 | 13 | 13 | 160 |

Passports of other nodes: none. The structural markers are again those of the prototype. One run on the eighth epoch
covered the load (31 births); the concept refresh took 2 jobs, 387 nodes, 24.8 ms per node, the community refresh 1
job, 31 nodes, 71.1 ms per node.

| Nodes | Passports | Top terms | With a word of fewer than two letters | With a word the texts also write as a markup command | Passports led by one |
|---|---:|---:|---:|---:|---:|
| concepts | 387 | 3,096 | 0 | 22 (0.7 %) | 1 |
| communities | 31 | 248 | 0 | 6 (2.4 %) | 2 |

The last two columns count common words that the texts also use as command names, from ordinary sentences: a
command itself never reaches the counts. In the new sample the largest concepts read as their subjects, where single
letters and digits led them before. Left: an environment's name written in braces after a command (`\begin{…}`)
still counts as a word; one appears in the sample.

## What is left to later stages

- Criteria 3 and 4 of 06 §10, the summary endpoint and its events, the gateway's failure rows, pre-warming: Stage 8.
- A sample of passports per language before a `summary` profile is adopted (06 §12, D-2): Stage 8, from the sample
  above.
