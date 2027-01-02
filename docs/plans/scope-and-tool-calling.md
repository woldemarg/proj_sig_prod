# A3–A4 Scope, read tools and tool calling

The milestone's plan, approved by the owner on 2026-12-25.

## Context

The agent of `docs/agent` needs two things that do not exist yet, and neither needs the agent to be useful to build:

- **A3, in `navigation`:** one way to say which part of a corpus a call works on (the *scope*), and the read
  operations that take it: count a scope over a dimension, read its text, find entities by name and topics by
  subject, and search inside it. Specified in `docs/agent/01-toolset-ssd.md` §4–§6, §9, §10.
- **A4, in `llm-gateway`:** tool calling in the chat contract, with the assistant's turn returned for replay
  unchanged. Specified in `docs/agent/04-agent-runtime-ssd.md` §6.3.

Both are increments of `docs/agent/06-roadmap.md` and the only things A5 (the agent service) waits for. They touch
different services and different contract files, so they run as two chains side by side.

**Outcome.** A reader's token can call five new navigation operations and a scoped search through the edge proxy,
each checked against counts made from the contract views. The gateway answers a chat request that carries tools on
an `anthropic` backend and on an OpenAI-compatible one, and one exchange of two tool rounds with the provider,
thinking on, is recorded and replayed, its history read from the provider's cache.

## Decided by the owner (2026-12-24)

| Question | Decision |
|---|---|
| A second chat adapter | built now: an `openai` chat adapter beside the `anthropic` one |
| The page | operations only; no page feature in this run |
| Stops | none: the run goes through both gates and reports at the end |
| The A4 gate's provider calls | on the stack's configured model (`IG_ANTHROPIC_MODEL`, by reference) |
| How many of them (2026-12-25, after the approval) | as many as a clear test of the performance needs, each block justified: the cap of 30 became the 240 of decision 21 |

Approving this plan also accepts, as the basis of the build, decisions AG-2, AG-3, AG-11 and AG-14 (A3) and AG-7
(A4) of `docs/agent`, today "Proposed", and the spend of decision 21.

**What "no stops" does not cover.** The run still stops and asks before: spending past the cap; calling a model
other than the configured one; touching the owner's stacks or checkout; building what a failed gate rule would need
beyond this plan (decision 23). Only the owner merges.

## What the code says (read on `develop` @ `965b26d`)

Navigation:

- `ig_navigation/api.py` is at 825 of 1,000 lines. `summary.py` is the precedent for a router module of its own.
- Statements are named constants run with named parameters on one `REPEATABLE READ, READ ONLY` snapshot
  (`api.Snapshot`); `statement_timeout` is per statement (5 s by default).
- `tests/test_openapi.py` compares the generated document with the contract per operation. An operation the contract
  marks `x-implemented-in`, and `LATER` lists, is skipped until built: the way to commit a contract first. Once the
  mark goes, the whole operation must match. Its `shape()` follows `$ref` with no guard against a cycle.
- No model of navigation forbids extra fields: an unknown key in a body is silently dropped, `SearchRequest`'s
  too. Its callers in the repository (the page, `demo.py`, the retrieval harness, the tests) send only its four
  fields.
- `lexical_search_v1(corpus_id, query, k)` is `STRICT`, `SECURITY DEFINER`, an OR query with BM25, planned per call;
  its `LIMIT k` is inside it. Search asks it for the candidates' number (`search.LEXICAL`, 200 by default). No
  prefix or phrase query exists anywhere.
- A document's id is a UUID; `NodeRef` refuses `document:<id>`, and `api.parsed` turns a reference's id into an
  integer, so a UUID given to it is an error of the server. `chunks_v1` has no "current" column (current is
  `batch_seq IS NOT NULL AND retired_batch_seq IS NULL`); `chunk_concepts_v1` holds retired chunks too, and
  `chunk_entities_v1` is the links table as it is.
- A search result names its chunk `chunk_id`, and the page opens the chunk by it (`web/panels.mjs`); the Toolset
  writes `chunk_ref`, which is the tool's form.
- The contract files are OpenAPI 3.1: their schemas are JSON Schema as a tool takes it.
- A community's `size` counts concepts and its `memberships` count a chunk once per concept; neither is its number
  of chunks.
- A concept left without a chunk is `dormant`, not `active` (seven on the lifelong corpus). A concept grown after
  the served analytics run is active and in no community yet. `documents_v1` keeps deleted documents and those
  whose first batch is not sealed, with a `state`.
- Navigation pages a node's children by an offset and the epochs by a key; no cursor is bound to a basis: each
  page says its own.
- **`char_start` and `char_end` are offsets into the chunk's section, not its document.** The Toolset says the
  document's text. `ig_description/sources.py` `extract()` already joins a document's chunks correctly, by section.
- `entity_api.forms_v1` shows projectable forms only (`entity.forms WHERE projectable`): long enough, six words at
  most, not a number.
- `search.SNIPPETS` reads a result's text and nothing of its document.
- `embedded()` hardcodes `input_type` "query" and refuses an embedding profile that centres. The means a growth run
  centres by are read in one place today: `ig_description/concepts.py` `FRAME`
  (`coalesce(r.script_means, p.config->'script_means')`), a statement of description's that loads centroids with
  them; `ig_common.centring.centred` applies them.
- **No loader writes `date` or `kind`**, and a repeated upload of unchanged content does not replace metadata.
- The proxy's navigation route matches `nodes`, `chunks`, `status`; `entities` falls through to the coordinator.
  **`tools/compose/edge.py` asks the proxy for every `/v1/` path of the contract file, marked for later or not**,
  and fails where navigation does not answer: a contract that names `entities:search` needs the route at once.
- `/metrics` of navigation holds layout gauges only; no service's API counts requests by operation.

Gateway:

- `ig_llm_gateway/api.py` is at 780 lines, `tests/test_chat.py` at 762.
- `ChatRequest` and `ChatMessage` forbid extra fields; `content` is a required string, shared by request and reply.
- **A tool call without text fails today**: `chat.ended("tool_use", text=False)` raises `Empty`, which starts the
  route's fallback and ends as 422.
- **A route may fall back to another backend or model**; replayed blocks belong to the model that wrote them.
- The adapter uses the SDK (`anthropic==2.18.0`, pinned). A route's `thinking` is `adaptive` or `disabled`; every
  shipped chat route says `disabled`. Nothing sends `cache_control`.
- The stub answers as the provider, keyed by the provider model's name; it has no scripted sequence, joins message
  contents as strings, and its `think` answer differs whole and streamed.
- `Config._references_exist` allows only `anthropic` for chat. The only OpenAI-shaped client code is the embeddings
  call in `Gateway.upstream`, over `httpx`.
- Callers are a closed list (`Caller`), the contract's `X-Caller` enum beside it. `GET /v1/routes` publishes neither
  `max_tokens` nor any window.
- Nulls inside a `dict` value survive `response_model_exclude_none`, so free-form replay blocks are not stripped.

## Measured for this plan (2026-12-24)

- **How the lexical index splits a designation**, asked of the stack's PostgreSQL 17 with made-up strings and no
  table: `AB-14.02/C` is `ab`, `-14.02`, `/c` at positions 1 to 3; `AB-14` is `ab`, `-14`; `AB-14/C` is `ab`, `-14`,
  `/c`. A designation of letters alone gets one lexeme more: `ab-cd` is `ab-cd` at 1, `ab` at 2, `cd` at 3. `K9/2`
  is one lexeme.
- **One rule for a designation's query passes all thirteen cases tried**: its lexemes at the distances the index
  gives them, and every lexeme that ends the designation matched by its beginning (`'ab' <1> '-14':*`;
  `'ab-cd':* <1> 'ab' <1> 'cd':*`). `AB-14` meets `AB-14.02/C`, `AB-14.03/C`, `AB-14/C` and itself, not `AB-15`;
  `AB-14.02/C` meets itself alone; `ab-cd` meets `ab-cde` and `ab-cd-ef`, not `ab cd`. "The last by its beginning"
  alone would fail the compound lexeme.
- **Entities a search over projectable forms would miss**, on the lifelong corpus: 1,165 of 89,963 mentioned
  entities (1.3 %), holding 2,648 of 182,849 mention links (1.4 %); 67 have five mentions or more, the largest 88.
  771 are longer than six words, 210 shorter than three characters, 161 numbers.
- **The lexical search's time does not depend on `k`**: it scores every match whatever the list's length (437 ms
  at the median for 100, 430 and 432 ms for 200 and 500; `docs/reports/stage4-lexical-spike.md`). So asking for
  every hit, as a scoped ranking does, adds the rows' return and a join, not the scoring.
- **The pinned SDK**: a request-level `cache_control` that marks the last cacheable block of the request; `strict`
  on a tool; `tool_choice` of type `none`. Its list of stop reasons has none for a tool's schema not kept.
- **The gate's corpus**: 44,066 current chunks (48,846 in the manifest, less 121 of a document that failed
  and 4,659 retired), three languages
  (`docs/reports/lifelong-demo.md`).

## Design decisions fixed before coding

**Mechanics**

1. GitHub milestone "A3–A4 Scope and tool calling", one epic, one issue per work package (Ukrainian), one branch
   `a34/<id>-<slug>` and one PR per issue (English). Two chains into `develop`, A3's and A4's: each PR based on
   `develop`, the next branch built on the previous, rebased after each merge. The chains share four files, each a small
   rebase: the status table of `docs/ssd/12-implementation-roadmap.md` §2, the layout table of `AGENTS.md`, the report,
   and the traceability matrix, where A3 takes `PL-149` to `PL-159` and A4 those from `PL-160`. The plan is copied to
   `docs/plans/scope-and-tool-calling.md`; A4's gate reports in `docs/reports/scope-and-tool-calling.md`, A3's in
   `docs/reports/scope-operations.md`, so that the chains do not write one file.

**A3**

2. **Contract first, and an operation is built whole by one package.** A0 commits the five new operations to
   `navigation.openapi.yaml` marked `x-implemented-in: A3` and lists them in `LATER["navigation"]`:
   `POST /chunks:facet`, `POST /chunks:read`, `POST /entities:search`, `POST /nodes:search` and
   `GET /status/documents`. The package that builds an operation builds all of it and removes its mark, so the
   contract test never meets half an operation. The proxy's route for `entities` goes in with A0 too, because the
   proxy's check reads the contract's paths whatever their mark. A change of an operation that exists
   (`POST /search`) cannot be marked: it is the first commit of its package.
3. **The scope is typed without recursion.** The grammar is two levels deep by its own rule: `Leaf = In | Mentions |
   Text`; `Any = {any: [Leaf]}`; `Not = {not: Leaf | Kind}`; `Clause = Leaf | Dated | Kind | Any | Not`. Every
   request model that takes a scope forbids extra fields, `SearchRequest` among them from A3.5: a misspelt clause,
   or `scope` itself misspelt, is `invalid_request` and not a wider search.
4. **Modules.** `scope.py` (the grammar's models, bounds, resolution, and the statement fragment of each clause);
   `facet.py`, `reading.py`, `entities.py`, `nodes.py` (each operation's statements and pure arithmetic);
   `scoped.py` (the router and wire models of the new operations, included by `api.create` as `summary.py` is).
   `api.py` gains only what `POST /search` needs.
5. **One statement shape.** A scope compiles to
   `WITH scope AS MATERIALIZED (SELECT chunk_id, document_id FROM ingestion_api.chunks_v1 WHERE <current> AND
   <fragments>)`, each clause a semi-join built from constant text with bound parameters (arrays through `= ANY`).
   Every operation's statement continues from that CTE. No text of a request reaches a statement.
   - **With a `dated` clause there are two steps**: `base`, the chunks of the other clauses with their document's
     date, and `scope`, those in the range. `undated` is counted from `base`. A scope that had already dropped the
     dateless documents could not count them, and no clause is evaluated twice.
   - **Why materialised.** The scope is then read once and first whatever the tables' statistics say, which is the
     fault A1 met. A scope without a clause is the corpus's current chunks; the gate times every dimension on it,
     and a statement that reads better with the scope inlined drops the keyword.
6. **`of_item` divides by the item's own current chunks, counted as `chunks` is counted**: a document's current
   chunks; the distinct current chunks that activate a concept, or any concept of a community; the distinct current
   chunks linked to an entity by the link asked (`mention`, `name` or either). Never a community's `size` or
   `memberships`, never `mention_degree` under another link. So `of_item` cannot pass 1.
   ponytail: counted from the views at each call; the stored degrees and counts where the gate's timing asks.
7. **References.** A scope's `in` takes `document:<uuid>`, `chunk:<n>`, `concept:<n>`, `community:<n>`; `mentions`
   takes `entity:<n>`. Each kind has its pattern in the model, so a malformed one is `invalid_request` before any
   statement. **A document's reference is parsed on its own path**, as a UUID; `api.parsed` keeps to the integer
   ids. The nodes then resolve through `api.parsed`, `api.shown` and `expand.NODES` (a merged or split node's
   successors, reported as `resolved`), plus one check of its own: a community outside the served run is
   `not_found`, as is a document the corpus does not hold.
8. **`lexical_match_v1(corpus_id text, words text[])`**, migration `0041_ingestion_lexical_match.sql`, written as
   its neighbour is (`plpgsql`, `SECURITY DEFINER`, fixed `search_path`, planned per call). A plain word is a prefix
   query. A designation is the measured rule above: its lexemes from `to_tsvector('simple', …)` at their distances,
   each one that ends the designation by its beginning. `REVOKE` from `PUBLIC`, `GRANT` to `navigation` and
   `navigation_reader`.
9. **A scoped lexical ranking** calls `lexical_search_v1` for every hit and joins its rows to the scope in
   navigation's statement, as Toolset §5.3 says; the function is not changed. "Every hit" is a number: the
   function's `k` is the largest an `integer` holds, never the candidates' 200, which would cut the corpus's list
   before the scope is applied. The candidates' number then bounds the scope's own list, after the join. It costs
   what a lexical search costs today (measured above), each on its own connection.
10. **What a search answers.** Every result gains `document {ref, title, date, kind}`, with or without a scope:
    one join in `SNIPPETS`. `scope_size`, `resolved` and `in_scope` come only when the request carries a scope, so
    the page's search runs no count it does not use. **A result keeps `chunk_id`**, which the page reads; the
    agent's tool shows it as a reference. Without a scope the ranking's statements are today's.
11. **Dates and kinds** are read from `documents_v1.metadata` by a pattern on the text value and compared as text.
    The gate writes synthetic values on its copy, since no corpus carries the keys.
12. **`read` joins a document's chunks with the code that exists.** `extract()` and `GAP` move from
    `ig_description/sources.py` to `ig_common/documents.py`, where the documents' ranking already moved for the same
    reason; description imports it and its tests stay as they are. The join is by section, which is what the code
    does and what the offsets mean; A0 corrects the Toolset's wording.
13. **`find_entities` reads `forms_v1`, and the entity's own name.** The three matches run over the projectable
    forms; an entity whose shown name (`entities_v1.canonical_form`) equals the name as written, letter case aside,
    is an `exact` match too. That reaches the 1.3 % no form reaches, inside the contracts navigation reads already.
    ponytail: that arm takes the name as written, not its lemma. With a scope, `chunks` counts the scope's chunks
    linked to the entity by a `mention`, the link its count without a scope (`mention_degree`) is of.
    `find_nodes`: `embedded()` gains an `input_type` argument. The active run's means are read by a short statement
    of navigation's own, by the rule description reads them by (the run's, else its profile's); navigation imports
    nothing of description, and a test in `tests/` holds the two statements to one answer. `centring.centred` is
    the shared arithmetic; navigation takes `ig-common`'s `vectors` extra (numpy, which it has already) and becomes
    a consumer of `growth_runs_v1` in document 10 §8. No connection is held while the gateway embeds, as in search.
14. **Observability, cut to what can be read today.** Each new operation logs one JSON line: operation, status,
    seconds, the scope's shape (kinds of clause and counts of references, never a name), `scope_size`, `truncated`.
    Counters by operation are not added for these five alone: no service's API has them, and they belong to Stage
    10 for all. A0 restates Toolset §9's row so, and the traceability matrix records it.
15. **Bounds.** `limit` is every other list's: at most `IG_NAVIGATION_MAX_NODES`, its default. One setting is new, the
    most characters of a read, in `__main__.Settings` and 07 §9 and not in `env.sample` (a test refuses a variable no
    Compose file reads). `api.create` takes it with a default, since the contract test builds the app with four
    arguments.

**A4**

16. **`content` stays a string in every message**, empty when a turn holds only tool calls. One nullable less in
    the contract, `exclude_none` cannot drop the key, and description's reader of `message.content` is untouched.
17. **A request that carries tools is served by the route's own backend and model, with no fallback.** A replayed
    turn must return to the model that wrote it (Runtime AR-12). With tools, a `tool_use` stop is
    `finish_reason = tool_calls` and never `Empty`. A stop reason the adapter does not know returns no call: it is
    an upstream error the caller may retry.
18. **`replay` is the provider's assistant turn as received, and it goes back as received**: on `anthropic` the
    content blocks (`to_dict()` of each, thinking and signatures included); on `openai` the message object, every
    field the server sent. One rule for both, and a server's reasoning field returns to it without the gateway
    naming it.
19. **The history is cached, not the fixed prefix alone.** The `anthropic` adapter sets the request-level
    `cache_control` of the pinned SDK, which marks the request's last cacheable block: with an append-only history
    each request reads the one before it from the cache. Runtime §6.3 says "the stable prefix" and its cost
    estimate assumes the history; A0 rewords the rule. The provider's smallest cacheable prefix and how far back it
    looks for a marker are read from its reference when built. The `openai` adapter sends nothing: such servers
    cache a prefix themselves.
20. **The stub scripts tool calls by the state of the request**, under the provider model name `agent`: no tool
    result yet, one call of the first tool; one round answered, two calls in one turn; then text; `tool_choice:
    none`, text. Arguments are the schema's required properties filled by type. Whole and streamed forms are the
    same blocks. It serves the same script in the OpenAI shape for the second adapter.
21. **Spend.** The only paid calls are the A4 gate's: at most **240 requests** on `IG_ANTHROPIC_MODEL`, counted by
    the tool, which refuses the 241st; about 170 are planned, by block in A4.4, and the rest is one repeat of a block
    whose harness proves wrong. One exchange shows that the replay can work; twenty show how often it does: with none
    of twenty refused, the share refused is below 14 % with 95 % confidence. A3 calls no chat model; its gate embeds
    questions on the owner's embeddings server, as the page's search does.
22. **The shipped routes files do not change in A4.** No route `agent` is added: its model is AG-9's to choose, its
    window goes with the model, and a route whose caller has no service is dead configuration. A4 builds what a
    route needs (`context_tokens`, the caller `agent` in the closed list, both fields listed by `GET /v1/routes`);
    A5 adds the route with its service. A0 moves "the routes files" from A4 to A5 in Roadmap §5.

**Both**

23. **A failed gate rule.** A fault inside this plan's scope is corrected in a follow-up package of the milestone
    (as A2.7 to A2.9 were) and the rule read again. One that needs a new design (the stored counts of Toolset §9
    for a facet past the timeout; a provider that refuses the replay, which reopens AG-7) is reported with its
    figures and left to the owner. The run goes on with what does not depend on it.

## Work packages

| # | Id | Task | Type | Size |
|---|---|---|---|---|
| 0 | A0 | Plan, decisions accepted, the navigation contract ahead of its operations, the proxy's route | docs + contract + proxy | M |
| 1 | A3.1 | The scope, whole: every clause, `lexical_match_v1`, dates and kinds; the corpus's document facts | migration + code | L |
| 2 | A3.2 | `facet`, whole: its six dimensions and four orders | code | L |
| 3 | A3.3 | `find_entities` | code | M |
| 4 | A3.4 | `read` | code | M |
| 5 | A3.5 | Search inside a scope | code | M |
| 6 | A3.6 | `find_nodes` | code | M |
| 7 | A3.7 | **A3 gate** and report | measurement | M |
| 8 | A4.1 | The caller `agent`; a route's window and cap listed; the wire models in a module of their own | code | S |
| 9 | A4.2 | Tool calling on the `anthropic` backend; the stub's script | code | L |
| 10 | A4.3 | The `openai` chat adapter | code | M |
| 11 | A4.4 | **A4 gate**: the recorded exchange, and report | measurement | S |
| 12 | A34.9 | The milestone closed in the documents | docs | S |

A criterion named by its number alone is one of [Toolset §10](../agent/01-toolset-ssd.md#10-testing-and-acceptance).

A3.1 to A3.7 are one chain from A0; A4.1 to A4.4 a second chain from A0; A34.9 follows both. A3.2 to A3.6 each
need A3.1 and nothing of each other: they stand in one chain so that the owner merges without conflicts in the
router and the contract file, and a package that has to wait is moved to the chain's end.

### A0. Plan, decisions, the contract ahead

- `docs/plans/scope-and-tool-calling.md` (this plan); the milestone's row
  in `docs/ssd/12-implementation-roadmap.md` §2; the plan pointer in `AGENTS.md`.
- `docs/agent`: AG-2, AG-3, AG-7, AG-11, AG-14 accepted (Overview §10, README, Roadmap §4); Roadmap A4, the second
  adapter built; and what this plan corrects in the design, so that design and build agree:
  - Toolset §4.2: `document:<uuid>` (decision 7), a designation's rule as measured (decision 8); §4.4, §5.3: what a
    search answers, its `chunk_id` kept (decision 10); §5.5: `of_item`'s divisor (decision 6);
  - Toolset §5.1: the document facts count the documents that hold a current chunk (A3.1); §5.9: a topic the
    served run does not hold yet (A3.6);
  - Toolset §5.4, §10 criterion 3: forms, the entity's own name, the link of a scoped count (decision 13); §5.6,
    §10: offsets are a section's (decision 12); §9: observability (decision 14); §10: the criteria are read on the
    gate's corpus;
  - Runtime §6.3: `content` (16), no fallback with tools (17), `replay` (18), the cached history (19), every call
    of a turn answered (A4.2);
  - Roadmap: the A3 row and "Also gives the page" say the operations are built and the page's use of them is
    not part of this run (the owner's decision); §5: the routes files (22).
- `navigation.openapi.yaml`: the five operations of decision 2 and their schemas, marked; `tests/test_openapi.py`
  `LATER`. The scope's schema stays two levels deep, so the contract test's `shape()` needs no guard.
- `deploy/compose/Caddyfile`: `entities` in the navigation route; 11 §6. One word and one sentence.
- Check: `check.py contracts`, `tests/test_openapi.py`, the links and anchors of `docs/agent`; `tools/compose/edge.py`
  on the stub stack, which is what would fail without the route.

### A3.1 The scope, whole

- `scope.py`: the models of decision 3 with the bounds of Toolset §4.1 (8 clauses; 200 references or 20 words;
  `any` of two to four); resolution (decision 7); the fragment of every clause: `in` (document, concept, community
  of either level, chunk), `mentions` with `link`, `text`, `within: document` on those two, `dated`, `kind`, `any`,
  `not`; the two steps of decision 5; `scope_size` and `undated`.
- Migration 0041 (decision 8); `deploy/postgres/routines.sql` regenerated; its row in document 10 §8; `api.CALLS`;
  the grant test after `tests/test_ingestion_store.py`'s for `lexical_search_v1`.
- `GET /status/documents`: number of documents and chunks, the dated ones with their span, twelve kinds and
  `other_kinds`; no `ETag`. It counts the documents that hold a current chunk, not every row of `documents_v1`:
  a deleted document and one not yet sealed are in no scope, and the number must be the empty scope's
  `scope_size.documents`. It reads dates and kinds with the scope's own fragments. Statement in `served.py`,
  route in `scoped.py`, which this package creates with the log line of decision 14.
- `tests/ingestiontest.add` gains a title, metadata and offsets, which the fixtures lack.
- Docs: 02 §5 (the two keys), §6.4; 07 §3, §6.1, §7, §9, §10; document 10 §8; `AGENTS.md` layout.
- Tests. The scope has no operation of its own yet, so it is tested as a function on the fixture's database: each
  clause's chunks against a count made from the tables without it (criteria 8, 9 and 11 at the fixture's size).
  Unit: the parser on the grammar and each bound, an unknown key, an unknown reference. References: a document by
  its UUID selects its chunks; a malformed UUID is `invalid_request`, an unknown one `not_found`, neither a server
  error. Words: the thirteen
  measured cases as a test; a plan that uses the lexeme index. Dates: another form, a month 13, a value that is no
  string; a `kind` that is an object or too long; `undated` with one and with two `dated` clauses. Nodes: a merged
  concept and a split community resolved, a community outside the served run. Every fragment's statement through
  `navigationtest.planned` (no sequential scan), also on tables without statistics. The facts: a deleted document
  and one not yet sealed are not counted, and the documents' number equals the empty scope's; the statement timed
  on a fixture of the reference corpus's number of documents.

### A3.2 `facet`, whole

- `facet.py`: `by` document (`title`, `date`, `kind`), concept, community (`level`), entity (`labels`, `link`,
  `anchor_status` as Toolset §5.5 on `develop` names it, `specificity`), label, chunk (`weight`, `snippet`, its
  document); `chunks`, `share`, `of_item` (decision 6); orders `chunks`, `of_item` (two chunks at least), `own`
  (the default with entities), `date` (newest first, dateless last, ties by reference); `total`, `truncated`.
- **The cursor is a place in the list**, as the children's pages have it. Every page counts every item anyway, and one
  rule serves every order: a key would have to carry a ratio, a date or a sum of weights. It holds because the order
  is the same at each call: ratios come of integers, a chunk's weights are summed in one order, ties go by reference.
  A cursor is not bound to a basis: each page says its own, and a reader that pages sees a change.
- `scoped.py`: `POST /chunks:facet`; the settings of decision 15.
- Docs: 07 §6.1, §7; the README where it lists what the API offers.
- Tests: `share` and `of_item` on hand-computed cases, one a chunk in two concepts of one community, one an entity
  linked by both links; `of_item` at most 1 in every case; criterion 2 against `GET /nodes/{node_ref}/documents`;
  every dimension against counts from the views; the date order read in pages over several documents of one date;
  paging neither repeats nor skips, in each order, over items whose ratios are equal and items whose ratios
  differ in a late digit; a cursor this API did not give is `invalid_request`.

### A3.3 `find_entities`

- `entities.py`, `POST /entities:search` (decision 13): `ig_common.forms.words` on the name; the matches `exact`,
  `words`, `prefix`; order by `mention_degree`, then id; `labels`, `scope` (the scope's chunks linked by a
  `mention` counted, an entity with none left out), `status`, `redirect`.
- Tests: criterion 3 on `entitytest`'s fixtures; a name's case forms; an entity with no projectable form found by
  its own name; one name on two entities returns both; with a scope, `chunks` equals the count from
  `chunk_entities_v1` over the scope's current chunks, and an entity linked to none of them, or by a `name` link
  alone, is absent.

### A3.4 `read`

- `ig_common/documents.py` gains `extract()` and `GAP` (decision 12).
- `reading.py`, `POST /chunks:read`: references (chunks, documents), a scope, `from`, `around` 0 to 3, `max_chars`
  under its setting; one extract per document in `ordinal` order; the shared budget; `complete`, `next`, `left`.
  - Windows of `around` that touch or overlap are merged by `ordinal` before the join, so no chunk comes twice. The
    merged list is made first and is the same in every call; the budget, `from` and `next` move along it.
  - `from` needs exactly one document in `refs` and names a current chunk of it: otherwise `invalid_request`, or
    `not_found` for a chunk that is not there.
  - `next` is the first chunk of that list that the extract did not reach.
  - An extract holds whole chunks, its first also where its part of the budget is shorter; only a chunk longer than
    the whole budget is cut (Toolset §5.6).
- Tests: criteria 4 and 10; unit, a join with an overlap, with a gap, across two sections; two hits two chunks
  apart with `around: 2` give one run; read on by `next` with `around` returns every chunk of the scope once.

### A3.5 Search inside a scope

- First commit: `scope` and `reach` in the request, which now refuses a key it does not know; `document` in a
  result, and `in_scope`, `scope_size` and `resolved` with a scope (decision 10), in the contract file.
- `api.py`: `SearchRequest` forbids extra fields (decision 3).
- `search.py`: `SNIPPETS` joined to the document; `find` takes a compiled scope; statements for the scoped lexical
  ranking (decision 9) and the exact cosine over the scope's vectors. **In `bridge` mode the seeds are the scope's
  two best**, not the corpus's; a bridge is kept when it lies in the scope, or with `reach: corpus` kept anywhere
  and flagged by `in_scope`. `BRIDGE` and `PROFILES` keep their names, which the retrieval harness imports.
- Tests: criterion 7; a scope whose hit for a common word stands below the corpus's candidates (their number set
  to two) still returns it; a scope whose best chunks are not the corpus's best seeds from its own; the scoped
  cosine against one made from the views; `reach`; `scope` misspelt is `invalid_request`; without a scope, the
  search fixture's answers equal those saved from `develop` in every field that existed.

### A3.6 `find_nodes`

- `nodes.py`, `POST /nodes:search` (decision 13): the question as a passage, centred, ranked by cosine to the
  active concepts' centroids; a topic with its community and domain; `level` 1 and 2 grouped (best topic's score,
  `concepts` among the 50 leading); the fallback by words in titles and top terms, `mode_used: lexical`.
  With `parent`, the topics under it are the candidates first, and the 50 leading are counted among them: counted
  over the corpus, a small domain would show no topic at all.
  - Active means the concept's status: a dormant one, left without a chunk, is no candidate.
  - **A topic grown after the served run is in no community yet.** It is listed at level 0 without `community` and
    `domain` (an outer join to the served run's members), stands in no group at levels 1 and 2, and is under no
    `parent`. A scope may name it all the same: a concept is read in the active growth run.
- The means' statement of decision 13, in `nodes.py`; `api.READS`, document 10 §8 (the consumer).
- Tests: unit, the grouping, with and without `parent`; integration with the fake gateway of
  `tests/ingestiontest.py`, a question whose vector is a centroid ranks its concept first, with and without a run
  that centres; a dormant concept nearest the question is not returned; a concept newer than the served run comes
  at level 0 without a community and in no group; the fallback. In `tests/`: for a run that centres by its
  profile and one that keeps means of its own, navigation's statement and description's `FRAME` give the same
  means.

### A3.7 A3 gate

On a copy of the lifelong corpus's database in a Compose project of its own, built from the chain's head, with
synthetic `date` and `kind` values written on the copy (some valid, some of another form, some absent). Rules are
committed to the report, dated, before the first run. Tool: `tools/compose/scopes.py`, after `passports.py`: it
calls the service through the proxy and counts from the contract views as an administrator.

| Read | Passes when |
|---|---|
| criterion 1 | for 200 seeded random scopes of one to four clauses, `facet` by every dimension equals the counts from the views in `chunks`, `share` and `of_item`: zero differences, and no `of_item` above 1 |
| criteria 2, 3 | a node's documents by `facet` against the node's documents operation; every form of `forms_v1` returns its entity as `exact`, and every mentioned entity is returned for its own name |
| criteria 4, 10 | `read` never passes `max_chars` and repeats no overlap; read on by `next`, every current chunk of a document comes once, in order |
| criteria 7, 8, 9, 11 | each equals its count made without the service; `undated` equals the dateless documents of the scope's other clauses |
| criterion 5 | the same unscoped requests answered by the image of `develop` before A3 and by the chain's head are equal in every field that existed; the retrieval gate of 07 §10 is run again with `tools/retrieval/harness.py` where its inputs are at hand on the host, and holds |
| the timeout | none of the 200 scopes, and none of eight scoped searches of several words sent at once, fails with a cancelled statement |
| the contract | every answer validates against the contract file |

Reported, not pass or fail: latency of each `by` against the scope's size, the whole corpus included, and how far
it is from the statement timeout; a scoped lexical ranking for a common word and for a question of several words,
alone and eight at once (TQ-2); `GET /status/documents`; for 200 sampled chunks, whether `find_nodes` given the
chunk's own text leads with the topic the chunk activates most (a check that the question is prepared as the run
prepares a chunk, not TQ-6, which needs the planted corpus).

### A4.1 The caller, the window, the wire models

- `ig_llm_gateway/wire.py`: the request and reply models moved out of `api.py`, unchanged.
- `Caller` and the contract's `X-Caller` gain `agent`. `ChatRoute.context_tokens`, required of a route that names
  that caller. `PUBLISHED` and `RouteInfo` gain `max_tokens` and `context_tokens`; the contract's `Route`.
- Docs: 08 §3.1, §6. Tests: the route list; a route for `agent` without a window is refused at load.

### A4.2 Tool calling on the `anthropic` backend

- First commit: the contract file, as Runtime §6.3's table has it, with decisions 16 to 19.
- `wire.py`: request messages by role (`system`, `user`, `assistant` with `tool_calls` and `replay`, `tool`);
  `tools`, `tool_choice` (`auto`, `none`); the reply's `tool_calls`, `replay`, `finish_reason` with `tool_calls`.
  Refused as `invalid_request`: `stream` with `tools`; `tool` messages that do not answer the calls of the
  assistant turn before them one each, none missing, none twice, none unknown; a `system` message after the first other
  one. The provider refuses such a history
  anyway, and the gateway's refusal says which call.
- `chat.py`: `translated` builds block lists (a replayed assistant turn as stored; the `tool` messages after it as one
  `user` message of `tool_result` blocks in the calls' order); `Call` and `arguments()` carry the tools, each strict
  unless the caller says otherwise, the choice, and the request-level cache marker (decision 19); `answered` returns the
  calls and the replay; `ended` by decision 17; with tools the answer is read as a stream and returned whole. Every stop
  reason of the pinned SDK is mapped. **Written against the SDK as installed and the provider's reference, read when
  built, not from memory.**
- `api.py`: `prepared` by decision 17; `complete` returns the new fields.
- `stub.py`: decision 20; contents as block lists; one form of `think` whole and streamed. It keeps no memory of
  earlier requests: the cache is the provider's, and the gate reads it there.
- Docs: 08 §6 (three sentences there contradict tool calling today), §7, §10.
- Tests, in a new `test_chat_tools.py`: two rounds through the real SDK against the stub on loopback, the replayed
  blocks equal as JSON in the next request; several calls in one turn answered in order; `none`; each refusal, a
  call left unanswered among them; an unknown stop reason; the marker in what `arguments()` builds for a request
  with tools; no fallback with tools; a text chat unchanged; description's fake `Chat` still validates.

### A4.3 The `openai` chat adapter

- `ig_llm_gateway/openai_chat.py`: text whole, text streamed, tools whole, over the gateway's `httpx` client to
  `{base_url}/chat/completions`, reusing `api._failure` and the `Piece` and `Answer` types. The contract is in this
  shape, so the mapping is field for field; `usage` in a stream is asked for by `stream_options`. A route's
  `effort` and `thinking` are not sent on this backend. `strict` is not sent: the caller validates the arguments.
  A replayed assistant message goes back as the server sent it (decision 18).
- `Config._references_exist` takes `openai` for chat; `Gateway` chooses the adapter by the backend's type.
- `stub.py`: `/v1/chat/completions` in the OpenAI shape, with the script of decision 20 and one field of its own
  in the assistant message, which must come back.
- Docs: 08 §3.1 (the sentence that defers this adapter), §6. Tests: a new `test_chat_openai.py`, the rows of
  A4.2's on this backend, and the error table.
- No server is recorded: none is named. The tool of A4.4 records the `anthropic` backend alone and refuses another; a
  record of a named server is a package of its own.

### A4.4 A4 gate

Tool: `tools/gateway/rounds.py <routes file> <route>`: the gateway's app in process, synthetic tools over made-up data,
questions that need them, then each reply returned unchanged with its results until the model answers in text; it saves
what the gateway sent and received. One of the two tools takes the scope, its schema read from `navigation.openapi.yaml`
as A0 commits it, references inlined: the provider is shown the largest schema A5 will send, and the A4 chain waits for
nothing of A3's. The system text is made-up lines, half as long again as the largest smallest-cacheable-prefix the
provider's reference names for any model, read when built: the model is configured by reference and unknown to the plan,
and the cache rule must test the adapter's marker, not a model's floor. The first answer's prompt tokens confirm the
size before the second request is sent. The routes file is the gate's own, kept outside the repository: the `anthropic`
backend, the configured model, `thinking: adaptive`. The key reaches the process by reference from the owner's `.env`
and is never printed.

The calls, by the question each block answers. The rules are committed to the report, dated, before the first call.

| Block | Question | Calls |
|---|---|---|
| E1 | twenty exchanges of two tool rounds or more: is a replayed turn accepted every time, does the chain end in text | about 80 |
| E2 | two conversations of twelve rounds: does the cache follow the growing history, what does a round cost and take | about 26 |
| E3 | 24 questions, each asking for one scope, with the tool strict and not: does the model write the grammar of AG-2, does the provider take its schema, does strictness earn its place; and one request with the scope in as many strict tools as A5's catalogue has | about 50 |
| E4 | a tool's error handed back, several calls in one turn, `tool_choice: none` after tools: ten exchanges | about 16 |

| Read | Passes when |
|---|---|
| the contract tests | A4.2's and A4.3's pass with the stub |
| the exchanges (E1, E2, E4) | every request that replays a turn is accepted; every exchange ends in a text |
| the replay | the blocks sent back equal the blocks received, as JSON; thinking blocks are among them |
| the cache (E1, E2) | every request after an exchange's first reports cached prompt tokens above zero |
| the spend | 240 requests at most |

Reported: E3's share of scopes that parse, and of those that select what the question asks, strict and not; tokens
per round, and the cached ones against the prompt of the request before, which says how much of
the history was read from the cache; time per round; whether the provider takes the scope's schema as a
strict tool and, if not, which keyword it names (A5's catalogue then sends that tool's schema reduced, the caller's
own validation unchanged). The saved exchange, which holds no corpus text, becomes the fixture of a unit test that
replays the adapter's mapping without a provider.

### A34.9 The milestone closed

Roadmap §3 of `docs/agent` (A3 and A4 built, with what the gates told); 12 §2; the README; `AGENTS.md`.

## Left out on purpose

- The agent, `notes`, the tool catalogue, the route `agent` and its token (A5); a server for outside agents (A6).
- Any page feature; any loader that writes `date` or `kind`; holding the two keys to a basis (AG-14).
- Stored counts per community and label; a vector index; a word index on forms; a stemmed lexeme column; a
  lexical function that takes the scope.
- TQ-1 (it needs a labelled sample) and TQ-6 (it needs the planted corpus).
- Streamed tool calls; a forced tool.
- Request counters by operation in any service (Stage 10).

## Working rules for every PR

- `uv run python scripts/check.py` before every commit that changes code; `check.py contracts` for a docs-only one.
- The specification changes in the PR that builds it; a name enters document 10 there; a deviation is recorded in
  `docs/ssd/traceability-matrix.md`. A schema change is a new migration; `routines.sql` is regenerated.
- An independent review of the diff before the PR is opened, its findings applied or declined in the PR's body;
  review comments get threaded replies.
- Wording names no example topic; test data is synthetic; no machine path, sibling folder or environment name in a
  repository file. The branch's diff and the PR's text are searched for such words first.
- Issues in Ukrainian, PRs and commits in English, no attribution trailer. Only the owner merges.
- A measurement records its rules, dated, before its first run; a report gives counts and codes, no corpus text.
- No module above 1,000 lines.

## Verification

- **Per PR**: the full gate against a scratch PostgreSQL of CI's image, and the package's named tests.
- **A3, end to end**: on the gate stack, through the proxy with a reader's headers, the roster flow's first steps
  by hand (`find_entities` → `facet` by document within a document-level clause → `read` on with `next`), then
  `tools/compose/scopes.py`; `tools/compose/edge.py` for the new route.
- **A4, end to end**: on the stub stack, two tool rounds through the gateway on each backend type; then
  `rounds.py` once, and the unit test that replays a recorded exchange.
- **Regression**: the unscoped search (criterion 5); a text chat and description's summaries on the stub stack
  (the parity workflow's end-to-end run); the lifelong stack untouched.

## Risks

| Risk | Answer |
|---|---|
| A facet by entity over the whole corpus passes the statement timeout | measured at the gate and reported with the design's own answer (stored counts); not built here (decision 23) |
| `of_item`'s divisor, counted at each call, is what makes a facet slow | the gate times it apart; the stored degrees are the named shortcut (decision 6) |
| Eight scoped lexical rankings at once press on the database | each costs one of today's lexical searches; timed at the gate alone and eight at once, with the design's answer (a function that takes the scope) left to the owner |
| A table without statistics turns a join over the views into a whole-corpus read (seen in A1) | every new statement is planned on the fixture in that state too; the scope is materialised (decision 5) |
| Another PostgreSQL version splits a designation differently | the thirteen cases are a test, run on the image Compose and CI pin |
| The scope's schema makes the contract test loop | typed without recursion (decision 3) |
| The move of `extract()` changes a description's text | the function moves unchanged; description's tests are the check |
| The configured model refuses `thinking: adaptive` | the tool stops with the provider's refusal; no other model is called without the owner's word |
| The provider refuses the replayed turn | reported; AG-7 is reopened before A5, as the roadmap says |
| The provider refuses the scope's schema as a strict tool | reported with the keyword; E3 then runs with the reduced schema, inside the cap |
| The cache reports nothing though the marker is sent | the rule fails and says so; the provider's smallest prefix and look-back are read first, the marker's place second |
| The cache reads less than the whole history in some round | not a failure of the rule: reported per round, for A5's cost estimate |
| A caller outside the repository sends search a key it does not know | none is known; from A3.5 it is told `invalid_request` and not answered wider than it asked |
| An OpenAI-compatible server refuses a field of its own message sent back | met when a server is named; the adapter then drops that field for it, stated in 08 |
| The retrieval gate's inputs are no longer on the host | the comparison with `develop`'s image stands alone, and the report says the gate was not rerun |
| The embeddings server is away at the gate | the lexical, facet and read rules do not need it; the dense ones are reported as not run |
| Two chains touch the same four files | small rebases (decision 1) |
