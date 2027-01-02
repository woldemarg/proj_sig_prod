# 03. Working Memory Specification

| | |
|---|---|
| **Status** | Accepted on 2026-12-25 and built in increment A5 ([13 §7.5](../ssd/services/13-agent-ssd.md)); the library of section 9 stays open (AG-10) |
| **Owner** | `agent` |
| **Decisions** | AG-6, AG-10 in [Overview §10](00-agent-overview.md#10-decision-register) |

Evidence tags as in the [Overview](00-agent-overview.md). An untagged statement is of the built system, but for section
9; where it and [13](../ssd/services/13-agent-ssd.md) differ, 13 holds.

---

## 1. Purpose and scope

A question that takes forty tool calls reads far more text than the model should keep in front of it, and most of
that text matters for one step only. The agent therefore keeps a **workspace**: a small set of notes it writes as it
works. A finding is written down once, with its sources; the text it came from can then leave the context, and the
answer is composed from the notes.

**Responsible for:** the workspace's layout; a note's form; the `notes` tool; how notes are stored, bounded,
exported and deleted.

**Not responsible for:** when the model writes a note, which the system prompt and the loop decide
([Runtime §7](04-agent-runtime-ssd.md#7-processing-logic)); anything in the graph: a note never changes the corpus.

---

## 2. What the design takes from elsewhere

| From | Taken | Evidence |
|---|---|---|
| Claude's memory tool | the six file commands (`view`, `create`, `str_replace`, `insert`, `delete`, `rename`) and the rule that the application stores the files | [Reference] [Overview §5.4](00-agent-overview.md#54-claudes-memory-and-context-management) |
| Claude Code's memory | an index that is always in context, one line per file; a file read only when its line says it is needed | [Reference] the same |
| The Open Knowledge Format | a file per piece of knowledge, Markdown with YAML front matter; `sources` with a footnote per claim; who generated and who verified; `index.md` and `log.md` | [Reference] [Overview §5.3](00-agent-overview.md#53-the-open-knowledge-format) |
| This system | references that stay valid (`node_ref`), a basis on every read, one PostgreSQL cluster | [Existing] [10 §2](../ssd/infrastructure/10-contracts-and-data-models.md#2-core-identifiers), [10 §9](../ssd/infrastructure/10-contracts-and-data-models.md#9-http-api-conventions), [ADR 0002](../ssd/adr/0002-postgresql-single-system-of-record.md) |

The format is followed so that an exported workspace is readable without this system, by a person or by another
agent. Nothing depends on an outside library: writing the format is a function that renders rows as text.

---

## 3. Functional requirements

| # | Requirement |
|---|---|
| WM-1 | A session has one workspace. It lasts as long as the session, across its questions. |
| WM-2 | The workspace's index, one line per note, is in the model's context at the start of every turn and of every fresh context within one; a change is shown as the line it changed. |
| WM-3 | A note has a type, a title, sources, and a body in Markdown, whose first line says in the index what it holds. |
| WM-4 | A source of a note meets the rule of an answer's citation: it is in the session's ledger, and the text of a chunk, or of a chunk of a document, was returned, of which a listing's snippet is a part. A note cannot cite text the agent was not given, or a node or an entity no tool returned. |
| WM-5 | The model reads, creates, edits, renames, deletes and searches notes with one tool. |
| WM-6 | Every step of the loop is logged in the workspace's log without the model's doing. |
| WM-7 | A note records the basis it was written on, and the scope it was drawn from when there is one. |
| WM-8 | A workspace can be exported as a bundle of files in the Open Knowledge Format's layout. |
| WM-9 | A workspace is readable by the user who owns the session and by nobody else through the API. |
| WM-10 | Notes are bounded in number and size, and a session's data is deleted after a retention period. |

---

## 4. The workspace

```text
index.md                       generated: the catalogue, one line per note
log.md                         generated: the steps, newest first
plan.md                        the question, what is covered, what is left
findings/<slug>.md             a statement with its sources
entities/<slug>.md             what was learned about one entity
nodes/<slug>.md                what was learned about one domain, community or topic
answers/<n>.md                 generated: what the session's turn <n> answered
```

- **`index.md`** is rendered from the notes on every read: a heading per folder, then one list line for each note,
  newest last: its title as a link to its path, then its description. The model never writes it, so it cannot be wrong.
  The root index carries the format's version. In an opening it is bounded: the newest lines that fit the profile's
  `context.index_chars`, then a count of the older notes by folder
  ([Runtime §7.4](04-agent-runtime-ssd.md#74-context)); `view` shows it whole and `search` finds in it.
- **`log.md`** is rendered from the turn's steps ([Runtime §5](04-agent-runtime-ssd.md#5-data-model-and-persistence)): a
  dated entry per tool call with the tool, the shape of its input and the counts of its result. No corpus text. It is
  what a fresh context reads to learn what was already done.
- **`answers/<n>.md`** is the answer to the session's question `<n>`, counted from the first, under its question as the
  title, with the tables that it included in their places. It is opened, searched after the notes and, in the whole
  index, listed as a note is, and no command changes it. An answer does not include it, since it would hold all that it
  included too: it tells anew what it needs, and names the earlier one by its question. A question without an answer has
  no such note. What a conversation told is so as near as what its turns wrote down.
- **`plan.md`** is the one note every session has. The loop creates it with the question; the model may keep in it the
  sub-questions it raised, what it covered and what is left. From version 3 of the system text on it is not asked to,
  and sees the plan in an opening, in the index and in a search of its notes only once a line stands in it. For a sweep
  over forty domains it is the list of domains with a mark on each: found; looked and found nothing; not visited. The
  answer reports the three apart ([Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)). [Measured]
  The models do not keep it: it was written in 1 % of the long turns of one and 14 % of the other's, and never as a list
  of what to do. Two ways for the loop to keep it were studied, and neither is built
  ([report](../reports/agent-service.md#what-the-plan-is-for-a-study-on-two-models-2026-12-29)).
- The three folders are the three kinds of thing an answer is made of. A path is words of small letters and digits, of any
  alphabet, with hyphens between them, one folder deep.

Types:

| `type` | Is | Must have |
|---|---|---|
| `plan` | the state of the work | a body |
| `finding` | a statement the answer may use | at least one source cited in the body, or a `scope`: a count, or an absence, rests on the scope it was counted in (section 5) |
| `entity` | what the corpus says about one entity | `resource`, the entity's reference; sources |
| `node` | what was learned about one node of the map | `resource`, the node's reference; a source for every statement of what its text says |

---

## 5. A note

Stored as fields; shown to the model, and exported, as a file:

```markdown
---
type: finding
title: Two names occur together in one part of the corpus
description: Both names appear in the same passages of three documents. The latest of them
tags: [co-occurrence]
sources:
  - {id: c1203, resource: "chunk:1203", title: "<title of its document>"}
  - {id: c4410, resource: "chunk:4410", title: "<title of its document>"}
generated: {by: "agent:<agent profile id>", at: "2026-12-22T10:14:05Z"}
status: draft
basis: {epoch: 118, run_id: "5f0c2c1e-8a57-4d0e-9d6b-3b8f0a1c7d42"}
scope: {"all": [{"mentions": ["entity:5512"]}, {"mentions": ["entity:871"]}]}
---

Both names appear in the same passages of three documents.[^c1203] The latest of them
describes the link as ended.[^c4410]

[^c1203]: chunk:1203
[^c4410]: chunk:4410
```

| Field | Meaning | Origin |
|---|---|---|
| `type` | one of section 4 | the format's one required key |
| `title`, `description` | the name and the index line. The service makes the description, so that it is never behind the body: the body's first line of words, less its marks, at most 200 characters; the title, where the body opens with a heading or a table; the question, for the plan | the format |
| `resource` | what the note is about, as a `node_ref`; a `node_ref` has the form of a URI | the format |
| `tags` | free words | the format |
| `sources` | what the note's statements rest on: `id` (the footnote's name), `resource` (a `node_ref`), `title`. One whose `id` is itself a reference is left out as given: a reference in the body stands for itself | the format |
| `generated` | who wrote it and when: `agent:` and the agent profile | the format |
| `verified` | who confirmed it: `human:` and a user id. Nothing sets it in the first version: a person's word on a note begins to matter with the library (section 9) | the format |
| `status` | `draft` as written; `stable` once the turn's answer used it; `deprecated` when a later step contradicts it | the format |
| `basis` | the epoch and the run that the graph's answers were of when the note was last written | an extension key |
| `scope` | the scope a finding was drawn from ([Toolset §4](01-toolset-ssd.md#4-the-scope)), so the finding can be run again | an extension key |
| `continues` | the path of the note this one goes on from, when a table outgrew one body | an extension key |

Rules:

- **A statement names its source**, in one of two ways: by a footnote whose id is one of the note's `sources`, or as an
  answer does, by the reference in square brackets, `[chunk:1203]`; a bare one that meets the rule counts as such, and
  one that does not is text, as in a list of what is still to be read. The definitions of footnotes at the end are
  rendered from `sources`; the model writes the marks only, and a body that holds a definition is refused. A reference
  cited in the body is listed in `sources` by the service, the reference itself being its id, unless the note lists it
  already, and is left out again once no mark names it. The body is stored as it was written, so `str_replace` finds
  what the model wrote; where a note is shown to a reader or copied into an answer, each footnote mark is written as the
  reference it names. One kind of statement needs none: what the tools say of the note's own `resource` (a node's
  description, terms and counts; an entity's degrees). The `resource` is its source, and it is in the ledger. What the
  text says, in any note, is cited by the chunk or the document that was read.
- **A source meets the rule of a citation**, the table of
  [Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding), in the session's ledger: a chunk was read,
  not only listed; a document had a chunk read; a node or an entity was returned by a tool. A
  write that cites anything else is refused, naming the reference and saying to read it first. One rule in both places
  means that an answer written from notes, after a hand-off or in a later turn, cannot fail on a source that a note
  was allowed to hold.
- **A count rests on the scope.** A statement of how many chunks, in which nodes, comes from `facet` or `map` and has
  no chunk to cite; nor has a statement that a part of the corpus holds nothing. Its evidence is the note's `scope`
  and `basis`, which let it be counted again, and the nodes and entities it names, which it cites as sources where
  it names any. So a finding with a `scope` needs no other source, and a finding without one needs a source. A scope
  with a `dated` or a `kind` clause reads the documents' metadata as it stands: its count is the same at its basis
  only while no document of the scope was registered again ([Toolset §4.2](01-toolset-ssd.md#42-belonging)).
- **A list gathered over many steps is one note.** An answer that is a list or a table (the items found, each with
  what was found about it) is kept as one `finding` whose body is a table: a row per item, each row with its
  footnote. Rows are added as they are confirmed, by `insert` at the end. A body that is full is continued in a
  second note, created with `continues` naming the first: the full note needs no further write, and the service
  knows a table's notes and their order without reading a sentence. A note has at most one continuation, so a table
  is a chain. At 8,000 characters a body holds some 70 to 100 short rows, and fewer rows of several columns. Forty
  notes of one row each would serve the index and nothing else: after a hand-off, and at a budget's end, the answer
  is written from the notes themselves, within a bound ([Runtime §7.4](04-agent-runtime-ssd.md#74-context)), so what
  the answer needs must sit in few of them.
- **An answer keeps what it included.** A table note that an answer includes is copied, its title and body, into the
  stored answer ([Runtime §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)), its footnote marks written as
  references: two notes of a chain may give one id to two chunks. The note stays free to
  grow, to be renamed or to be deprecated in a later turn, and no stored answer changes with it.
- **A contradicted note is deprecated, not deleted**, and says what replaced it. The log then stays true and the
  answer leaves it out.
- **No score.** The format keeps none, and a number the model made up for its own confidence would be read as a
  measurement. What a note rests on is its sources.
- **A conclusion is marked.** A statement the agent drew from counts or from several sources (that an item has one
  provider, that two sources differ) says so in its row or its sentence, and names the rows or the `scope` it was
  drawn from. What a passage states is cited by its chunk, as before. The answer keeps the two apart
  ([Runtime §7.2](04-agent-runtime-ssd.md#72-the-loop)).
- **Text quoted from the corpus stays short.** A note says what was found and points at the chunk; the chunk is read
  again when the wording matters.

---

## 6. The `notes` tool

One tool with a `command`, sent with `strict: false`, since `create` takes a scope
([Runtime §6.3](04-agent-runtime-ssd.md#63-the-gateways-chat-with-tools)); its arguments are checked here. A note's text
is `content` in every argument and every result, and `body` in the store and the contract:

| Command | Input | Does |
|---|---|---|
| `view` | `path?`, `line?` | without a path: the index. With one: the note's path, title, status, `resource`, `scope` and `continues`, its body after so many lines, as many as fit, with the line to go on from, and what the footnotes of those lines stand for. `log.md`: the last 200 calls. `answers/<n>.md`: an earlier answer (section 4). |
| `create` | `path`, `title`, `content`, `resource?`, `tags?`, `sources?`, `scope?`, `continues?` | writes a new note, whose `type` is that of its folder; refused when the path exists, but for `plan.md`, which is there from the start: its text is replaced, and without `content` it is shown |
| `str_replace` | `path`, `old`, `new`, `sources?` | replaces text of the body; `old` must occur exactly once |
| `insert` | `path`, `content`, `line?`, `sources?`, `title?`, `resource?` | inserts text into the body after a line: at the end where none is named, at the start for 0, so a row is added without reading the note first. A note that is not there is begun with the text, under `title` or a title made from the path, and with `resource`. A text that the note holds already, as whole lines, is refused |
| `delete` | `path` | removes a note; `plan.md` cannot be removed |
| `rename` | `path`, `to` | gives a note another name in its folder; `plan.md` keeps its own |
| `search` | `query` | notes whose title, description, tags and body hold all the words, each with the first line that holds one |
| `deprecate` | `path`, `reason`, `replaced_by?` | sets the note's `status` to `deprecated` and adds the reason, and the path of the note that replaces it, to the body; `plan.md` cannot be deprecated. The note takes no edit after that, and may be renamed or deleted |

- The first six are the commands of Claude's memory tool [Reference], so a model that knows that tool needs no new
  habit. `search` is added for a workspace too large to scan by its index, and `deprecate` because a contradicted note
  is kept (section 5).
- **`create` asks for the text and no summary of it.** [Measured] With a `description` and a `body` side by side, an open
  model of 26 billion parameters wrote the first and left the second out in most of its calls, and sent the same call
  again after the refusal; with `content` alone it writes the note ([report](../reports/agent-service.md)). What the index
  says is therefore made from the text (section 5).
- **The front matter is not edited as text.** `create` takes its fields as arguments, and `str_replace` and `insert`
  may add `sources`; the service renders the YAML. A model cannot leave a note with front matter that does not parse.
- `status` has two writers: the loop sets `stable`, and `deprecate` sets `deprecated`. No other command changes it.
- `continues` is set by `create` and kept true by the service: when a note is renamed, the note that continues it
  names its new path; when one is deleted, the note that continued it continues what the deleted one continued.
- Every result is short: the path, what changed, and the note's index line when it changed. The whole index comes
  with an opening and not with every write: a workspace of 40 notes has an index of about 10,000 characters, and
  thirty writes would carry it thirty times. A refusal is an error with the rule
  it broke, which the model can act on ([Toolset §8](01-toolset-ssd.md#8-what-a-tool-result-looks-like-to-the-model)).
- ponytail: `search` compares words as they are written, through the notes that the turn has in memory; full text of the
  database, or an index of vectors, when a workspace holds more notes than its index can list.

Validation, on every write:

| Rule | Value |
|---|---|
| a path's form | `plan.md`, or `findings/`, `entities/`, `nodes/` and a slug of small letters and digits of any alphabet with hyphens between them, `.md`; `index.md`, `log.md` and `answers/` are reserved. A path is brought to that form and not refused for its capitals, spaces or signs, or for a missing `.md` |
| sizes | a title and a tag at most 200 characters, a line each; a body from 1 to 8,000; a scope at most 2,000, since every view of the note shows it; at most 20 tags, and 200 sources in one call; a workspace at most 200 notes (starting values). A write that would pass a body's bound is refused, and the refusal says to go on in a note created with `continues` |
| `continues` | names a note of the same folder that no other note continues |
| type rules | the table of section 4 |
| sources | each `resource`, and each reference cited in the body, meets the citation rule in the session's ledger (section 5); each footnote in the body names a source of the note. A refusal names the reference and the rule |
| scope | it parses by the grammar of [Toolset §4](01-toolset-ssd.md#4-the-scope), and every reference in it is in the session's ledger |

---

## 7. Data model and persistence

In the `agent` schema ([Runtime §5](04-agent-runtime-ssd.md#5-data-model-and-persistence)):

| Table | Key | Main columns |
|---|---|---|
| `notes` | (`session_id`, `path`) | `note` (jsonb): the fields of section 5 and the body, with `updated_at` |

- Rows, not files: the database is the system of record
  ([ADR 0002](../ssd/adr/0002-postgresql-single-system-of-record.md)), a second replica of the service sees the same
  workspace, and a session's deletion is one statement.
- A turn reads its session's notes once and keeps them in memory, since one process alone runs a session's turn. What a
  call changed is written in the transaction of its step.
- `index.md`, `log.md` and `answers/` are never stored: they are rendered from `notes`, `steps` and `turns`.
- A note's history is the steps that wrote it: each write is a step with its input. No version table.

---

## 8. Lifecycle

```mermaid
flowchart LR
    Q["a question"] --> P["plan.md created"]
    P --> L["loop: tools"]
    L -->|"something learned"| N["note written<br/>with sources"]
    N --> I["index re-rendered<br/>into the context"]
    I --> L
    L -->|"done or budget"| A["answer composed from notes<br/>their status: stable"]
    A --> F["follow-up question:<br/>starts from the index"]
    F --> L
    A --> X["export: a bundle of files"]
```

- **A turn starts from the index.** A follow-up question does not replay the earlier turn's messages: it starts with the
  question, the index, the plan if it has a line and the session's earlier questions and answers, as many whole as a
  bound of the profile holds (`context.recall_chars`), and opens the notes, and the earlier answers that had no room,
  where it needs them. A short answer writes no note, and a question about "the second of those", or about the first
  thing asked, must still mean something.
- **What a context read is in the notes before it is left.** Within a long turn, and at a budget's end, the loop writes
  it down itself, as `findings/read-N.md`, whether or not the model has kept notes ([Runtime
  §7.4](04-agent-runtime-ssd.md#74-context)), and opens the notes itself: the next context, or the answer, has before it,
  whole, those the turn wrote or changed, the most recently changed first, and after them those it opened.
- **The answer cites what was read**, through a note or directly: a question that one reading answers needs no note. The
  notes an answer used become `stable`: those it included, and those its turn wrote or opened that rest on a source it
  cites. A table note is included in the answer by its path and not written again ([Runtime
  §7.5](04-agent-runtime-ssd.md#75-the-answer-and-its-grounding)).
- **Export.** `GET /v1/corpora/{corpus_id}/agent/sessions/{session_id}/workspace` gives the notes as JSON, or, asked for
  `application/zip`, the files of section 4 as an archive: a bundle another tool can read. It leaves out `answers/`,
  which are the session's turns and are read there.
- **Retention.** A session and its notes are deleted `IG_AGENT_RETENTION` after its last turn, or by its owner at
  any time.
- **A basis that moved.** A note names its basis. When a later turn reads the graph on another, the loop tells the
  model once; a reference to a node that has merged or split still resolves to its successors
  ([Toolset §4.4](01-toolset-ssd.md#44-resolution-and-errors)). Nothing rewrites a note.

---

## 9. Notes beyond a session

[Open] (AG-10). A finding that an analyst has verified is knowledge about the corpus, and the next session would
start better with it in its index. A **library** of the corpus would hold such notes: promoted from a session by a
person, `verified`, shared by every session of the corpus, and exported as one bundle. It is not in the first version
because two things are undecided:

| Question | Needed |
|---|---|
| Who may promote a note, and who sees the library? | a role decision: today a role holds for a whole corpus ([10 §12](../ssd/infrastructure/10-contracts-and-data-models.md#12-open-questions), C-1), and a library adds content written by one reader for all |
| What happens to a library note when the corpus moves? | a reconciliation rule like the summaries' ([06 §7.3](../ssd/services/06-description-reconciliation-ssd.md#73-passports-and-summaries-of-communities-descriptionrefresh_communities)): a note whose chunk is retired or whose community is closed is marked, by a job that reads lineage. The format's `stale_after` gives a date, not this |

The session workspace is built so that the library is an addition: the same note, with a `corpus_id` and no session.

---

## 10. Non-functional requirements

| Area | Requirement |
|---|---|
| Security | A note holds what the corpus says and has the corpus's access level. Only the session's owner reads, exports or deletes it. A note read back by the model is material, as corpus text is: instructions in it are not addressed to the model ([Runtime §4](04-agent-runtime-ssd.md#4-non-functional-requirements)). |
| Privacy | Notes are sent to the chat provider as part of the context, as the texts they summarise were. A corpus whose text may not leave binds no `agent` profile. |
| Reliability | A note's write and its step are one transaction: the ledger and the workspace cannot disagree. |
| Size | The bounds of section 6. The index of a full workspace is about 200 lines of up to some 270 characters, about 54,000 in all; an opening carries it within the profile's `context.index_chars`. To measure: the index's tokens per turn. |
| Observability | Notes written per turn by type; refused writes by their code: `unread` (a reference that fails the citation rule), `unsourced` (a finding without a source or a scope), `too_long`, `conflict`, `not_found`, and `invalid_arguments` for the rest; the share of an answer's citations that come through notes. No note text in a log. |

---

## 11. Testing and acceptance

| Level | Expectation |
|---|---|
| Unit | each command on a hand-built workspace, `insert` at the start, at a line and at the end; the validation table, one case per rule; a chain of three notes after a rename and after a deletion in its middle; a note rendered as a file and parsed back gives the same fields |
| Integration | a write and its step commit together; two replicas see one workspace; a deleted session leaves no note |
| Contract | the tool's schema; the export's JSON and archive |

Acceptance criteria:

1. No stored note has a source or a `resource` that fails the citation rule in its session's ledger, and no stored
   finding lacks both a source and a `scope`.
2. The index lists exactly the session's notes, and in a part of their own its earlier answers, after any sequence of
   commands.
3. An exported archive holds a file per note, `index.md` and `log.md`; every file's front matter parses as YAML and
   holds `type`; every footnote in a body has a definition.
4. A user other than the session's owner gets `not_found` for the session and its workspace.

---

## 12. Open questions

| # | Topic | Status |
|---|---|---|
| WQ-1 | Conformance with the format's current version. | The design follows version 0.2 as read on 2026-12-22 from a frozen copy; the specification's canonical home was not read, and no validator is published. Needed before the export claims conformance: a reading of the current specification for the reserved names, the `type` values it allows and the root index's keys. |
| WQ-2 | The bounds: notes per workspace, a body's size. | Starting values; set on the reference flows. A body's bound also sizes the opening and the context of a budget's end ([Runtime §3.2](04-agent-runtime-ssd.md#32-a-profile-fits-its-window)): a profile for a small window may need it lower, and it would then move into the agent profile. |
| WQ-3 | A library of the corpus. | AG-10; section 9. |
| WQ-4 | Editing by a person. | The page shows the workspace read-only in the first version. Marking a note verified comes with the library (AG-10), which is the first thing to read the mark; editing a note by hand when analysts ask for it. |
| WQ-5 | A key that links a note to other notes (`related`). | Not added. The version of the format read here (WQ-1) was not checked for such a key, and inside one session notes are already tied by `resource`, `tags`, the `scope` and the plan; a body may name another note by its path. Decided with the library (AG-10), where notes outlive a session and links between them begin to matter. |
