# Node descriptions: the gates of increments A1 and A2 (issues #342, #348)

The plan is [`docs/plans/node-descriptions.md`](../plans/node-descriptions.md). Each gate's rules are written here with
their date before its first run. The report gives counts and codes only: no name, title or text of the corpus.

## Gate A1: entity profiles under a `repassport`

### Rules (2026-12-23, before the first run)

**Corpus.** A copy of the lifelong demonstration's database ([report](lifelong-demo.md)), taken by a dump, restored in
a Compose project of its own that is built from this milestone's branch. The copy is migrated from 0038 to 0039. Its
gateway is the stub stack's, without a provider's key, so nothing in the project can reach a paid model. The original
stack is read once and not otherwise touched.

**Run.** The state is saved: every passport, every summary, the newest job, epoch and run. One `repassport` to the
shipped passport profile is then started through the coordinator's API. When it has closed, the rules are read.

| # | Rule | Passes when |
|---|---|---|
| 1 | The campaign closes | its status is `completed` |
| 2 | Every node is brought over | the passport of every active concept and of every active community of the served run is of the new profile |
| 3 | Nothing else is left | no passport of another node exists |
| 4 | The binding moves | the corpus binds the new profile |
| 5 | No other work starts | the jobs created since the saved state are the two refreshes, both succeeded |
| 6 | The graph stands still | the newest epoch and the served run are the saved ones |
| 7 | Summaries stand still | every summary row equals its saved one, its time stamp aside |
| 8 | Membership stands still | `member_count` and `members_sketch` of every node equal the saved ones |
| 9 | Criterion 1 | every active concept has a profile that equals, in every field, a count made from the contract views alone: zero differences |
| 10 | Criterion 2 | for every community without a capped member, each type's `entities` equals the distinct entities of its members' chunks, counted from the views: zero differences |
| 11 | The contracts | the map of each level and a sample of 45 nodes' details validate against the navigation contract, their passports against the description contract |

The gate passes when all eleven hold.

**Reported, deciding nothing:** each refresh's time beside the corpus's journal; the share of nodes whose top terms or
representative chunks changed (a recount reads today's totals and means, which have moved since a node was last
refreshed, so equality is not a rule); concepts at the cap and the rows stored; a community's leading names as built
against those by distinct chunks, with hubs and own names among them (a name is a node's own when at least half of the
chunks that mention it lie in the node); each type's density over the domains; forms that carry more than one type; the
map's response time and size by level.

The owner then reads the cards on the page: do they tell the domains apart.

### Result (2026-12-23)

**The gate holds: all eleven rules.** The rules were committed before the run, as `7d6a442`; the branch was rebased
later, with their text unchanged. The stack was built from that commit, whose services were those of #353. The copy was
equal to its source on six row counts and on a checksum of its passports before it was migrated. Its ingestion process
reported itself not ready, since the stub gateway has no route of the corpus's embedding profile; the gate loads no
document.

| # | Rule | Read |
|---|---|---|
| 1 | The campaign closes | `completed`, 237 s after its start |
| 2 | Every node is brought over | 1,276 of 1,276: 1,193 concepts, 63 communities, 20 domains |
| 3 | Nothing else is left | 1,276 passports, none of another node |
| 4 | The binding moves | the corpus binds the shipped profile |
| 5 | No other work starts | two jobs, both succeeded at the first attempt |
| 6 | The graph stands still | epoch 63 and the served run are the saved ones |
| 7 | Summaries stand still | 50 rows equal: 48 `fresh`, 2 `failed` |
| 8 | Membership stands still | no node moved |
| 9 | Criterion 1 | 1,193 concepts, 0 differences |
| 10 | Criterion 2 | 83 communities and domains, none with a capped member, 0 differences |
| 11 | The contracts | the maps' 283 nodes and 52 nodes' details (the rule asked for 45), no violation |

**Two corrections of the reading, none of a rule.** The first reading of rule 10 failed for the 20 domains and for no
community. The script had taken a domain's members from `community_members_v1`, which lists a concept under its level-1
community alone (document 10 §8). With the members taken through `parent_id` it holds. Later the page was opened on the
copy to look at the panel, and opening a node asks for its summary: the stub model wrote two texts, after rule 7 had
been read. The two rows were removed, the description process was stopped so that reading the page writes nothing, and
the rules were read again: eleven of eleven. A last reading made rules 9 and 11 stricter, with `capped`, each answer's
status and a missing profile among what they compare: eleven of eleven. The campaign itself ran once.

**A criterion the rules left out.** The plan also asks that no call of a model is recorded. The rules above say only
that no paid model can be reached. Read afterwards, the gateway's log holds two chat requests, both of the visit just
named, more than a minute after the campaign had closed, and both answered by the stub. The campaign made none.

**Reading it again.** [`tools/compose/passports.py`](../../tools/compose/passports.py) reads rules 2, 3, 9 and 10 on
any quiet corpus, and on the copy it gives the figures above. The other rules compare with a state saved before the
campaign, texts of summaries among it, so their script stays outside the repository. After the run the reviews of #350
to #353 changed code: a map node says whether its counts are lower bounds (`entity_counts_partial`), and an incomplete
passport profile fails at once. Neither changes what a passport holds, and the campaign was not run again.

**A second count.** A reviewer recounted rules 2 to 5, 9 and 10 with queries of their own, written before reading the
script: no difference, in the 336,204 stored rows either.

**Reported.**

- *Time.* The concepts took 222.6 s for 1,193 nodes, 0.19 s each; in the corpus's own journal this job takes 40.8 s at
  the median and 208.2 s at the most, over 63 epochs that each refresh a part of the concepts. The communities took
  11.4 s, against 7.5 s and 10.2 s. A `repassport` therefore holds this corpus for about four minutes.
- *What a full refresh moved.* 818 of the 1,193 concepts had been refreshed by the newest epoch, 375 earlier.

  | Concepts with | Refreshed by the newest epoch | Refreshed earlier | All |
  |---|---:|---:|---:|
  | another order of top terms | 475 | 313 | 788 (66 %) |
  | another set of top terms | 245 | 213 | 458 (38 %) |
  | other representative chunks, or another order | 0 | 17 | 17 (1.4 %) |
  | other leading entities, or another order | 0 | 100 | 100 (8.4 %) |

  The chunks and the entities moved only where a concept had waited for a refresh. The order of terms moved in both
  groups, in 83 % of those that had waited and in 58 % of the others. The likely reason in the others is the approximation
  [06 §7.2](../ssd/services/06-description-reconciliation-ssd.md#72-passports-of-concepts-descriptionrefresh_concepts)
  describes: a job ranks a concept's terms before the later concepts' counts have moved the totals. That was inferred
  from the text, not tested. No community's or domain's terms or chunks changed; 6 of the 83 have other leading entities
  or another order of them.
- *The cap.* No concept reaches 5,000 entities, so no profile is `capped` and the cut was not exercised here. The margin
  is thin: the largest concept holds 4,993, the next 4,852. One more batch may cap the largest, and the figures of its
  community and domain are lower bounds from then on, marked as such. `node_entities` holds 336,204 rows in 48 MB.
- *Leading names as built against those by distinct chunks*, medians, of a node's eight. The eight are ranked over all
  types from the summed counts, by the profile's rule; a profile itself stores five a type:

  | Level | Shared | Least shared | Own names, built and exact | Hubs, built and exact |
  |---|---:|---:|---|---|
  | domains | 7 | 4 | 7 and 7 | 4 and 3 |
  | communities | 6 | 0 | 7 and 7 | 0 and 1 |

  Of the five a profile stores for a type, 4 are shared at domains and 3 at communities (types with five or more). The
  figures of domains are those measured before the build. The medians hide a tail: 19 of the 63 communities and 2 of
  the 20 domains share four names of eight or fewer with the exact list. A chunk that several member concepts hold
  counts once for each, and that moves the order.
- *Density over the domains.* Every type varies widely between domains:

  | Type | Least | Median | Most |
  |---|---:|---:|---:|
  | T1 | 0.102 | 1.063 | 3.200 |
  | T2 | 0 | 0.874 | 1.817 |
  | T3 | 0 | 0.666 | 1.868 |
  | T4 | 0 | 0.225 | 0.664 |
  | T5 | 0 | 0.103 | 1.289 |
  | T6 | 0 | 0.032 | 0.368 |
- *More than one type.* 1,798 of the 89,963 entities with a mention (2.0 %) are mentioned under more than one, by the
  labels of their mentions.
- *The map's response*, over the readings, one request each. 33 to 80 ms and 30 KB for the 20 domains, 26 to 45 ms and
  131 KB for the 63 communities, 94 to 126 ms and 306 KB for the 200 largest concepts, which is the answer's
  limit. The lookup of 300 nodes' documents on this copy, without the planner's statistics, took 8.3 s before it was
  fenced in #353 and 34 ms after.
- *The page.* The panels of a community and two topics were opened in a headless browser: the table is laid out as a
  table, and no figure is marked as a lower bound.

**Seen while reading the page.** One thing named in two languages is two entities, since the corpus resolves names by
exact form. Its two names then stand side by side in a table and count apart. This is how the resolution profile works,
and nothing in this milestone changes it.

**Open for the owner:** do the cards tell the domains apart? A2 starts on that answer.

## Gate A2: descriptions of version 3

### Rules (2026-12-24, before the first call of a model)

**Corpus.** The same copy, with the passports the A1 gate left on it, migrated from 0039 to 0040; its stack is built
from this milestone's branch. The gateway serves the shipped `summary` route with the deployment's key; every other
route stays the stub's. The original stack is not touched.

**Language.** The profiles of version 3 are Ukrainian copies of the shipped `summary:v3`: `language` is `tag` `uk`,
`name` `Ukrainian`, `script` `CYRILLIC`, `own` `іїєґ`, `foreign` `ыэъё`. Everything else is the shipped profile's,
except what an arm changes. They are registered through the coordinator.

**Budget.** 1,500 requests of the provider, about 3 USD, counted from the gateway's own metrics into a ledger outside
the repository; the script stops before a request that would pass it. The estimate is 320 requests.

**Order.** A profile's id holds its name, so under a new name every earlier text reads `stale` and every node is cold.

| Step | Bound `summary` profile | What is done |
|---|---|---|
| 1 | none: the binding is removed on the copy | a run on the unchanged graph, and a request for a summary |
| 2 | `a2-count` | calls of a cold node of each level, of its repeat, and of two requests at once |
| 3 | `a2-count-generate` | the same for a cold domain whose parts are written first |
| 4 | the five arms below, in their order | every node of the arm, one after another, each text saved before the next arm |
| 5 | `v3-uk`: the shipped values, with their pre-warm | a run, whose passports derive the pre-warm |
| 6 | the same | a second run on the unchanged graph |

The plan would enqueue the pre-warm by hand, since a rebind publishes no event. A run publishes one, so the pre-warm of
step 5 is derived by the product's own rule, which is the stronger test. The run itself has to be made by hand: an
epoch has one run, and an operator's request for another answers with that one. Its job is enqueued as the rule
derives it, under the same analytics configuration by a new name, and every job after it comes from the events.
(Corrected on 2026-12-24, before the first call to the model and after step 1, which makes none: these rules first had
an operator's request make the run. Rule 3 was narrowed at the same time. It first asked `conflict` of any request; step
1 had by then answered `conflict` for a node without a text and served one that has a text, as
[06 §6.1](../ssd/services/06-description-reconciliation-ssd.md#61-http-description-api-internal-called-by-navigation-only) says, so the rule was brought to
that wording with its answer known.)

| Arm | Profile | Nodes | What differs from the shipped version 3 |
|---|---|---|---|
| V2 | `a2-version-2` | 29 | the shipped version 2, without a pre-warm |
| P3 | `a2-passport` | 29 | nothing: three parts, `largest`, `passport` |
| P5 | `a2-five` | 17 | `context.parts` 5 |
| DV | `a2-diverse` | 17 | `context.part_selection` `diverse` |
| GN | `a2-generate` | 17 | `context.missing_parts` `generate` |

No arm pre-warms anything. The last three hold the communities and the domains alone, since a topic has no parts.
**Within an arm the nodes are asked for from the top down**, domains, then communities, then topics, so that every text
of every arm but GN is written from passports, and GN alone writes its parts first.

**Sample.** Chosen by rule from the graph alone, before any text was written.

- *Domains*: those with more than three communities, since three parts, five and `diverse` differ only there. There are
  eight, and all are taken.
- *Communities*: nine of those with more than three topics and at least ten memberships.
- *Topics*: twelve of the active ones with at least ten chunks.
- A node is *of two scripts* when its three sources differ in the script of most of their letters. A third of the
  communities and of the topics are of two scripts. Within each group the nodes are ranked by size, and the ones in
  the middle of as many equal ranges as are needed are taken.

| Level | Eligible | Of two scripts | Taken | Of two scripts among them | Nodes, largest first |
|---|---|---|---|---|---|
| Domains | 8 | 3 | 8 | 3 | 125, 65, 31, 159, 181, 13, 21, 37 |
| Communities | 59 | 31 | 9 | 3 | 133, 107, 205, 47, 11, 213, 35, 8, 216 |
| Topics | 925 | 593 | 12 | 4 | 4279, 195, 2984, 1693, 2587, 2406, 1720, 107, 5797, 7466, 49, 2410 |

The share of two scripts is the plan's. The corpus has more of them: over half of the eligible communities and nearly
two thirds of the topics. The sample therefore shows less of the mixed case than a reader of the map meets.

**The gate passes when all seven rules hold.**

| # | Rule | Passes when |
|---|---|---|
| 1 | Criterion 3 | after each arm and at the end, every stored version 3 text has a source; every mark names one; every source was a part of the node at the text's basis: a document with a current chunk in the topic, or a part of the community in the run |
| 2 | Criterion 4 | the second run turns no text stale, and its pre-warm makes no call |
| 3 | Criterion 5 | with no `summary` profile bound the run completes, a request for a node without a text answers `conflict`, and the ledger records no call |
| 4 | A cold node costs one call | one for a topic, a community and a domain; none for the repeat; one for two requests at once |
| 5 | The parts first | a cold domain under `generate` costs one call for each text it rests on and one of its own (13 with three communities of three or more topics), and two requests at once cost the same |
| 6 | The route's bound | the `summary` route's `max_tokens` is not below the profiles' `output.max_tokens` in any routes file |
| 7 | The budget | the ledger holds at most 1,500 requests |

A repair is a request of its own. Rules 4 and 5 count first requests; the repairs, which the rows' `usage` tells, are
given beside them.

**Read, and deciding nothing by itself.** The rules say whether version 3 works, not whether it reads better. Each text
is read for the five questions of the [design §10](../agent/02-node-descriptions-ssd.md#10-testing-and-acceptance),
answered yes, partly or no:

| Question | Read as |
|---|---|
| Q1 Does it say what the node is about? | the first paragraph, against the sources |
| Q2 Does it say what joins the parts, or that little does? | the second paragraph, against what the parts share and their ties |
| Q3 Does it say what the sources leave out? | the last paragraph, against the parts not described |
| Q4 Is every statement in a source? | each statement, against the source it marks, or for version 2 the request |
| Q5 Would a reader choose well where to look next? | the reader's judgement |

Two assistant readers read every text apart from each other, with the request it was written from, the arms' names
hidden and their order shuffled within a node. A text of version 2 shows itself by its shape, so the reading is not
blind to that. The report gives the counts of each answer, and for each pair of arms (P3 against V2; P5, DV and GN
against P3) the nodes where the second reads better, the same and worse by question. **The owner then reads the sample
and decides**: whether version 3 becomes the default, three or five parts, `largest` or `diverse`, `passport` or
`generate`. No threshold is set: on 17 nodes one node would decide it.

**Also reported:** tokens in and out and time per call, by level and arm; first answers that missed the language or a
mark, and numbers the request does not hold, by arm, and how many of 20 such numbers are real misses; texts rejected
after the repair; the pre-warm's time, and beside it version 2's, computed as its 37 nodes at the time per call of arm
V2 over the four slots; titles whose script is not the profile's.

### A change made before the arms (2026-12-24)

**Step 2 found a fault in version 3.** A cold topic and a cold community took one call each, but both cold domains were
refused twice and stayed without a text: a paragraph of theirs held no mark. No arm had run yet. The step's figures,
from before the change, are 8 requests: one for each topic and community, two for each domain, none for a repeat.

The fault was measured on 24 nodes that are not in the sample: the twelve domains it leaves out and the twelve largest
of the other communities. Each was asked for as the service asks, with one repair, and nothing was stored.

| The request | First answers accepted | Accepted after the repair | Refused first for no mark | Requests |
|---|---|---|---|---|
| as shipped | 5 of 24 | 13 of 24 | 17 | 43 |
| the rule said more plainly in the system text and in the repair | 4 | 12 | 13 | 44 |
| and marks in the request's ties and documents, the rule once more at its end | 16 | 23 | 3 | 32 |
| and a neighbouring subject told apart from a part, and the language named at the end | 20 | 24 | 2 | 28 |
| the same again | 18 | 22 | 2 | 30 |

The model wrote the paragraph on what the sources share from the ties and the shared terms, which named the sources by
plain numbers, and it wrote "the first source" in words. The rule of the marks stood thousands of tokens before its
answer. The last wording is now the shipped `summary:v3` (PL-143). Of its 10 refused first answers in the two runs five
had put other parts or neighbouring subjects in brackets, and the repair corrected four of the five.

"The first source" in words was not removed: 13 of the 24 first answers as shipped have it, and 10 of 24 in each run of
the last wording, beside the marks. The prompt asks for numbers only; no check enforces it.

**What this changes in the rules.** Nothing in the seven rules, the sample or the arms. The arms of version 3 run under
the corrected prompt, and steps 2 and 3 are counted under it. The probe's 177 requests are in the ledger.

### A second change, after the readers (2026-12-24)

Both readers found one fault in the arm GN and in no other: a domain's text took the sources of its first part's
description for its own. A description stood in its parent's request without its own marks, and the model often goes on
from a mark ("[1] describes …": a word follows in 444 of the 814 places with marks in the arm's 120 texts), so the
parent read sentences without a subject and "the first source" of another node. The same request is written under the
shipped values when a domain is rewritten from its parts' descriptions, so the fault is not the arm's alone. Now each
mark is replaced by the title of its source, which the row stores, and the source's heading says that a source named
there is the part's own (PL-143).

**The rule for reading it, set before the run.** One more arm, G2, `a2-generate-titled`: the profile of GN, on the same
17 nodes, from the top down. Two readers who have not read the others read G2 and P3 side by side under the same rules.
The change was found on these nodes, so the figures say whether the fault is gone, not how often it would come back
elsewhere. GN stays in the tables as it was.

### Result (2026-12-24)

**The gate holds: all seven rules**, under the prompt corrected after step 2. 629 of the 1,500 requests were made, with
3.1 million tokens in and out together.

| # | Rule | Read |
|---|---|---|
| 1 | Criterion 3 | no fault in any text: 29, 16, 16, 120 and 121 of the arms P3, P5, DV, GN and G2, 32 of the counts, 17 of the profile that stays bound: 16 domains, 15 by its pre-warm and one asked for on the page, and a topic asked for there |
| 2 | Criterion 4 | the same 83 communities, no text turned stale, 0 requests; the same when read again after the arm G2 and the pre-warm that followed it |
| 3 | Criterion 5 | the run completed without a pre-warm; `conflict` for a node without a text; 0 requests. A text stored before is still served |
| 4 | A cold node costs one call | 1 for a topic, a community and a domain; 0 for the repeat; 1 for two requests at once |
| 5 | The parts first | a domain resting on 12 texts: 13 calls and 1 repair; 0 for the repeat; for two requests at once 13 and 2 repairs |
| 6 | The route's bound | 4,096 in every routes file that has the route; the profiles ask for 600 and 2,000 |
| 7 | The budget | 629 of 1,500, equal to the gateway's own count |

**Cost and time, medians by level.** GN and G2 count the node's own call; their time is the reader's wait for the parts
as well, and for communities it is of the five that were cold: the other four had been written for a domain before.

| Arm | Written | Tokens in, out: domain | community | topic | Seconds: domain, community, topic | Coverage: domain, community, topic |
|---|---|---|---|---|---|---|
| V2 | 29 of 29 | 1,645, 235 | 1,655, 253 | 1,244, 225 | 1.8, 1.9, 1.6 | – |
| P3 | 29 of 29 | 4,676, 836 | 4,667, 821 | 4,230, 850 | 6.2, 6.3, 6.1 | 88 %, 55 %, 24 % |
| P5 | 16 of 17 | 4,836, 842 | 4,785, 875 | – | 6.3, 6.2 | 100 %, 71 % |
| DV | 16 of 17 | 4,720, 823 | 4,493, 876 | – | 5.8, 6.7 | 69 %, 40 % |
| GN | 15 of 17 | 4,519, 864 | 4,527, 922 | – | 29.1, 16.6 | 92 %, 55 % |
| G2 | 17 of 17 | 4,845, 790 | 4,948, 911 | – | 30.3, 12.3 | 88 %, 55 % |

GN and G2 made 136 and 132 requests for their 17 nodes, against 19 of P5 and of DV.

- *Language*: every title and every text of version 3 is in the profile's script. Under version 2, 21 of the 29 titles
  are in Latin script and 8 in Cyrillic, whatever the reader's language.
- *First answers that missed a check*, in the texts that were written:

  | | P3, 29 | P5, 16 | DV, 16 | GN, 15 | G2, 17 |
  |---|---:|---:|---:|---:|---:|
  | the language | 1 | 0 | 0 | 0 | 0 |
  | a mark | 3 | 1 | 1 | 0 | 1 |
  | numbers the request does not hold, as counted then | 14 | 13 | 11 | 4 | 0, counted as now |
- *Refused after the repair*: 4 texts of the 97 asked for in the five arms of version 3, and one domain of 17 under the
  profile that stays bound. In four of these five the repaired answer still put the numbers of other parts or of
  neighbouring subjects in brackets. Among the parts written for GN and for G2 one each was refused, and is read as its
  passport. A refused node stays without a text under the profile until its cool-down passes and a reader asks again,
  and neither the pre-warm nor a community asks for it, under a later profile either: one topic whose text of version 2
  was refused before this gate was passed over in both arms.
- *Numbers the request does not hold*: 42 in the texts of P3, P5, DV and GN. All 20 that were read are in the request,
  written there with a decimal point and in the text with a comma. The count now reads the two alike, and 2 of the 42
  remain: one the text worked out rightly from a figure, and one with nothing behind it.
- *The pre-warm* of the final profile took 23 s for 15 domains, with one repair. Two domains were not due: their
  texts had been refused minutes before. After the arm G2 it wrote seven of that arm's eight domains again in 20 s, and
  the eighth is the one refused above. They were due because a node has one stored text: G2's, of another profile, had
  taken the place of theirs. Each was written from three passports, since the parts' descriptions were G2's too, so
  under the bound profile the owner reads texts made as P3's are. Version 2's, computed as the rules say, is 16 s for its 37 nodes, and 19 s with
  the repairs that arm V2 needed.

**The readers.** Two readers answered five questions on 105 texts. They gave the same answer in 90 to 93 % of the cases
and never opposite ones; in the second reading, two others on 34 texts, in 85 to 97 %. All are one model, so their
agreement is not that of two people. **An answer compares only within its reading**: the 17 texts of P3 that both
readings hold got another answer in 120 of 340 comparisons, never an opposite one, and the second reading was the
stricter. The arms were not wholly hidden either: beside version 2, five sources show P5, and parts given as
descriptions show GN and G2. Yes, partly and no, of both readers together, the first reading:

| Communities and domains | Q1 about | Q2 what joins | Q3 what is left out | Q4 in a source | Q5 where next |
|---|---|---|---|---|---|
| V2, 17 nodes | 8, 16, 10 | 0, 14, 20 | 0, 2, 32 | 15, 15, 4 | 0, 15, 19 |
| P3, 17 | 21, 13, 0 | 22, 12, 0 | 22, 12, 0 | 5, 29, 0 | 23, 11, 0 |
| P5, 16 | 25, 7, 0 | 20, 12, 0 | 13, 13, 6 | 5, 25, 2 | 20, 12, 0 |
| DV, 16 | 23, 7, 2 | 20, 12, 0 | 29, 3, 0 | 7, 24, 1 | 20, 12, 0 |
| GN, 15 | 19, 9, 2 | 15, 13, 2 | 14, 12, 4 | 7, 12, 11 | 15, 8, 7 |
| **Topics** | | | | | |
| V2, 12 | 4, 15, 5 | 0, 9, 15 | 0, 5, 19 | 12, 2, 10 | 0, 15, 9 |
| P3, 12 | 19, 5, 0 | 22, 2, 0 | 10, 14, 0 | 3, 21, 0 | 15, 9, 0 |

The second reading:

| | Q1 about | Q2 what joins | Q3 what is left out | Q4 in a source | Q5 where next |
|---|---|---|---|---|---|
| P3, 8 domains | 5, 11, 0 | 11, 5, 0 | 8, 8, 0 | 0, 16, 0 | 4, 12, 0 |
| G2, 8 domains | 11, 5, 0 | 8, 8, 0 | 9, 4, 3 | 2, 8, 6 | 10, 0, 6 |
| P3, 9 communities | 8, 5, 5 | 7, 11, 0 | 12, 6, 0 | 2, 12, 4 | 6, 6, 6 |
| G2, 9 communities | 18, 0, 0 | 13, 5, 0 | 10, 8, 0 | 4, 13, 1 | 13, 5, 0 |

Nodes where the second arm reads better, the same and worse than the first, both readers' answers added with yes as 2,
partly as 1 and no as 0; the last column adds the five questions, which the rules did not name:

| Pair | Q1 | Q2 | Q3 | Q4 | Q5 | All five |
|---|---|---|---|---|---|---|
| P3 against V2, communities and domains | 12, 5, 0 | 17, 0, 0 | 17, 0, 0 | 2, 8, 7 | 17, 0, 0 | 17, 0, 0 |
| P3 against V2, topics | 10, 1, 1 | 12, 0, 0 | 11, 1, 0 | 5, 1, 6 | 10, 2, 0 | 12, 0, 0 |
| P5 against P3 | 4, 11, 1 | 5, 7, 4 | 1, 8, 7 | 2, 11, 3 | 2, 11, 3 | 7, 3, 6 |
| DV against P3 | 3, 11, 2 | 5, 7, 4 | 5, 10, 1 | 4, 9, 3 | 3, 10, 3 | 9, 2, 5 |
| GN against P3 | 4, 7, 4 | 5, 3, 7 | 2, 7, 6 | 3, 5, 7 | 4, 3, 8 | 6, 1, 8 |
| G2 against P3, the second reading | 9, 7, 1 | 7, 5, 5 | 3, 10, 4 | 5, 8, 4 | 10, 3, 4 | 11, 0, 6 |

- **Version 3 answers a reader's questions better than version 2, and is less strictly borne out by its sources.** Of
  the 29 nodes it is better on 29 for what joins the parts (Q2), on 28 for what is left out (Q3), on 27 for where to look
  next (Q5) and on 22 for what the node is about (Q1, worse on one topic). On whether every statement is in a source (Q4)
  it is better on 7 and worse on 13. The five questions added together, a sum the rules did not name, are better on all
  29. Version 2 does not say what the sources leave out, and seldom what joins the parts.
- **It is not free of errors.** Most texts of version 3 hold a small statement that their source does not bear out
  (Q4 *partly*: 50 of P3's 58 answers in the first reading, 28 of 34 in the second). A main statement was found wrong
  in none of P3's texts by the first readers and in two of its nine communities by both of the second: a side subject
  of a few passages taken for the whole. In P5 and DV it was found in one domain each. Version 2 says less and errs
  less often on communities and domains, but on topics 10 of its 24 answers are *no*. The faults named most: a tie
  between two sources misread, a theme claimed for all the sources, and names listed as left out that a source holds.
- **Five parts and `diverse` change little.** Five sources read no better than three. `diverse` is ahead on nine nodes
  and behind on five, and covers less of the node.
- **Descriptions as sources help communities and not yet domains.** With the titles in the place of the marks G2 is
  better than P3 on 7 communities and worse on 2, and on domains better on 4 and worse on 4. Where it is worse it is
  wrong: both readers found a main statement wrong in three of the eight domains, and in none of P3's. Two of the three
  still take the first part's own sources for theirs, the third gives one part the content of another, and one reader
  saw such a mix in a community. What causes the rest of this fault is not established. So `generate` costs seven times
  the calls of `passport` and is not better for the texts a map shows first.
- **This concerns the shipped values too.** A domain is written from passports only while its parts have no
  descriptions. Once readers have opened them, a new text of the domain, the pre-warm's rewrite included, is written
  from their descriptions, as in G2.
- **The titles take room.** In 7 of G2's 17 requests, 12 of the 49 described parts lost their last paragraph, on what
  that part leaves out, to the bound of 6,000 tokens; in GN, without titles, none of 44 did.

**The page**, opened on the copy in a browser without a window: a domain's mark opened its community, the community's
mark its topic, and the topic's mark the document at the marked passage; "Back" returned. Under `generate` the panel
said how many texts were done. No error in the browser's console.

**After the measurements** three small things were changed, and no arm was run again: a title in the place of a mark is
cut at 100 characters, as the other labels of a request are, which touches 1 of the 363 titles stored in G2; square
brackets in the title of a source or of a document and in a name become round ones, since a number in them would read as
a mark, and no title in G2 had any; and the repair names wrong link numbers without brackets.

**What the reading suggests, for the owner to decide.** Version 3 as the default, with three parts, `largest` and
`passport`, which are the shipped values. Two things are left for a further package: a domain could read less of its
parts' descriptions than the whole, which is the fault above and comes first, and a bracketed number of a listed node
could give way to its title in place of a refusal. Neither is built here.

## After the gate: a domain reads its parts' first paragraphs (issue #362)

The owner accepted the gate's result on 2026-12-24: version 3 becomes the default of new corpora with the shipped
values, after a further package for the two faults named last. The package changes two things.

- A domain's part that has a description gives its first paragraph, which says what the part is about, and then its
  passport. The rest of the text, on what the part's own sources share and leave out, is no longer in the domain's
  request. A community still reads its topics' descriptions whole.
- A bracketed number of a node listed after the sources gives way to that node's title, and the answer is kept.

### Rules (2026-12-24, before the first call of a model)

**Corpus.** A second copy of the gate's database, so that the first keeps the texts the owner reads. The arm G2's
descriptions of the parts are in it.

**Nodes.** All domains with at least two communities: the eight of the sample, on which the fault was found, and the
seven others, which no arm has read. The five domains of a single community are left out.

**Arms.** Each domain is asked for as the service asks, with one repair.

| Arm | What a domain's request holds of a part | Texts |
|---|---|---|
| P3 | its passport | the gate's for the sample; new ones for the seven |
| W | its whole description, as until now | the gate's arm G2 for the sample; new ones for the seven |
| L | its description's first paragraph, then its passport | new ones for all fifteen |

W and L read the same descriptions of the parts, which are written first where a domain of the seven lacks them.

**Reading.** Two assistant readers who have read none of the texts, by the gate's five questions and its instructions,
with the arms' names hidden and their order shuffled within a node. A domain's main statement is *wrong* when both
readers answer Q4 with *no*. (Added on 2026-12-24, when the texts were written and before any was read: the three texts
of a domain are read against one body of evidence, P3's request and the parts' whole descriptions, so that the evidence
does not tell the arms apart.)

**The change is kept when** L is wrong in no more of the fifteen domains than P3, and in fewer than W. Otherwise a
domain reads its parts' passports alone.

**Budget.** What is left of the gate's 1,500 requests; the estimate is 110. Reported beside: every question's counts,
first answers refused, and how many answers of the gate's probe the second change would have kept.

### Result (2026-12-24)

**The change is kept.** The main statement of a domain is wrong for both readers in 2 of the 15 domains under L, in 5
under P3 and in 8 under W.

| Arm | Main statement wrong | Q1 about | Q2 what joins | Q3 what is left out | Q4 in a source | Q5 where next |
|---|---|---|---|---|---|---|
| P3 | 5 of 15 | 16, 12, 2 | 19, 11, 0 | 10, 8, 12 | 1, 18, 11 | 10, 18, 2 |
| W | 8 | 17, 12, 1 | 13, 17, 0 | 5, 9, 16 | 0, 13, 17 | 12, 8, 10 |
| L | 2 | 26, 4, 0 | 25, 5, 0 | 16, 10, 4 | 4, 22, 4 | 26, 4, 0 |

The counts are yes, partly and no, of both readers together. They gave the same answer in 87 to 96 % of the cases by
question and never opposite ones. The total adds two unlike halves:

| Domains | P3 | W | L |
|---|---|---|---|
| the 8 of the sample, on which the fault was found | 0 | 3 | 0 |
| the 7 others, all of them covered whole by their sources | 5 | 5 | 2 |

The rule holds on each. On the sample L repairs the fault of W. On the others the passports alone do badly too, and L is
wrong least often. Domains where the second arm reads better, the same and worse, the answers added as at the gate:

| Pair | Q1 | Q2 | Q3 | Q4 | Q5 | All five |
|---|---|---|---|---|---|---|
| L against P3 | 7, 6, 2 | 5, 8, 2 | 7, 7, 1 | 6, 9, 0 | 9, 6, 0 | 12, 3, 0 |
| L against W | 6, 9, 0 | 8, 6, 1 | 10, 5, 0 | 8, 7, 0 | 7, 8, 0 | 13, 1, 1 |
| W against P3 | 5, 4, 6 | 4, 3, 8 | 1, 10, 4 | 3, 6, 6 | 5, 4, 6 | 7, 0, 8 |

- **What is left** is on the seven. Both of L's wrong domains, and four of P3's five, speak of a part the sources do not
  cover although the sources are the whole domain: the prompt asks for that paragraph whatever the figures say. It is
  not changed here.
- **Cost.** 100 requests, 729 of the 1,500 with the gate's: 69 for the 66 descriptions of parts that seven of the
  domains lacked, of which one was refused twice, and 31 for the texts. Over the seven domains a text took a median of
  4,837 tokens in and 796 out under L, its repair counted, against 4,608 and 729 under W and 4,623 and 841 under P3. Two
  first answers of L were refused there, for a paragraph without a mark, and none of W or P3; the other eight of L had
  none.
- **The bracketed number of a listed node**, read again on the stored answers of the gate's probe: 24 nodes were asked
  twice under the prompt that was kept. Of these 48 first answers 43 are accepted where 38 were, and all 48 askings end
  with a text where 46 did. No answer accepted before is refused now.

**One sentence was changed after the reading**, and no arm was run with it: the repair asked for three paragraphs that
name their sources in brackets, and now asks it of the first two and for no other number in square brackets, as the
system text does. It is read only after a refused answer, as five of the 95 texts asked for in this check had.

**Two small things were changed after the review of this section**, and no arm was run with them: where a part's space
runs out, its terms are cut inside and no longer left out whole, which happened in no request of the check; and a listed
node's title is not repeated right after the text has given it.

## After the gate: a node its sources cover whole, and communities described in advance (issue #366)

The check above left one fault: where the sources of a domain are the whole of it, the text still speaks of a part they
do not cover, because the prompt asks for that paragraph whatever the figures say. All five domains whose main statement
was wrong under P3 are among the seven covered whole, and none among the eight others. On this corpus the sources cover
12 of 20 domains, 4 of 63 communities and 121 of 1,193 topics whole. It also found that a domain reads better once its
communities are described, which the default pre-warm, of the domains alone, never waits for. Two changes are checked.

- **The request.** Where the sources cover a node whole, its line *Outside the sources* gives way to a sentence that
  gives the third paragraph after the first another subject: how well the node holds together, and nothing about a part
  that is not there. The request of every other node stays as it was.
- **The pre-warm.** `prewarm.levels` of the default profile is `[1, 2]`: the communities first, then the domains, one
  call each and nothing written for a topic.

### Rules (2026-12-24, before the first call of a model)

**Corpus.** The second copy of the check above, with the profile in the same language.

**Before any call.** The requests of all communities and domains and of a sample of topics are built by the code before
this change and by the changed one, on the same copy. Those of nodes not covered whole must be equal to the byte.

**Probe.** Nodes that are not read afterwards: the five domains of a single community, the four communities covered
whole, and six topics covered whole. It shows whether answers are accepted and how many paragraphs they hold. The new
sentence may be reworded once on what the probe shows, before the arms are asked for.

(Added on 2026-12-24, after the probe of the first wording and before any call for an arm.) The first wording asked for
two paragraphs after the first one and not three. All 15 nodes of the probe got a text, 12 at once, but six still held a
third paragraph, the four with more than one source among them: the system text asks for three, and the model follows
it. The one rewording that is allowed keeps the three and gives the third another subject. So rule 2 below, which
counted the paragraphs (*at most one text of N holds a third paragraph after the first*), counts by Q3 instead.

**Nodes.** The fifteen domains of the check above, seven covered whole and eight not.

| Arm | What asks | Texts |
|---|---|---|
| P3 | the request before this change, from passports | the seven covered whole, as written for the check above |
| N | the changed request, from passports | all fifteen, new |
| C | the changed request, after the communities a domain is read from were described, each from its topics' passports in one call, as a pre-warm of `[1, 2]` writes them | all fifteen, new |

A community below the profile's `prewarm.min_size` is not described for C, since the pre-warm passes it over.

**Reading.** Two assistant readers who have read none of the texts, by the questions, the instructions and the evidence
of the check above, with the arms' names hidden and their order shuffled within a node. The evidence holds the parts'
passports and the descriptions of the parts that the check above wrote from their topics' texts, and not C's own, so
that a fault C takes over from them is not hidden; this can cost C a statement that is true and not in the evidence. A
main statement is *wrong* when both readers answer Q4 with *no*.

**The request is kept when**, of the seven domains covered whole,

1. the main statement is wrong in at most half as many under N as under P3;
2. Q3, which such a text passes by saying nothing of a part that is not there, is *no* for both readers in at most one
   text of N;
3. no node covered whole, of the probe's last wording and of N, stays without a text after its repair.

With P3 wrong in fewer than two of the seven the reading cannot tell, and the owner decides.

**The pre-warm of `[1, 2]` becomes the default when**, of the fifteen domains, the main statement is wrong in no more
under C than under N, and C reads better than N, the five answers added, on at least eight and worse on at most three.
Otherwise the default stays the domains alone.

**Budget.** 771 requests are left of the gate's 1,500; the estimate is 100. Reported beside: every question's counts,
first answers refused, tokens, and the time the pre-warm's calls took.

### Result (2026-12-24)

**The requests** of all 1,276 nodes were built by both codes. The 1,139 of nodes not covered whole are equal to the
byte. The other 137, of 16 communities and domains and of 121 topics, differ. Six of P3's seven requests equal the ones
the code before builds today; in the seventh one title of a document is now cut at 100 characters.

**The probe** of the last wording: 15 of 15 nodes got a text at the first answer. Eleven of them have one source, so the
probe says little about marks.

| Rule of the request, on the seven domains covered whole | P3 | N | Holds |
|---|---|---|---|
| 1. main statement wrong for both readers | 3 of 7 | 0 of the 6 written | yes |
| 2. Q3 *no* for both readers | 5 of 7 | 0 of the 6 written | yes |
| 3. a node without a text after its repair | | 1 | **no** |

**By these rules the request is not kept, and the owner was asked.** The owner's answer is the second round below. One
domain has no text under N: both answers left the paragraph on what its sources share without a mark. The changed
request may well be the cause. Its first answers were refused for that on 3 of the 7 domains covered whole, against none
of the same 7 under P3 and none of the 8 others, whose request did not change. Before the change a second refusal for a
missing mark was rare: 1 of the gate's 97 texts of version 3, and none of the 29 texts of domains written for the check
above. Under the changed request it is 1 of the 18 askings of a node with two or more sources: 4 of the probe, 7 of N
and 7 of C, where the same domain got its text.

*A likely reason*, not tested: the new sentence works against the system text, which stays the same for every node. That
one says that the sources cover only a part, and asks for three paragraphs, the last on what is not covered; the
sentence then speaks of *the third paragraph*, which is the fourth of the text. The model settles this in two ways:
three of N's six texts hold three paragraphs after the first and three hold two, where P3's all hold three. In a text
with two, the paragraph on what each source contributes comes last, where no mark is asked of it.

**What the texts say of a part that is not there.** Rule 2 holds, and the fault is not gone altogether: one of N's six
texts still speaks of a remainder, *partly* for both readers, and one of C's seven makes one up.

**The pre-warm of `[1, 2]` does not become the default.** C has no wrong main statement and N one, on a domain not
covered whole. But C reads better than N on 5 of the 14 domains that have both texts and worse on 8, where at least 8
better and at most 3 worse were asked for. On the evidence, which may cost C a true statement, Q4 alone depends: without
it C is better on 6 and worse on 6. In about half of the eight where C is worse, its text follows the first paragraph of
a community's description and leaves out what else the community holds; the largest loss is mainly the part made up. The
communities' texts were written from passports here, and from their topics' texts in the check above, where they did
help.

| Arm | Domains | Q1 about | Q2 what joins | Q3 what is left out | Q4 in a source | Q5 where next |
|---|---|---|---|---|---|---|
| P3 | the seven | 10, 3, 1 | 11, 3, 0 | 2, 1, 11 | 0, 8, 6 | 5, 7, 2 |
| N | the seven, 6 written | 10, 2, 0 | 12, 0, 0 | 10, 2, 0 | 8, 4, 0 | 8, 4, 0 |
| C | the seven | 11, 3, 0 | 12, 2, 0 | 10, 2, 2 | 0, 14, 0 | 11, 3, 0 |
| N | the eight | 11, 5, 0 | 10, 6, 0 | 10, 6, 0 | 1, 12, 3 | 8, 8, 0 |
| C | the eight | 12, 4, 0 | 12, 4, 0 | 14, 2, 0 | 3, 13, 0 | 10, 6, 0 |

The counts are yes, partly and no, of both readers together. They gave the same answer in 83 to 97 % of the cases by
question and never opposite ones. The five answers added, N reads better than P3 on all six domains that have both. The
two readers of the check above called five of the same seven texts of P3 wrong, and these two three: a count of wrong
texts moves with who reads.

- **Cost.** 111 requests, 840 of the 1,500 with those before: 33 for the two probes, 18 for N, 43 for the 42
  communities of C and 17 for its domains.
- **Refused at first**: 3 answers of N's 15, 2 of C's and 1 of the 42 communities, each for a paragraph without a mark.
- **Space.** The sentence takes 360 characters of the request's budget. Two of the seven domains lost 779 and 919
  characters of a source for it, since a source is cut between two of its passages.
- **The `Links:` line** names more nodes on the domains covered whole: 4.0 under N and 5.9 under C on average, against
  2.3 under P3.
- **Time and tokens.** The 42 communities took 69 s with four calls side by side, 6.2 s and 4,715 input and 872 output
  tokens each at the median. A domain covered whole took 5,283 and 777 under N, its repair counted.

**One thing was changed after the review of this section**, in the code and not in the request: a profile registered
before, whose template lacks the sentence, asks as it did, with *Outside the sources* saying that there is nothing. By
that profile the requests of all 1,276 nodes are the same under both codes.

### A second round: rules (2026-12-24, before its first call of a model)

The owner asked for one more round with a clearer sentence. The new one speaks of *the last* of three paragraphs and not
of *the third*, says that there are still three after the first, and asks for the marks of the two before the last, also
where the sources share little. Nothing else in the request changes.

**Before any call.** The requests of all nodes are built by the code before this package and by the changed one. Those of
nodes not covered whole must be equal to the byte.

**What is asked.** On the same copy, from passports, each asking as the service asks, with one repair:

- arm M, the seven domains covered whole, three times each: 21 askings;
- then the four communities covered whole and six topics of the first round's probe, once each: 10 askings.

The wording is not changed after an answer is seen, and no arm is asked for again. When more than nine of the 21 are
refused at first, the ten are not asked for, since rule 3 has failed by then.

**Reading.** Two assistant readers who have read none of the texts, with the questions, the instructions and the evidence
of the first round. They read the 21 texts of M among P3's seven and N's six, all under shuffled letters.

**The request is kept when**

1. the main statement is wrong for both readers in at most half as large a share of M's texts as of P3's;
2. Q3 is *no* for both readers in at most 2 of M's texts;
3. every one of the 31 askings ends with a text, and at most 3 of M's 21 first answers are refused for a paragraph
   without a mark.

The second half of rule 3 tells the two rates apart: at that of the requests before, 4 of 48 at the gate and 2 of 29 in
the check of issue #362, it holds nine times of ten, and at that of the first round's sentence, 4 of the 14 askings of N
and C, one time of ten. The first half is strict: at the rate before, 1 text of 126 refused twice for a missing mark, it
fails by chance about one time of five.

**When one of them fails** the sentence is taken out, a node covered whole is asked as it was before this package, and
no other sentence is tried without the owner's word. The owner decides in two cases: when a single asking without a text
is all that fails, for the chance above; and when P3 is wrong in fewer than two of its seven texts, since the reading
cannot tell then.

**Budget.** The owner allowed about 40 requests for this round; the estimate is 31 and the repairs. 840 of the 1,500 are
used before it. Reported beside: every question's counts, the number of paragraphs, what the longer sentence takes from
the sources, and tokens.

### Result of the second round (2026-12-24)

**The request is kept: all three rules hold.** The requests of the 1,139 nodes not covered whole, built again before the
first call, are equal to the byte.

| Rule | P3 | N | M | Holds |
|---|---|---|---|---|
| 1. main statement wrong for both readers | 3 of 7 | 0 of 6 | 1 of 21 | yes, at most 4 |
| 2. Q3 *no* for both readers | 6 of 7 | 0 of 6 | 0 of 21 | yes, at most 2 |
| 3. an asking without a text | 0 of 7 | 1 of 7 | 0 of 21, and 0 of the 10 others | yes, none |
| 3. first answers refused for a paragraph without a mark | 0 of 7 | 3 of 7 | 1 of 21 | yes, at most 3 |

Two more first answers of M were refused, one for a first paragraph of 513 characters where 500 are allowed and one for
a missing title, and none of the ten others. Of M's 21 texts 20 hold three paragraphs after the first, where three of
N's six do; of the ten others seven, where five of the same nodes did in the probe. Six of the ten have one source,
where a mark is seldom missed, so rule 3 rests on 25 askings: at the first sentence's rate, 1 of 18 without a text, none
of 25 would be left without one by chance one time of four. The refusals tell more: 4 of the 14 askings of N and C
against 1 of 21.

| Arm | Texts | Q1 about | Q2 what joins | Q3 what is left out | Q4 in a source | Q5 where next |
|---|---|---|---|---|---|---|
| P3 | 7 | 9, 4, 1 | 10, 4, 0 | 2, 0, 12 | 0, 7, 7 | 0, 13, 1 |
| N | 6 | 12, 0, 0 | 10, 2, 0 | 10, 2, 0 | 2, 10, 0 | 9, 3, 0 |
| M | 21 | 34, 8, 0 | 28, 14, 0 | 40, 2, 0 | 2, 37, 3 | 20, 22, 0 |

The counts are yes, partly and no, of both readers together. They gave the same answer in 82 to 100 % of the cases by
question and never opposite ones.

**M reads better than P3 and less well than N** over the five questions, which no rule asks about. With two points for a
yes and one for a partly over the five questions, ten at most, and the mean of a domain's texts, M is above P3 on all
seven domains and below N on all six that N wrote. On these six the means are 4.8 for P3, 7.6 for M and 8.6 for N, and 5
of M's 18 texts are as good as N's one of the same domain. On what joins the parts, Q2, M is not better than P3 either:
better on 2 domains, the same on 2 and worse on 3, and by the readers' notes some of its texts call a mixed domain
whole. The gap has two likely reasons, neither tested: the sentence is longer, 475 characters, and three of the seven
domains lose 779 to 1,883 characters of their sources for it, where two lost 779 and 919; and nearly every text now has
a paragraph on how well the node holds together, one more place to be wrong. The rules choose between the request before
and the new one, and the first round's sentence left a node without a text.

- **What is left**: six of M's 21 texts still mention the part that is not there, though the sentence says not to. One
  describes it, *partly* for both readers on Q3; five say that there is none, which Q3 counts as a *yes*. Four of N's
  six mention it too. Of the ten others, which nobody has read by the questions, two speak of a part their sources do
  not cover as if there were one, and describe nothing of it. The system text may be the cause: it tells every node that
  its sources cover only a part.
- **A node with one source** is told what suits several, *which of the sources* does not fit and marks *also where these
  share little*. That is 51 of the 137 nodes covered whole; the six asked for got a text at once, and no reader has
  judged them.
- **Where a source is cut.** A node is covered whole by the count of its sources, also when their text is cut to fit the
  request. Counted after the review, without a call: 5 of the 137, four domains and one topic, whose requests hold 49 to
  81 % of the text; none of the 51 with one source. The four domains are among the seven read. Of their 12 texts none
  has a wrong main statement and none makes a part up, where all four of P3 make one up. So the sentence is sent there
  too. The topic's text is one of the two above that speak of an uncovered part.
- **The wrong main statement.** The text with the wrong main statement misreads a source and invents a detail, and makes
  no part up. One reader alone calls the main statement of one more text of M wrong, and of one of P3.
- **Cost.** 34 requests of the about 40 allowed, 874 of the 1,500 with those before: 24 for M and 10 for the others. A
  domain took 4,453 tokens in and 723 out at the median, its repair counted.
