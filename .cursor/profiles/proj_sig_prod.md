# Profile: `proj_sig_prod` (InsightGraph)

Read by `milestone-run` (part 1) and by `pr-review` (parts 1 and 2). The repository's `AGENTS.md` is the authority;
this file names what the skills need and repeats nothing the repository states differently. A path or chapter named
here that is absent at the reviewed head is an uncertainty to state, not a rule to invent.

InsightGraph v4 rebuilds a dual-graph prototype as services on one PostgreSQL cluster: every service owns one
schema, readers see only published epochs through versioned `*_api` views, and many workers in several processes
write one database through the coordinator's jobs (`pipeline.jobs`) and events (`pipeline.events`). The roadmap
puts the end-to-end path (M-demo) before scale (Stage 5): simple tables, exact scans and plain deletes are decisions,
not omissions, until that stage.

## 1. Repository contract

| Slot | Value |
|---|---|
| `target_base` | `develop`; no integration branch: every PR goes into `develop`, and the owner merges (merge commits or squash: milestone-run §7 applies) |
| `protected_branches` | `main`, `develop` |
| `branch_pattern` | `m<milestone>/<id>-<slug>` or `<milestone tag>/wp<n>-<slug>` (`m2/wp3.1-reference-capture`, `mdemo/wp6.2-coordinator`); dependent branches chain on each other and are rebased after each merge; no stacked PR bases |
| `languages` | code, comments, documents, commits, PR titles and bodies: English; issue text: Ukrainian; `README.md`: Ukrainian; the chat reply: the user's |
| `pr_sections` | a lead line naming the work package and the chapter sections it implements; `Refs #<issue>`; when built on an open PR, «Merge after #a, #b» and the sentence that the diff shows the parent's changes until it merges; `## What changes`; `## Checks` (tests by file, mutants killed, the image built and started when a dependency changed, the gate line, the review's findings applied and declined, the diff scan); `## Worth knowing` (declined and deferred findings, what the next work package inherits); never `Closes` |
| `issue_format` | Ukrainian; first line `Епік #<epic> (<milestone>).`, then `Task-id: <stable id>`; sections «Контекст і проблема», «Очікуваний результат», «Scope», «Не входить», «Залежності», «Критерії приймання» (checkboxes), «Тести», «Документи»; labels: the area labels the repository uses plus `in progress` (working) and `in review`; the epic's table `| Крок | Задача | Зміст | Залежить від | Стан |` with the status words «в роботі», `PR #<m>`, «злито · PR #<m>» |
| `ci` | `.github/workflows/ci.yml` and `parity.yml` run on `push` and `pull_request` to `main` and `develop`: a PR into `develop` triggers both; no dispatch |
| `gate` | once per worktree `uv sync --all-packages`; `uv run python scripts/check.py` (lint, types, tests in one process, contracts). `gate_quick`: `check.py lint types`; docs-only: `check.py contracts`; one test file: `uv run --no-sync python -m pytest <file> -p no:cacheprovider -q` |
| `test_rules` | pytest in one process, never parallel workers; the database tests run only with `IG_TEST_DATABASE_URL` naming an administrator of a server you own (a Compose PostgreSQL of your own project, never the owner's), the journal tests only with `IG_REFERENCE_JOURNAL`, the `parity` marker in the parity workflow, not in the gate; a service that gains a third-party import updates its own `pyproject.toml` and the lock, and its image is built and started once on an isolated Compose project with its own name and ports, removed with its volumes; the owner's containers and checkout are never touched |
| `line_budget` | 1,000 lines per module (`AGENTS.md`); `ig_graph.engine` stays its own module and its arithmetic does not change (the parity workflow must stay green) |
| `docs_sync` | names of jobs, events, read contracts and identifiers only in `docs/ssd/infrastructure/10-contracts-and-data-models.md`; a deviation from a chapter found while coding is fixed in `docs/ssd/` and recorded in `docs/ssd/traceability-matrix.md` (`PL-nn`) in the same PR; a schema change is a new file `deploy/postgres/migrations/NNNN_<service>_<slug>.sql`, never an edit; a PR that closes a work package or a milestone updates the status table, the percent and its date in `docs/ssd/12-implementation-roadmap.md` §2, and one that changes what the Compose project runs or how it is run, how the demonstration runs or what the API offers its users updates `README.md`, in the same PR |
| `private_data` | the prototype and the reference journal are reached through environment variables only; no machine path, folder outside the repository or environment name in the repository; no example-topic word in code, tests, documents or PR text; test data synthetic; `.env` never read or printed; no model runs but the ones the milestone's plan names |
| `mutation_script` | `mutate_<task>.py` in the scratch folder: `(name, file, old, new)` tuples, each `old` asserted to occur exactly once; apply, run the targeted tests, restore in `finally`, print `KILLED` or `SURVIVED` |
| `env_preflight` | after `uv sync --all-packages` in the worktree, `uv run --no-sync python scripts/check.py lint`; where `uv sync` cannot create an environment on this host, use an existing worktree's `.venv` with `--no-sync` and say so in the PR |
| `review` | `pr-review --local <base_sha>..HEAD --dry-run` with this profile, by the read-only subagent; `ponytail-review` on the diff when loaded |
| `threads` | the developer resolves a thread after its fix is pushed, naming the commit; a declined, deferred or answered thread stays open for the owner; the reviewer resolves nothing and, on a re-run, reopens a resolved thread whose fix does not hold |
| `log_dir` | `<checkout>-<milestone tag>/` beside the checkout, outside every repository |
| `private_reports` | not used: measurement reports go to `docs/reports/` as the plan names them, aggregates only |
| `local_skills` | `ub-mode` inside a task; `ponytail-review` on the diff |

**Documents the reviewer reads** (level 2 and 3 sources): `AGENTS.md` (Rule 0, the layout that maps a handler to its
module, the rules); `docs/ssd/12-implementation-roadmap.md` §2 (the status a closing PR updates); `README.md` (the guide to deploying and using the system); `docs/ssd/README.md` and
`docs/ssd/01-target-architecture.md` **§15 invariants**; chapter 10 (identifiers §2, profiles §3, states §4, jobs
§5, events §6, errors §7, read contracts §8, HTTP §9, versioning §10); chapter 09 (jobs §4, the event log §5,
trigger rules and limits §6, idempotency and recovery §7, campaigns §8); chapter 11 (topology §2, configuration §4,
capacity §8, operations §9); the service chapters `docs/ssd/services/0N-*.md` (§3 requirements and profiles, §5
data model, §6 interfaces, §7 processing and idempotency, §8 integration); `docs/ssd/adr/`; the traceability matrix
(`PL-nn`); the plan `AGENTS.md` names (`docs/plans/<milestone>.md`: work packages, «Design decisions fixed before
coding», «Working rules for every PR», «Verification», **«Left out of … on purpose»**, «Risks»); `docs/reports/`;
`deploy/compose/compose.yaml` and `deploy/postgres/migrations/`. The developer's private log is not in the
repository: the PR bodies («Worth knowing», "for WP n" notes) are the record between work packages.

## 2. Review lenses (pr-review)

Four lenses always; the fifth when the diff touches a computing module. Each owns one class of defect that can
stop or desynchronise the pipeline; a symptom in another lens's surface is one sentence of impact, not a second
finding. Severities as `pr-review` §3.

### CONC — concurrency, order and idempotency (always)

**Owns:** the safety of shared state in one database: claims, leases and heartbeats, ordering keys, idempotency
markers, advisory locks, `FOR UPDATE`, coalescing raises, campaign switches, sequence visibility.

**Hold in mind:** Does running the job again after a crash in the middle leave exactly the state of one run: the
whole effect and its marker or event in one transaction (keyed upsert, or an applied marker re-checked under a row
lock before the final write)? Are `ordering_key` and the sequences (`batch_seq`, `change_seq`, `epoch`,
`event_seq`) safe from overtaking, gaps and races under a raise or coalescing, and under the reclaim of an expired
lease? Are heavy computations and network calls outside the write transaction, so the database is not held and the
heartbeat not starved (a library that holds the GIL during a computation starves it: name the mitigation)? Is a
campaign's replay never taken for a repeat (the key carries `campaign_id`; the switch is one statement)?

**Bites in:** `ig_coordinator.rules`, `scheduler`, `api`; every handler (`ig_graph.latent`, `epochs`,
`structural`; `ig_entity.extract`, `resolve`; `ig_ingestion.worker`, `sealing`; `ig_analytics.run`;
`ig_description` refreshes); the database functions and stamp triggers in the migrations and `routines.sql`.

**Contract sources:** 09 §4, §5, §6.1–§6.3, §7.1, §7.3, §8; 01 §15 invariants 1, 2, 6; 04 §7.5, §7.8; 03 §7.5;
05 §7.2, §7.5; 06 §7.6.

**Evidence:** the two transactions or workers, the row or sequence they share, the interleaving step by step, the
resulting state, and the invariant or chapter sentence it breaks. The tests of a coalescing rule must force the
interleaving, not only the happy path.

### CONTRACT — data boundaries, bases and identifiers (always)

**Owns:** the integrity of the boundaries between services (01 §15, chapter 10): who writes which schema, who reads
through which view, which basis bounds a read, how an identifier is minted, carried and resolved.

**Hold in mind:** Does the service write only its own schema and read other services' data only through `*_api`
views (invariant 7)? Is every read and export cut at a published basis: nothing above `through_batch_seq`, an
explicit `run_id` (`served.run_id`) rather than "the current state", a basis that exists before the thing that
names it (invariant 4)? Are the ids the catalogue's (10 §2): minted by the owning service with that natural key,
`profile_id` hashed only by `pipeline.register_profile`, `idempotency_key` and `ordering_key` composed as 10 §5
says, the job's `input` references and watermarks only, the event payload the job's `result`, the correlation id
constant along the chain? Does a published `node_ref` resolve through redirects or lineage to an active node or a
terminal status (invariant 5; a regrow mints new concept ids and redirects none, 04 §7.7)? Does the HTTP cache
validator change on every change of state or of the bound profile (07 §6.1)? Does a view expose the columns and
types its contract lists, under a new version when they change (10 §10)?

**Bites in:** job and event construction in `ig_coordinator`; every handler's reading of `job.input`; the `*_api`
views in the migrations; `ig_navigation.api`, `expand`, `search`; `ig_analytics.export`, `lineage`;
`ig_description` passports; `ig_graph.store`, `epochs`; redirect tables.

**Contract sources:** 10 §2, §3, §5, §6, §8, §10; 01 §15 invariants 4, 5, 7; 04 §7.5, §7.7; 05 §7.2, §7.3; 06 §5;
07 §6.1, §7.1.

**Evidence:** the name as the catalogue names it, where it is minted, where it is read, the two values or two
records that disagree, the basis that bounds (or fails to bound) the read, and the consumer that gets the wrong one.

### E2E — the pipeline end to end and its resilience (always)

**Owns:** the unbroken route from a trigger to a reader, and the deployment that makes it reachable; what happens
on the way when something fails.

**Hold in mind:** Is the whole route closed — event → coordinator rule → a worker that a Compose service and an entry
point actually run → the write → the completion event → the view → the API or the UI — with the migration in order,
the database role, the `IG_*` variables validated in `ig_common.settings` and named in the compose file and the
chapter's §9, and `/ready` waiting for what the service needs? Does the system degrade gracefully: the gateway or a
model down leaves navigation and passports serving, a validation or stream error neither hangs nor erases a valid
stale text, a dead ordered job blocks only its own key, a cancelled job leaves no half state, a failed item is
recorded and the job still completes or fails as the chapter says? Does the plan's «Verification» row of the stage
have its proof in the PR or named as a later work package?

**Bites in:** `ig_coordinator.rules` (the trigger table); `deploy/compose/compose.yaml`, the migrations (order and
roles), `ig_common.settings`; every `python -m ig_<service>` entry point; `ig_navigation.api` (`READS`, `CALLS`);
`docs/ssd/contracts/navigation.openapi.yaml`; `ig_llm_gateway`; `tools/compose/*.py`; the parity workflow.

**Contract sources:** 09 §4 (failure rules), §6.1, §8; 10 §5.1, §6, §7, §9; 11 §2, §4, §9; the touched service's §6,
§8 and §9; 08 (the gateway's errors); the plan's «Verification».

**Evidence:** the route in order with the services, the step where it breaks, what the reader receives instead,
and the chapter sentence it breaks.

### BOUND — resource bounds and cost protection (always; replaces efficiency and scale)

**Owns:** accidental explosions of I/O, memory and model budget at the sizes the roadmap stage expects, and the
isolation of one corpus from another.

**Hold in mind:** Are batch writes and updates set-based statements, not `N+1` in a loop (a `should` in a handler;
a `must` inside a growth or a refresh over all nodes)? Does every online query, index key and API response have a
hard upper bound: a `limit`, a `max_nodes`, a page, a basis, a B-tree key that fits PostgreSQL's index-tuple limit
at the largest realistic value (a term, a form, a title, a path)? Is a whole-layer read one snapshot bounded by a
basis, the computation outside the transaction, the write short (05 §7.2)? Does what grows with the corpus stay out
of one row or one `jsonb` unless the chapter sizes it? Can one corpus not starve another: per-corpus locks, worker
loops over several corpora, a dead key that blocks only itself? Are paid or heavy model calls behind a concurrency
limit, a timeout, a cool-down and a request budget the chapter names, with no unbounded per-node loop?

**Not a finding:** a mechanism the current plan lists under «Left out of … on purpose» or assigns to Stage 5
(partitioning, ANN indexes, concurrency limits per job type, sparsification, a faster matcher). The reviewer names
the chapter or plan line that defers it and moves on; a change that silently depends on such a mechanism is a
`question`.

**Bites in:** everything CONC and E2E touch, plus `ig_graph.store`, `latent`, `structural`; `ig_analytics.export`,
`detect`, `run`; `ig_description` refreshes; `ig_navigation.expand`, `search` (`WALK`, `BRIDGE`); the API handlers
(`ig_ingestion.api`, `ig_coordinator.api`, `ig_navigation.api`); the loader; `ig_llm_gateway`; the views and indexes
in the migrations.

**Contract sources:** 04 §4; 05 §7.2; 06 §7; 07 §4, §7.4; 11 §8 (capacity, memory limits such as
`IG_ANALYTICS_MEMORY_LIMIT`); 09 §6.3; 02 §4; 08 (budgets); the plan's «Left out of … on purpose» and «Risks».

**Evidence:** the statement, loop or structure, the quantity it grows with, the limit it meets (a PostgreSQL
constant, a timeout, a budget, a memory limit) and the size at which it fails, from the reference corpus's numbers
(`README.md`) or the chapter's capacity table.

### ALGO — determinism and degenerate topologies (when the diff touches a computing module)

**Runs when** the diff touches `ig_graph.engine`, `snapshot`, `structural`; `ig_analytics.supergraph`, `detect`,
`lineage`, `health`; `ig_description.passport` and the summary parsing; `ig_navigation.search` (`BRIDGE`,
`pinned`), the layout; `fixtures/reference/*`, `tests/test_latent_parity.py`, `tests/test_analytics_levels.py`,
`tools/parity/*`. Otherwise skipped, and the summary says so.

**Owns:** reproducibility and robustness of the computations on real and degenerate data; the untouchability of the
growth engine's arithmetic (parity).

**Hold in mind:** Is any diff in `ig_graph.engine` ordered by the plan (else a `must`)? Is the result deterministic
across processes and versions: seeds fixed, tie-breaks explicit, hash functions pinned, no dependence on `set` or
`dict` iteration order on a stored path? Does the formula hold on degenerate graphs: an isolated concept with no
edge or neighbour, an empty or single-member community, a zero denominator (`0/0` → `NaN` reaching a store), a
duplicate member, an empty input, a repeated call? Does the parsing of a model's answer survive a truncated line,
an abbreviation, a missing section? Does a change on a path the reference fixture covers name the marker it keeps
equal, and is a number that moved reported rather than tuned? Does the formula match the chapter sentence, quoted
(a textbook default in place of the stated rule is a `must`)? Is a tie rule the chapter leaves open recorded (a
`PL-nn` row) or a `should`?

**Contract sources:** 04 §3.1, §3.2, §7.2, §7.3; 05 §3.1, §7.2–§7.4; 06 §3, §3.1, §5, §7.2, §7.3, §7.5; 07 §7.3;
`docs/reports/*` for the numbers a gate established; the `DE-` / `AN-` / `G-` rule ids the chapters use.

**Evidence:** the quantity as the chapter names it, the chapter sentence and the code expression that disagree, a
minimal input (the degenerate case) with the wrong value and one control value that separates right from wrong.

## 3. Commands that are safe for a reviewer

Run them in the throwaway worktree at the head, never in a checkout someone works in. Say in «Checked» which ran
and which did not.

| Purpose | Command | Notes |
|---|---|---|
| lint and types at the head | `uv run --no-sync python scripts/check.py lint types` | needs a synced environment at the worktree (`uv sync --all-packages` there once); without one, "not run" |
| the contract names | `node docs/ssd/tools/check-contract-names.mjs` | a changed name anywhere but chapter 10 fails it; no dependencies |
| one test file | `uv run --no-sync python -m pytest <file> -p no:cacheprovider -q` | one process; database and journal tests skip without their variables: say so |
| the line budget | `wc -l` on each touched module | 1,000 is the cap |
| the diff's words | a grep of the diff for drive letters, `/home/`, `/Users/`, `/mnt/`, `.venv`, and the data-agnostic scan | a hit is a `should` |
| the chain | `git log --oneline <parent headRefOid>..<headRefOid>` | the commits that are this review's |

Do not build images, start a Compose project, run the parity marker, call a model or the gateway, or read `.env`:
those are the developer's gate and the owner's stack. A claim in the body about an image or a stack run is taken as
stated and marked "as stated by the author" in «Checked».
