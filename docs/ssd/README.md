# InsightGraph: Target Architecture and System Specification Documents

This folder is the architecture documentation for turning the InsightGraph v4 prototype (a dual graph of latent
concepts and entity bridges over a corpus of text) into a system of services that can build, update, analyse and
explore that graph at production scale.

**Everything here is a specification: the contract the code in this repository is built against.** Milestones M1,
M2, M-demo and M-run (roadmap Stages 0 to 4, then 6, 7, 9 and 8; M-run adds none) are implemented: the ingestion
boundary, the dual graph grown batch by batch in PostgreSQL equal to the prototype, three in-place campaigns, the
prototype's bridge query as a service behind the edge proxy, communities in two levels, a passport for every node and
its summary when a chat model is bound, and the map in the browser, which a fresh clone reaches with the models inside
the Compose project. Stage 5 (scale) and Stage 10 (hardening) are specified and not yet built;
[12](12-implementation-roadmap.md) says what comes next.

---

## What this documentation is for

1. To record what the existing prototype does, with references to its code, and where it stops scaling.
2. To define the target architecture: which services exist, what each owns, how they communicate, and how data stays
   consistent.
3. To specify each service precisely enough to implement and test it.
4. To record each architectural decision with its alternatives, so that it can be approved, rejected or revisited.
5. To order the implementation into stages that can each be validated.

It was derived from three sources: the prototype's repository (`lac`, module `v4_entity_bridges` and the modules it
builds on), the scaling proposal in [`../raw/`](../raw/), and the LLM gateway of the ADS project as a reference.
[00 §2](00-system-architecture-overview.md#2-source-material) lists them with the revisions examined.

---

## How to read a statement in these documents

Claims carry one of four tags, defined in [00 §1](00-system-architecture-overview.md#1-purpose-and-scope). A
document whose header says **Status: Proposed** tags only what differs from that default: an untagged statement in
it is [Proposed], and facts about the prototype or the proposal are always tagged.

| Tag | Meaning |
|---|---|
| **[Existing]** | true of the prototype today; a source file or document is cited |
| **[Intended]** | stated by the scaling proposal; not implemented, and not validated unless said otherwise |
| **[Proposed]** | a design choice of this specification set, awaiting approval |
| **[Open]** | undecided; the text says what is needed to decide |

Numbers follow the same rule. Measured values come from the prototype and describe a 40-document corpus. Targets come
only from the proposal's acceptance gates and are quoted as such. This set adds no performance target of its own.

---

## Documents

```text
docs/ssd/
├── README.md                                  this file
├── 00-system-architecture-overview.md         existing system, limitations, target in one page, constraints
├── 01-target-architecture.md                  services, dependencies, data ownership, workflow, alternatives
├── services/
│   ├── 02-ingestion-ssd.md                    documents, chunks, vectors, batches
│   ├── 03-entity-ssd.md                       mentions, entity registry, name projection, link-change feed
│   ├── 04-graph-ssd.md                        latent layer, structural and name layers, epochs
│   ├── 05-analytics-ssd.md                    supergraph, communities, lineage
│   ├── 06-description-reconciliation-ssd.md   passports, summaries, reconciliation ("model relationship")
│   ├── 07-navigation-ssd.md                   read API, search, layouts, the map
│   └── 08-llm-gateway-ssd.md                  chat and embeddings behind routes
├── infrastructure/
│   ├── 09-orchestration-messaging-ssd.md      jobs, events, scheduling, recovery, campaigns
│   ├── 10-contracts-and-data-models.md        identifiers, states, job and event catalogues, errors, read contracts
│   └── 11-deployment-operations-ssd.md        topology, configuration, security, observability, benchmarks
├── 12-implementation-roadmap.md               stages, gates, prerequisites, first milestone
├── traceability-matrix.md                     existing code / proposal / brief → component → section → stage; gaps
├── adr/                                       eleven decision records and their index
├── contracts/                                 machine-readable contracts
│   ├── common.schema.json
│   ├── jobs.schema.json
│   ├── events.schema.json
│   ├── llm-gateway.openapi.yaml
│   ├── coordinator.openapi.yaml
│   ├── ingestion.openapi.yaml
│   ├── navigation.openapi.yaml
│   └── description.openapi.yaml
└── tools/
    └── check-contract-names.mjs               consistency check for this folder
```

### How the documents relate

- **[00](00-system-architecture-overview.md)** is the ground: what exists and what constrains the design.
- **[01](01-target-architecture.md)** is the design as a whole. Every other document elaborates one part of it and
  must not contradict it.
- **[10](infrastructure/10-contracts-and-data-models.md)** is the vocabulary. Service names, identifiers, states,
  job types, event types, error codes and read contracts are defined there once; the service specifications use
  those names and do not redefine them. The files in `contracts/` are the same definitions in machine-readable form.
- **[02](services/02-ingestion-ssd.md)–[08](services/08-llm-gateway-ssd.md)** each specify one service in the same
  twelve sections: purpose and scope; context; functional requirements; non-functional requirements; data model;
  interfaces; processing logic and states; integration; deployment and configuration; testing and acceptance;
  implementation considerations; open questions.
- **[09](infrastructure/09-orchestration-messaging-ssd.md)** specifies the coordinator and the rules every worker
  follows; **[11](infrastructure/11-deployment-operations-ssd.md)** the rules every deployable follows.
- **[`adr/`](adr/README.md)** holds the reasons. A specification says what; the record it cites says why, and what
  else was considered.
- **[12](12-implementation-roadmap.md)** orders the work; the **[traceability matrix](traceability-matrix.md)** shows
  that nothing was dropped on the way, and lists what is knowingly left out.

---

## Recommended reading order

| If you want to… | Read |
|---|---|
| decide whether to approve the direction | this page → [00](00-system-architecture-overview.md) §4–§5 → [01](01-target-architecture.md) §2–§5 → [`adr/README.md`](adr/README.md) → [12](12-implementation-roadmap.md) §2 and §6 |
| understand the whole design | [00](00-system-architecture-overview.md) → [01](01-target-architecture.md) → [10](infrastructure/10-contracts-and-data-models.md) → [09](infrastructure/09-orchestration-messaging-ssd.md) → the service specifications in pipeline order (02, 03, 04, 05, 06, 07), then 08 and 11 |
| implement one service | [01](01-target-architecture.md) §3 and §7 → [10](infrastructure/10-contracts-and-data-models.md) → [09](infrastructure/09-orchestration-messaging-ssd.md) §3–§7 → that service's specification → its stage in [12](12-implementation-roadmap.md) |
| operate the system | [11](infrastructure/11-deployment-operations-ssd.md) → [09](infrastructure/09-orchestration-messaging-ssd.md) §7–§8 |
| check a requirement was covered | [traceability matrix](traceability-matrix.md) |

---

## Status of the architectural decisions

**All eleven decision records are accepted**: ten by the owner on 2026-12-04, ADR 0009 on 2026-12-07 (below). The
first milestone is implemented to the plan in [`docs/plans/m1-latent-parity.md`](../plans/m1-latent-parity.md), the
second to [`docs/plans/m2-prototype-parity.md`](../plans/m2-prototype-parity.md), the third, M-demo, to
[`docs/plans/mdemo-upload-to-map.md`](../plans/mdemo-upload-to-map.md), and the fourth, M-run, to
[`docs/plans/mrun-clone-to-map.md`](../plans/mrun-clone-to-map.md). The demonstration's kick-off, L0 and L1, is
implemented to [`docs/plans/demo-kickoff.md`](../plans/demo-kickoff.md), and Demo L3, multilingual entities, to
[`docs/plans/demo-l3.md`](../plans/demo-l3.md).

One decision rested on an interpretation that the sources could not settle: what the brief's "Model Relationship and
Reconciliation" component is. The specifications assign every plausible reading an owner and take the node
description service as the dedicated component; the owner confirmed that reading on 2026-12-07
([ADR 0009](adr/0009-model-relationship-and-reconciliation-scope.md), reading C).

Other open questions that need the owner or the operator are collected in
[01 §16](01-target-architecture.md#16-open-questions) and
[11 §11](infrastructure/11-deployment-operations-ssd.md#11-open-questions-and-prerequisites); each service
specification ends with its own.

Decisions inherited from the prototype (the dual-graph composition, span extraction instead of LLM extraction, the
bridge query) are listed in [`adr/README.md`](adr/README.md#decisions-inherited-from-the-prototype) and are not
reopened.

---

## Specifications and the roadmap

The specifications describe the complete target. The roadmap delivers it in eleven stages grouped into six
milestones, and two intermediate milestones the owner added (M-demo and M-run;
[12 §2](12-implementation-roadmap.md#2-stages-at-a-glance)); each stage names the sections it implements and the
acceptance criteria it must pass.

- Stages 0 to 4 rebuild the prototype's behaviour on the production core and are validated against the prototype's
  own numbers. Sections tagged for the parity profiles (`exact`, `absolute`, the parity chunker) are what these stages
  implement.
- Stages 5 to 9 add what the prototype does not have: scale mechanisms, communities, descriptions, the map. Sections
  tagged [Intended] with open parameters are implemented there, after calibration.
- Stage 10 applies [11](infrastructure/11-deployment-operations-ssd.md) in full.

Six milestones are done: **latent parity** (Stages 0 to 2), **prototype parity** (Stages 3 and 4), **M-demo,
upload to map** (Stages 6, 7, 9 and 8, before Stage 5's scale mechanics), the owner's choice of 2026-12-07, whose
gate passed on 2026-12-10 ([report](../reports/mdemo-upload-to-map.md)), **M-run, clone to map**, which adds no
stage and makes the system one another person can clone and run with real models (owner, 2026-12-10; PL-95), whose
gate passed on 2026-12-11 ([report](../reports/mrun-clone-to-map.md)), the **demo kick-off**, which adds no stage
either and gives a load its map after the first epoch, growing as its batches are sealed (owner, 2026-12-15; PL-105 to
PL-108), whose gate passed on 2026-12-15 ([report](../reports/demo-kickoff.md)), and **Demo L3, multilingual
entities**, which adds no stage and reads Ukrainian, Russian and English with a name's case forms as one entity
(owner, 2026-12-15; PL-111 to PL-118), whose gate the owner accepted on 2026-12-16 with topic purity below its margin
([report](../reports/demo-l3.md)):
[12 §2](12-implementation-roadmap.md#2-stages-at-a-glance) and
[12 §6](12-implementation-roadmap.md#6-recommended-first-milestone).

A specification section is not obsolete because its stage is late; it is the contract the earlier stages must not
make impossible.

---

## Diagram index

All diagrams are Mermaid blocks inside the documents they explain.

| Diagram | Where |
|---|---|
| Current implementation (prototype) | [00 §3](00-system-architecture-overview.md#3-current-implementation) |
| **System context** | [00 §5](00-system-architecture-overview.md#5-target-architecture-in-one-page) |
| **Target service architecture** | [01 §4](01-target-architecture.md#4-target-service-architecture) |
| **Service dependencies** | [01 §5](01-target-architecture.md#5-service-dependency-map) |
| **Data ownership** | [01 §7](01-target-architecture.md#7-data-ownership) |
| Stage graph of the pipeline | [01 §8](01-target-architecture.md#8-orchestration-strategy) |
| **End-to-end processing sequence** | [01 §9.1](01-target-architecture.md#91-normal-flow-one-document-to-an-explorable-graph) |
| **Deployment** | [11 §2](infrastructure/11-deployment-operations-ssd.md#2-deployment-topology) |
| **Processing states**: job | [09 §4](infrastructure/09-orchestration-messaging-ssd.md#4-job-lifecycle) |
| Processing states: document version | [02 §7.1](services/02-ingestion-ssd.md#71-document-version-states) |
| Processing states: batch in `entity`, batch in `graph` | [03 §7.1](services/03-entity-ssd.md#71-stages-of-a-batch), [04 §7.1](services/04-graph-ssd.md#71-state-of-a-batch-inside-the-service) |
| Processing states: analytics run, summary, served map, gateway request | [05 §7.1](services/05-analytics-ssd.md#71-run-states), [06 §7.1](services/06-description-reconciliation-ssd.md#71-summary-states), [07 §7.1](services/07-navigation-ssd.md#71-which-run-is-on-the-map), [08 §7](services/08-llm-gateway-ssd.md#7-processing-logic-and-state-transitions) |
| Context of each service | section 2 of each service specification |
| Coordinator context | [09 §2](infrastructure/09-orchestration-messaging-ssd.md#2-context-and-architectural-position) |
| Roadmap stage dependencies | [12 §2](12-implementation-roadmap.md#2-stages-at-a-glance) |

The seven diagrams the brief requires are in bold.

---

## Keeping the set consistent

```text
node docs/ssd/tools/check-contract-names.mjs
```

The script needs only Node.js. It checks that relative links and heading anchors resolve, that every job type, event
type and read contract named in any document exists in the catalogues of document 10, that those catalogues agree
with the JSON Schema files, and that the machine-readable files parse. Run it after any edit to this folder. The
result of the review made when the set was written is in
[traceability-matrix.md §5](traceability-matrix.md#5-consistency-review).

Conventions for changes:

- A name is defined in document 10 and nowhere else.
- An Accepted decision is changed by a new decision record that supersedes it, not by editing it. A Proposed record
  is corrected in place until the owner accepts it.
- A statement about the prototype keeps its source reference; a statement without one is a proposal.
- Documents in this folder are in English and name other projects by their name, never by a location on a machine.
