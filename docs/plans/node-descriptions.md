# A1–A2 Node descriptions

The milestone's plan, approved by the owner on 2026-12-23.

## Context

The map tells what a node is by its top terms and, on request, by a short summary written from a few representative
passages (summary profile version 2). Two things are missing, for an analyst and for the agent designed in
`docs/agent`:

- **entity statistics per node**: which types of names a domain holds, and which names are its own;
- **a description that explains the grouping**: what the node is about, what joins its parts, what its sources leave
  out, with sources that can be followed, in one language per corpus, written on demand and cached.

The design is `docs/agent/02-node-descriptions-ssd.md` (increments A1 and A2 of `docs/agent/06-roadmap.md`). This
milestone builds it: A1 the passport's entity profile (no model), A2 descriptions of version 3 (one model call per
node by default; the pyramid as a profile option).

**Outcome.** A corpus bound to the new passport profile shows entity counts and leading names on every node. Bound to
a version 3 summary profile it shows a title and a lead on its domains after a pre-warm of one call a domain; any
other node is described in one call when first opened, then served from cache.

**What the agent gets when it is built.** Its `map` card is `GET /map` with `lead`, `entity_counts` and `documents`.
Its `describe` tool is the node's stored row: the text, `sources` with their titles, `upgradable`; `coverage` is the
sum of the sources' shares, which the tool adds up. A cold node costs one call, which is what the tool's wait is
sized for.

## Decided by the owner (2026-12-23)

| Question | Decision |
|---|---|
| `repassport` | built in A1, so both gates run on the lifelong corpus as it stands |
| Language | the repository ships an English version 3 profile; the gate's corpus is bound to a Ukrainian one |
| `docs/agent` | committed as the milestone's first, docs-only pull request |
| Run | full run; stop for the owner at the A1 gate and at the A2 gate |

Approving this plan also accepts decisions AG-4 and AG-5 of `docs/agent` (today "Proposed") as the basis of the
build, and the model spend of the A2 gate stated under decision 14.

## What the code says (read on `develop` @ `09d6141`)

- **Nothing reads `prompt.version`.** Version 2 is recognised by `"children" in context`
  (`ig_description/generate.py`). No profile is validated anywhere: the coordinator stores any JSON.
- **Every campaign ends on an epoch.** `scheduler._campaign_pass` closes on `event_type == EPOCH`; `start_campaign`
  demands a `growth` profile and a batch event; a kind without its own branch in `_campaign_jobs` falls through to a
  structural sweep. A `repassport` built by adding the kind alone would never close and would freeze the corpus.
- **The refresh handlers would write nothing on a quiet corpus.** `concepts.NODES` selects changed concepts and the
  repair's; `communities.done()` skips a level already on the run's basis.
- **A community passports event derives two jobs**: `navigation.build_layout`, and `description.prewarm` once the
  corpus is settled and a `summary` profile is bound (`rules.RULES`). A job's key holds its type, corpus, scope,
  profile and campaign, so a run that never had its pre-warm gets one from any later such event.
- **The layout does not read passports**: it packs the run's communities, members and member counts
  (`ig_navigation/layout.py`), and a layout already `ready` completes its job without work.
- A rebind publishes no event, so it derives no job.
- **A community's entities are today the sum of each concept's top five.** `node_entities` closes that gap (ND-2).
- **A view column lives in five places that tests hold equal**: the migration, document 10 §8 (column order),
  navigation's `api.READS`, the pydantic model with its explicit select, and the contract YAML.
- **Tests assume exactly two shipped description profiles**, and `profiles.json` must equal the JSON blocks of 06.
- **The stub model's summary must pass validation**, or the stub stack and CI's end-to-end run break.
- Description's `/metrics` is empty; `ig_common.http` serves gauges as `(family, corpus_id, value)` samples.

## Measured for this plan (2026-12-23, the lifelong corpus, read-only)

Two questions the corpus can answer: whether counts summed from concepts can rank a
community's names, and what a campaign's closing event would start. Measured from the contract views and the
journal:

| Question | Result |
|---|---|
| Concepts over the specification's cap of 200 stored entities | 370 of the 1,172 that mention an entity (21 of the 1,193 active concepts mention none); a concept holds a median of 80 distinct entities, 778 at the 90th percentile, 4,993 at most |
| What a cap of 200 does to a community's count of distinct entities | 16 of 20 domains and 47 of 63 communities read `capped`; a domain shows 68 % of its entities at the median, 31 % at the 10th percentile, 23 % at the worst |
| The same at 1,000 and at 5,000 | 97 % at the median and 63 % at the worst; at 5,000 nothing is cut |
| Rows of `node_entities` | 120,082 at 200; 336,204 with nothing cut. For scale: 182,849 mention links, 247,595 rows of `node_terms` today |
| A domain's eight leading names, built (summed count × `of_item`) against exact (distinct chunks) | 7 of 8 shared at the median, 4 at the least; at level 1, 6 of 8 |
| The same per entity type, five names | 4 of 5 at domains, 3 of 5 at level 1 |
| Names among the eight with half or more of their mentions in the domain | 7 built, 7 exact |
| Hub entities among the eight | 4 built, 3 exact |
| Leading names whose summed count exceeds the entity's degree | 6 of 8: a chunk counts once per concept it activates, about 2.1 times for these names |
| `mention_degree` against a count of current chunks with a mention link | equal for every entity |
| Pre-warm jobs in the corpus's journal | none, ever: its 48 fresh summaries are all on demand (2 failed). The corpus is settled now (epoch through batch 63, newest sealed 63), so the next community passports event would derive its first pre-warm |
| Open jobs | one dead document job, which a campaign's quiet check leaves out |

Four consequences, taken below:

- **A `repassport` that closed as the built campaigns do would have called the model at the A1 gate.** Its closing
  event, read as normal work, derives this corpus's first pre-warm: the 37 nodes version 2 selects, less those
  already fresh, written by a campaign that was asked to recompute passports. Decision 9 closes it without deriving
  anything.
- **The cap starts at 5,000, not 200** (decision 4). At 200 the headline figure of A1, a domain's entities by type,
  is a third short at the median, and criterion 2 would apply to four domains of twenty.
- **The rank stays `chunks × of_item`** (decision 3). It leads with names that live in the node, built or exact.
  `chunks × specificity` leads with 5 hubs and 6 own names of 8.
- **The specification's table of leading names is corrected by A0.** Its first figures divided by an entity's summed
  count, not by the degree the text defines. As defined, this rank leads with 4 hubs and 7 own names of 8. A0 also
  says that `of_item` saturates above a concept.

## Design decisions fixed before coding

1. **Mechanics.** GitHub milestone "A1–A2 Node descriptions", one epic, one issue per work package (Ukrainian), one
   branch `nd/<id>-<slug>` and one PR per issue (English), a chain into `develop`: each PR based on `develop`, the
   next branch built on the previous, rebased after each merge. Two pairs may run side by side, since they touch
   different services: A1.3 and A1.4 both branch from A1.2; A2.4 may branch from A2.2 beside A2.3. The one file
   each pair shares is the status table of `docs/ssd/12-implementation-roadmap.md` §2, a one-line rebase for the
   second PR. The plan is copied to `docs/plans/node-descriptions.md`; the gates report in
   `docs/reports/node-descriptions.md`.
2. **Two migrations.** `0039_description_entity_profile.sql` (A1.1) and `0040_description_summary_sources.sql`
   (A2.1). View columns are appended with `CREATE OR REPLACE VIEW`; no explicit grants (default privileges cover
   them, and a test checks for exactness); no partitioning. Description's `SCHEMA_VERSION` goes 30 → 39 → 40.
   `repassport` needs no migration: the campaigns' CHECK names the kind already.
3. **One statement feeds both entity lists; one rank.** `concepts.ENTITIES` is widened (every anchor status, `label`,
   `mention_degree`); `top_entities` filters bridging anchors in code and stays as it is. The profile's arithmetic
   is a pure function in `passport.py`. A name's rank is `chunks × of_item`, with `of_item` the node's count over the
   entity's `mention_degree`, 1 at most: exact for a concept, an overestimate above it (measured above). Hubs are not
   filtered out: 154 of the 218 have half their mentions in one domain.
4. **Shipped profiles.** Passport `default` gains `entities.kept_per_node` **5,000** and `entities.per_label` 5 in
   A1.1: new corpora bind it, existing ones reach it by `repassport`. The cut and `capped` stay, as the bound for a
   corpus far larger than this one. A version 3 summary profile ships from A2.1 as a third entry, `summary:v3`,
   registered on every stack and bound by none; **the gate's PR promotes it to `default` on the owner's word**, or
   removes it. Reason: under version 3 a corpus's texts are in the profile's language, where version 2 follows the
   passages, so the default must not change before the owner has read the sample.
5. **Explicit dispatch.** `generate.context()` reads `prompt.version` once: 3 goes to the new module, anything else
   takes today's path untouched (ND-12).
6. **One new module**, `ig_description/sources.py`: the context of a topic and of a community, each one function,
   with their pure helpers (choice of sources, joining of extracts, shared and rest lists, the choice of parts by
   `context.part_selection`). Version 3's validation sits beside `valid()` in `generate.py`.
7. **One ranking of a node's documents, shared.** `DOCUMENTS` moves from `ig_navigation.served` to the shared
   library (a new module `ig_common/documents.py`), as Descriptions §11 says, and gains one column: the document's
   current chunks, which the floor reads. Navigation calls it as today; description calls it for the concept and
   chooses the sources in code. The sources of a topic's description are then the head of the list its documents
   panel shows, retired chunks included, by construction. The chosen documents' member chunks, with offsets and
   text, are a second small statement of description's: a read, not a ranking.
8. **Registration refuses a broken profile.** `register_profile` in the coordinator: a `summary` profile with
   `prompt.version` ≥ 3 needs a `language` object with `tag`, `name` and `script`. Description fails closed
   (`profile_mismatch`) on such a config registered around the endpoint.
9. **`repassport`**:
   - *start*: needs a bound `passport` profile and a concept-scope passports event (no `growth`, no batch event);
     enqueues one `description.refresh_concepts` job under `to_profile`, scope `corpus` with the campaign's id, input
     `{epoch}`, on the normal ordering key at its highest sequence, as `restructure` does;
   - *concept refresh*: `NODES` gains a fourth select, **active concepts whose passport is of another profile than
     the job's**. No flag: in ordinary work the select is empty, and it heals a cancelled campaign at the next
     refresh. The repeat guard `ahead()` compares the profile with the basis;
   - *switch*: the concept-scope event rebinds `passport` (`KINDS["repassport"] = "passport"`) and, as an event of
     the campaign, derives `description.refresh_communities` for the served run; `done()` also requires the job's
     profile, so the levels are recomputed;
   - *close*: a closing rule per kind. `repassport` closes on the community-scope passports event, or on the
     concept-scope one when it derives no community job (no run, or analytics unbound). Its two jobs have then
     succeeded and their events are read;
   - **the closing event derives nothing.** An epoch that closes a campaign is new graph state, and what follows it
     is normal work. A passports event that closes a `repassport` is the same graph, run and members under other
     passports: it needs no layout (the layout does not read passports) and must start no pre-warm. It is not
     evaluated, and no later pass evaluates it: a campaign's events are skipped by the corpus's read;
   - a campaign's community job on a pruned run publishes its event with `nodes_updated` 0, so the campaign closes;
   - summaries are not touched: members did not move.
10. **`sources` is a stored jsonb column**, `[{ref, title, share, of_item?, as?}]`. `title` is the one the prompt
    gave the source: a document's title, a described part's title, the top terms of a part read as its passport. It
    is stored, so both ways a row is read (the view through navigation, the description API's answer) carry it with
    no join. **`upgradable` is computed in `summaries_v1`**: a `fresh` row of the bound profile with a source read
    `as: passport` whose own summary is now `fresh` under that profile. A rewrite stores that source as
    `description`, so a rewritten row is no longer `upgradable`.
11. **A mark in the text names a source, and nothing else.** The specification lets the last paragraph mark a listed
    part, which no stored field resolves: `sources` holds the described sources only, and acceptance 3 and the
    panel's links assume every mark is one of them. Listed parts and neighbours are named in the `Links:` line, as
    today. Validation: a mark outside `1..k` is a miss and takes the repair. The prompt does not invite the miss:
    only sources are shown as `[n]`; the other parts and the neighbours continue the numbering as `n.`, the form
    version 2 already gives them, and the system text says that brackets are for sources and that another part's
    number belongs in the `Links:` line.
12. **Check counts go into the row's `usage`** (jsonb, no column): language misses, mark misses, number-check
    misses. `/metrics` serves gauges from stored rows through the existing sample helper: generations by level,
    parts read as a description and as a passport, capped concepts.
13. **The stub's summary text is valid under both versions** (three short paragraphs, mark `[1]`, 400 to 1,200
    characters, Latin), from A2.1. On a stub stack a profile of another script fails its language check, which is the
    check working; 08 and the README say so. A second stub text is not built.
14. **Model spend.** The `summary` route's configured model, the one summaries already use; the key by reference,
    never printed. The A2 gate is capped by the request ledger at **1,500 requests, about 3 USD** at that model's
    price (estimate: 320 requests, 0.5 USD). A higher need stops and asks.
15. **Gate corpus: a copy of the lifelong corpus's database** in a Compose project of its own, built from the
    milestone branch. The lifelong stack is read once, by a dump, and not otherwise touched. No embedder or
    extractor is needed: `repassport` and descriptions read the database only.
16. **The sample holds corpus text and stays outside the repository**; reports give counts and codes only.
17. `lead` on the map is the first paragraph of a row that has `sources`; a version 2 row gives none.

## Work packages

| # | Id | Task | Type | Size |
|---|---|---|---|---|
| 0 | A0 | Design set aligned and committed; plan; roadmap row | docs | S |
| 1 | A1.1 | `node_entities` and a concept's entity profile | migration + code | M |
| 2 | A1.2 | A community's entity profile | code | S |
| 3 | A1.3 | `repassport` campaign | code | M |
| 4 | A1.4 | The model-free card on the map, the profile in the panel (branches from A1.2; does not wait for A1.3) | code | S |
| 5 | A1.5 | **A1 gate** and report. Stop for the owner | measurement | S |
| 6 | A2.1 | Version 3 frame; a topic's description | migration + code | L |
| 7 | A2.2 | A community's and a domain's description | code | L |
| 8 | A2.3 | Staleness of sources; the pre-warm | code | M |
| 9 | A2.4 | Lead on the map; sources, coverage and upgrade in the panel (may branch from A2.2, beside A2.3) | code | M |
| 10 | A2.5 | The `generate` option and `progress` | code | M |
| 11 | A2.6 | **A2 gate**, report, the default profile. Stop for the owner | measurement | M |
| 12 | A2.7 | After the gate (owner, 2026-12-24): a domain reads its parts' first paragraphs; a listed node's title in place of its number | code + measurement | S |
| 13 | A2.8 | Version 3 is the default of new corpora (owner, 2026-12-24) | code | S |
| 14 | A2.9 | A node its sources cover whole is not asked what they leave out: one of three rules not met, the owner decides; communities described before the domains, measured and not taken (owner, 2026-12-24) | code + measurement | S |

### A0. Design set aligned and committed; plan; roadmap row

- Commit `docs/agent` (eight documents) with what this plan changes in it, so that the design and the build agree:
  - 02 §3.1, §4.2, §4.4, §11.1: `entities.kept_per_node` 5,000, with the measurement above;
  - 02 §9 (Scalability): the table's size restated for the shipped cap. A bounded number of rows per concept is
    then 500 million at a hundred thousand topics at the most, not 20 million; in fact the rows are bounded by three
    times the mention links (a chunk activates three concepts at most), and measured at 336,204 for the 1,172 concepts
    that mention an entity.
    The cap stays a profile parameter, and the community refresh's time at Stage 5 is measured against this bound;
  - 02 §4.3: the corrected table of leading names, and `of_item` above a concept stated as an overestimate;
  - 02 §5.1, §5.5 (the system text and the template's numbering), §5.6: a mark names a source only (decision 11);
  - 02 §5.7 and 01 §5.2: `sources[].title`; `coverage` as the sum the reader makes (decision 10);
  - 02 §6.2: a pre-warm is derived only when a run's passports find the corpus settled, so a corpus that never
    settles has none (see Risks);
  - 06 §3 (A1): a `repassport`'s closing event derives no job (decision 9);
  - 06 §4 and the README's decision table: AG-4 and AG-5 accepted, `repassport` in A1, the language choice.
  02 §11 stays as it is: the documents' ranking moves to the shared library (decision 7).
- Add `docs/plans/node-descriptions.md` and the milestone's row in `docs/ssd/12-implementation-roadmap.md` §2.
- Check: `check.py contracts`; the links and anchors of `docs/agent` (it lies outside the name checker's root, and
  stays outside: it names what is proposed, not what is built).

### A1.1 `node_entities` and a concept's entity profile

- Migration 0039: table `description.node_entities (corpus_id, node_ref, entity_id, chunks)`, primary key in that
  order; column `passports.entity_profile jsonb`; `passports_v1` gains it after `updated_at`.
- `passport.py`: `entity_profile(rows, size, per_label)` (labels by entities; a label's exact `entities` and
  `chunks`, counted before the cut; `density`; `top` by `chunks × of_item`) and the cut to `kept_per_node` (highest
  counts, ties to the lower id). Reuse `passport.kept` if it fits.
- `concepts.py`: widened `ENTITIES`; `stored()` also replaces the node's `node_entities` rows in the same
  transaction, under `LOCK`, behind `ahead()`; `removed()` deletes them; `PASSPORT` writes the profile. A profile
  without `entities.kept_per_node` writes no profile and clears the rows.
- The column's five places: document 10 §8, navigation `api.READS`, `api.Passport` with `api.PASSPORT`,
  `description.openapi.yaml` `Passport`; `profiles.json` with the JSON block of 06 §3.1.
- Docs: 06 §3.1, §5, §7.2; a decision row in the traceability matrix (from PL-135).
- A concept without a mention stores the empty profile (`entities` 0, no label), not null.
- Tests: unit, a hand-built node and one without a mention (`services/description/tests/test_passport.py`); integration, criterion 1 on the
  fixture corpus, the profile against a count made from the contract views, and the lease-loss cases for the new
  rows (`tests/test_description_concepts.py`, helpers of `tests/descriptiontest.py`).

### A1.2 A community's entity profile

- `communities.py` `levelled()`: one grouped statement per level sums the member concepts' `node_entities` and joins
  `label`, the canonical form and `mention_degree` once for the level, not per community; the profile by the same
  `passport.entity_profile`; `capped` when a member concept stores fewer entities than it held. `top_entities` of a
  community stays as it is.
- Docs: 06 §7.3.
- Tests: unit, a sum with and without a capped member; integration, criterion 2 (`test_description_communities.py`).

### A1.3 `repassport` campaign

- `ig_coordinator/api.py`: `CAMPAIGNS["repassport"]`, the start checks and the job of decision 9, a branch of its own
  in `_campaign_jobs`. `scheduler.py`: `KINDS`, and in `_campaign_pass` the closing rule per kind, with a
  `repassport`'s closing event left unevaluated. `ig_description/concepts.py` (`NODES`, `ahead`), `communities.py`
  (`done`, the pruned run).
- Docs: 09 §6 and §8 (the table row, rule 2 without `growth` for this kind, rule 4 "its closing event", and that a
  `repassport`'s closing event derives no job, with the reason; Stage 5 no longer named); 10 §6.2 (`pipeline.campaign.completed.v1`: "the campaign's closing event");
  `coordinator.openapi.yaml` (the endpoint's text); 12 (the Stage 5 line); module docstrings.
- Tests: `tests/test_campaigns.py` gains description stubs whose payloads validate against `events.schema.json`,
  and `repassport` joins the parametrised main test; closes with a run, and without one **in the single pass that
  reads the concept-scope event**: it rebinds, finds no community job to derive and closes, waiting for no further
  event; cancel before the switch;
  a crash in the closing pass; a second campaign refused while one is open; the preconditions. **With a `summary`
  profile bound, a settled corpus and no earlier pre-warm job of the run (the lifelong corpus's state), the campaign
  closes having created its two jobs and no other: no `description.prewarm`, no `navigation.build_layout`, then or
  at the next pass.** One end-to-end test with the real handlers, after `tests/test_regrow.py`: every passport on
  `to_profile`, the corpus rebound, no summary's state changed (a summary written after the run included: the
  community refresh applies the run's lineage again), the fake gateway called by nobody, a retried job writes
  nothing twice.

### A1.4 The model-free card on the map, the profile in the panel

- `ig_navigation/served.py` `MAP`: `entity_counts`, `{label: {entities, density, top?}}`, with `top` for the node's
  **three leading types only, three names each**, as forms (Toolset §5.1): the card of a whole level stays small.
  The whole profile is in the node's details. `documents`: the titles of the documents of `medoid_chunks`, three at
  most, from `ingestion_api.documents_v1`, which navigation reads already. `api.MapNode` gains both, optional;
  `navigation.openapi.yaml`.
- `web/panels.mjs` `showNode()`: a table by type under "Entities", each name the existing entity button; a `capped`
  profile marked as a lower bound. No hover card on the map: the fields are the card, and the panel shows them.
- Docs: 07 §6.1; the README where it lists what the map shows.
- Tests: `tests/test_openapi.py` holds models and YAML equal; navigation's map test; `tests/web/panels.test.mjs`
  and `map.test.mjs` fixtures.

### A1.5 A1 gate (stop)

On the copy of the lifelong corpus (decision 15), with no model. Rules are committed to the report, dated, before
the first run.

| Read | Passes when |
|---|---|
| the campaign | it closes; the passport of every active concept and of every community of the served run is of the new profile, the corpus binds it, and no passport of another node exists (none does today: 1,276 passports, 1,276 live nodes); its jobs are the two refreshes and no other; the request ledger records no call; counts of summaries by state are unchanged; `member_count` and `members_sketch` of every node are unchanged |
| criterion 1 | every active concept and community has a profile; for every concept it equals the count made from the contract views: zero differences |
| criterion 2 | for every community without a capped member (all of them here, at 5,000), each label's `entities` equals the distinct entities of its members from the views |
| the contract | the map and a node's details validate against both contract files |

Reported, not pass or fail:

- each refresh job's time, the concepts' and the communities' apart, beside its value in the corpus's journal;
- the share of nodes whose top terms or representative chunks changed (a recount reads today's term totals and
  script means, which have moved since a node was last refreshed, so equality is not a rule);
- concepts at the cap (none expected); rows of `node_entities`;
- the built leading names against the exact ones, hubs and own names among them (7 of 8, 4 and 7 measured ahead);
- the spread of each type's density over the domains; entities with more than one label (2.0 % measured earlier).

The owner then reads the cards on the page: do they tell the domains apart.

### A2.1 Version 3 frame; a topic's description

- Migration 0040: `summaries.sources jsonb`; `summaries_v1` gains `sources` and the computed `upgradable`
  (decision 10). The columns' five places, as in A1.1.
- `profiles.json`: the entry `summary:v3`, whole from this PR on, so that its id does not move under the later
  ones: the prompt of Descriptions §5.5 as A0 leaves it, every key of §3.2 (`context.part_selection` and
  `context.missing_parts` among them) and `prewarm` `{"levels": [2], "top_n": 0, "min_size": 10}`. Its block in
  06 §3.2; `test_profiles.py` and the three tests that unpack two profiles. A later change of its content is a
  deliberate one, named in its PR.
- Coordinator: the registration check (decision 8) and its test.
- `generate.py`: the dispatch; version 3's validation (shape, lead and body lengths, marks by decision 11, language
  by the profile's `script` with `own` and `foreign`); the number check, counted; `sources` and the counts stored
  (`summaries.STORE`). `script()` and `composed()` are reused.
- `ig_common/documents.py`: the ranking moved from `ig_navigation.served`, with the document's current chunks
  added (decision 7); navigation imports it and its documents test stays green unchanged.
- `sources.py`: a topic's context (Descriptions §5.2): sources chosen from that ranking, by share above the floor,
  filled by share; extracts joined by `char_start` and `char_end`, gaps marked; passport lines with the entity
  profile; the figures; the fallback to version 2's passages.
- Stub: decision 13.
- Docs: 06 §3.2, §5, §7.5; 08 (the stub's text); 10 §8 (`summaries_v1`; `documents_v1` gains the consumer
  `description`); a decision row in the traceability matrix (AG-4), as A1.1 adds one for AG-5.
- Tests: unit, the choice of sources, the joining of an extract, the validation table one case per row (a mark of a
  listed part is a miss), the language row in three variants; integration (`tests/test_description_generate.py`, the
  fake `Chat`), a cold topic makes one call and a second request none; two concurrent requests make one; a version 2
  profile is served as before; acceptance 3 for topics; on a fixture with a retired chunk, a topic's stored sources
  are the head of what navigation's documents operation returns for it.

### A2.2 A community's and a domain's description

- `sources.py`: a community's context (Descriptions §5.3): the parts, `largest` or `diverse`; a part read as its
  fresh description, else its passport; shared and rest lists from `node_terms` and `node_entities`, names by
  `chunks × of_item` with both figures shown; ties from `analytics_api.supergraph_edges_v1` and
  `community_edges_v1`; the other parts; the documents under the parts; the figures. `sources[].as` stored.
- Docs: 06 §6.1, §7.5; 10 §8: `supergraph_edges_v1` gains the consumer `description` (`community_edges_v1` lists it
  already).
- Tests: unit, what joins the parts and what lies outside them on a hand-built community; a context with one
  described part and one that is not; integration, a domain asked for after its communities names them as
  `description` and before them as `passport`; one call for a cold domain; `upgradable` reads true, and false after
  the rewrite.

### A2.3 Staleness of sources; the pre-warm

- A source that is no longer part of its node stales the node's description, set-based, in the reconciliation that sees
  the change. For a community, in the lineage transaction of `refresh_communities`: every `fresh` row with a source that
  is not a child of the node in this run (`community_members_v1` for level 1, `communities_v1.parent_id` for level 2).
  It is a test of membership, not of closure: a part read as its passport has no summary to close, and a part that moved
  to another community stays active. For a topic, in `concepts.staled`: a source document without a current chunk in it.
- `prewarm.py`: `SELECTED` also takes the `upgradable` nodes of its levels, and `summaries.claim` takes a `fresh` row for
  the pre-warm only if it is still `upgradable`, tested in the claim's own statement on the locked row. Without it the
  claim refuses every such row, and a plain `refresh` would write again a node that a reader rewrote while it waited in
  the list. **A request goes first**: `Generator`
  counts requests waiting for a slot, and the pre-warm claims its next node only at zero. The profile's `prewarm`
  values are in it since A2.1; this package changes code only.
- Docs: 06 §7.1 to §7.4.
- Tests: `tests/test_description_prewarm.py`: a request made during a pre-warm is claimed before its next node; an
  `upgradable` domain is rewritten in one call, and **a second pre-warm right after makes none**; an `upgradable` domain
  selected, then rewritten by a request before the pre-warm reaches it, gets no call from the pre-warm; a community
  described from three passports reads `stale` after a run that moves one of those topics to another community with a
  shift under `stale_shift`; a run on an
  unchanged graph stales nothing (acceptance 4); a corpus rebound to a profile of another language reads every text
  `stale` and serves it.

### A2.4 Lead on the map; sources, coverage and upgrade in the panel

- `served.MAP`: `lead` (decision 17); `MapNode`; `navigation.openapi.yaml`. `summary.py` relays unchanged: the row
  carries its sources' titles (decision 10).
- `web/panels.mjs`: each mark a link to its source, titled by `sources[].title` (a document opens the documents
  panel, a part selects the node); the coverage line, the sum of the sources' shares; for an `upgradable` text the
  existing rewrite action under another label. Text is set as text, never as markup: the existing test asserts it.
- Docs: 07 §6.1 and the panels; the README, with how a profile in another language is registered and bound.
- Tests: `tests/web/panels.test.mjs`, `tests/test_navigation_summary.py`.

### A2.5 The `generate` option and `progress`

- `api.Generator`: parts before the claim, in parallel; a slot held for a call only; a failed part leaves the parent
  written from its passport; a gateway failure fails the parent. The stream's `progress` `{done, of}` between `meta`
  and the first `delta`; `web/sse.mjs` shows it. `description.openapi.yaml` gains the event's schema, and one test
  validates a stream against it (a schema no operation reaches is otherwise unchecked).
- Tests: a cold domain makes 13 calls, two concurrent requests 13 and not 26; **the same with one slot**, which
  fails if a parent and its parts wait for each other; the count of the pre-warm's event includes parts.

### A2.6 A2 gate (stop)

On the same copy, with Ukrainian copies of `summary:v3` (`own` and `foreign` letter sets given), registered through
the coordinator. Rules, the node list, the arms and their order are committed, dated, before the first model call.

**Order of the gate**, so that every figure is of a cold node and the copy ends in the state the owner reads:

1. the counts of calls, each under a profile of its own: a profile's id holds its name, so under a new one every
   earlier text reads `stale` and every node is cold;
2. the sample's arms, each under a profile of its own, the shipped values included;
3. last, the profile that stays bound: the shipped values with their pre-warm, the pre-warm timed, then acceptance
   3 and 4 on what is stored.

| Read | Passes when |
|---|---|
| acceptance 3 | every stored version 3 row has a source, every mark names one, every source was a part of the node at its basis |
| acceptance 4, 5 | a run on the unchanged graph stales nothing; with no `summary` profile bound the ledger records no request |
| calls, on the live stack, by the ledger | a cold node 1; a second request 0; two concurrent 1; under `generate` a cold domain 13, two concurrent 13 |
| the route's bound | not below the profile's `output.max_tokens` in every routes file |

**The sample**: 12 topics, 9 communities and 8 domains, chosen by rule (size ranks at fixed quantiles; a third of
them with parts that differ in leading script). Arms on the same nodes: version 2; version 3 as shipped; five parts;
`diverse`; `generate` (the last three on communities and domains). Each arm is a profile of its own with
`prewarm.levels` empty, and its requests are counted between two marks of the ledger, so no arm's figures hold
another's calls. **Within an arm the nodes are asked for from the top down**: domains, then communities, then
topics. Asked from the bottom up, a community whose topics are in the sample would read them as descriptions in one
arm and as passports in another, and the comparison of three parts with five, or of `largest` with `diverse`, would
be mixed with that of `passport` with `generate`. From the top down every node of every arm but `generate` is
written from passports, and `generate` alone writes its parts first. Each text is read for the five questions of Descriptions §10, answered yes, partly or no; for each
variant the report also counts, per question, the nodes where it reads better, the same and worse than the arm it is
compared with. **The owner reads the sample and decides from the counts**, as Descriptions §10 has it: whether
version 3 becomes the default, 3 or 5 parts (NQ-1), `largest` or `diverse`, `passport` or `generate` (NQ-10). The
plan sets no threshold: on 17 nodes one node would decide it.

**The pre-warm's time.** A rebind publishes no event and the copy receives no documents, so nothing derives a
pre-warm there. The job is enqueued on the copy with `pipeline.enqueue_job`, as the rule derives it after a run, once
under the shipped values. No pre-warm ever ran on this corpus, so version 2's is not in its journal: it is given as
its 37 nodes at the time per call of the sample's version 2 arm, over the four slots, and marked as computed.

Reported: tokens in and out and time per call, by level and arm; language-check, mark and number-check misses by arm,
and of 20 number misses how many are real; texts rejected after the repair.

The gate's PR then sets the shipped default as decided (decision 4), with the values the sample set.

## Left out on purpose

- The agent, its tools and its runtime (A3 to A6); the gateway's `context_tokens` (A4); backlog B-1 and B-2.
- The name layer in the profile (NQ-9), per-link labels (NQ-6), a description of an entity (NQ-7), a text per
  reader's language (NQ-8), a second-model check of paragraphs (NQ-4), a worker of its own for the pre-warm (NQ-11).
- Exact community counts from the links per run; a ratio that does not saturate above a concept (it needs a total
  per entity over all concepts on every run, and ranks further from the exact names: 6 of 8 against 7).
- A language detector; a second stub text; a hover card on the map.
- The `reanalyse` campaign and any wider rework of campaigns than a closing rule per kind.
- Rewriting version 2 summaries by a migration; measurements at a hundred thousand topics (Stage 5).

## Working rules for every PR

- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only one.
- The specification changes in the same PR as the code (06, 07, 09, 10 and the contract files, as each package
  lists); a name enters document 10 in the PR that builds it; a deviation is recorded in the traceability matrix.
- A schema change is a new migration; `routines.sql` is regenerated and committed when a function changes.
- An independent review of the diff before the PR is opened; its findings applied or declined in the PR's body.
  Review comments get threaded replies.
- Wording names no example topic; test data is synthetic; no machine path, sibling folder or environment name in
  any repository file. The branch's diff and the PR's text are searched for such words before the PR is opened.
- Issues in Ukrainian, PRs and commits in English, no attribution trailer; only the owner merges.
- A measurement records its rules, with their date, before its first run; a report gives aggregates and codes only.
- No module above 1,000 lines (navigation `api.py` is at 815, coordinator `api.py` at 758).
- A package that closes updates `docs/ssd/12-implementation-roadmap.md` §2.

## Verification

- **Per PR**: the full gate (lint, types, tests against a scratch PostgreSQL of the CI's image, contracts and the
  page's tests), and the named tests of the package above.
- **A1, end to end**: on the gate stack, start the campaign through the coordinator's API and watch it close; run
  the gate's queries against the contract views; open the map and a node's panel (the repository's headless frame
  tool, then the owner in a browser).
- **A2, end to end**, in the order of the gate: under a profile of its own, open a cold topic, a community and a
  domain as a stream and as JSON and count the ledger's requests; rebind and watch the texts read `stale`; run the
  sample's arms from the top down, saving each arm's texts outside the repository before the next; last, bind the
  profile that stays, run its pre-warm and count its requests.
- **Regression**: the lifelong corpus's own stack is untouched; a version 2 corpus on the new code is served as
  before (integration test, and the copy before it is rebound).

## Risks

| Risk | Answer |
|---|---|
| A `repassport` that never closes freezes a corpus's cursor | a closing rule per kind with a test for each path (with a run, without, pruned, crash in the closing pass); the gate runs on a copy |
| A cancelled campaign leaves passports of two profiles | cancel is refused once an event carries the campaign; before that, the fourth select heals at the next refresh; stated in 09 §8 |
| A campaign job that dies after the switch holds the corpus | as for the three built kinds (09 §8); nothing new is added here, and the gate runs on a copy |
| Moving the documents' ranking changes what the panel reads | the statement's text moves unchanged and gains one column; navigation's own documents tests are the check |
| A corpus that never settles gets no pre-warm, so its domains are not described in advance (ND-14) | this is today's rule (PL-107) and, as the code reads, why the lifelong corpus has none: inferred from the rule and the empty journal, not replayed. Not changed in this milestone; stated in the specification by A0 and reported at the A2 gate for the owner to decide |
| A community's leading names differ from the exact ones | measured ahead: 7 of 8 shared, 7 of 8 the node's own; read again at the A1 gate on the built profile; `facet` gives the exact list on request |
| Marks limited to sources raise the share of rejected texts | mark misses are counted per arm at the A2 gate, with the texts rejected after the repair |
| Version 3 reads no better than version 2 | the gate can fail: the default stays version 2 and version 3 stays a profile somebody may bind |
| Under `generate` a parent and its parts wait for each other | a slot for the call only; the test with one slot |
| The copy of the corpus cannot be restored (roles, passwords) | fall back to a fresh load of the reference corpus under the new profile, which needs the model servers: on the owner's word |
| The spend outruns the estimate | the ledger's cap of decision 14; stop and ask |
| A view column missed in one of its five places | the checklist of A1.1 in both migrations' PRs; the tests that hold them equal |
| `own` and `foreign` reject a text that quotes many names | a count and not a ban; its misses are read in the gate before the profile ships |
